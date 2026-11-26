package gateway

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"sync"
	"time"

	"github.com/mojimich2015/cryptoscope/libs/go/tenant"
)

const streamPollInterval = 5 * time.Second

// streamSeries is the tenant-bound market series a stream client subscribed to.
// It is the only series that client is allowed to receive.
type streamSeries struct {
	TenantID string
	Symbol   string
	Interval string
}

// streamClient represents one SSE connection.
type streamClient struct {
	ch     chan []byte
	cancel chan struct{}
	series streamSeries
}

// StreamHub manages SSE connections and periodic candle polling. Each distinct
// tenant/symbol/interval subscription is polled once per tick and the fetched
// candles are delivered only to clients subscribed to that series.
type StreamHub struct {
	gateway *Gateway
	mu      sync.RWMutex
	clients map[*streamClient]struct{}
	// cursors tracks the last polled timestamp per active series.
	cursors map[streamSeries]time.Time
	logger  *slog.Logger
	stop    chan struct{}
}

// NewStreamHub creates a hub that periodically fetches new candles and
// broadcasts them to the clients subscribed to each series.
func NewStreamHub(g *Gateway, logger *slog.Logger) *StreamHub {
	h := &StreamHub{
		gateway: g,
		clients: make(map[*streamClient]struct{}),
		cursors: make(map[streamSeries]time.Time),
		logger:  logger,
		stop:    make(chan struct{}),
	}
	go h.poll()
	return h
}

// Stop terminates the background polling goroutine.
func (h *StreamHub) Stop() {
	close(h.stop)
}

func (h *StreamHub) addClient(c *streamClient) {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.clients[c] = struct{}{}
	if _, ok := h.cursors[c.series]; !ok {
		// New subscriptions start from now; the client already loaded history.
		h.cursors[c.series] = time.Now()
	}
	h.logger.Debug("SSE client connected",
		"tenant", c.series.TenantID,
		"symbol", c.series.Symbol,
		"interval", c.series.Interval,
		"total", len(h.clients),
	)
}

func (h *StreamHub) removeClient(c *streamClient) {
	h.mu.Lock()
	defer h.mu.Unlock()
	delete(h.clients, c)
	if !h.seriesHasClientsLocked(c.series) {
		delete(h.cursors, c.series)
	}
	h.logger.Debug("SSE client disconnected", "total", len(h.clients))
}

func (h *StreamHub) seriesHasClientsLocked(series streamSeries) bool {
	for client := range h.clients {
		if client.series == series {
			return true
		}
	}
	return false
}

// broadcast enqueues a payload for every client subscribed to series. Slow
// clients drop the update rather than blocking the poller.
func (h *StreamHub) broadcast(series streamSeries, eventType string, data any) {
	payload, err := json.Marshal(map[string]any{"event": eventType, "data": data})
	if err != nil {
		h.logger.Warn("failed to marshal SSE payload", "error", err)
		return
	}

	h.mu.RLock()
	defer h.mu.RUnlock()
	for c := range h.clients {
		if c.series != series {
			continue
		}
		select {
		case c.ch <- payload:
		default:
			// Client too slow — drop the update.
		}
	}
}

// poll fetches new candles for every active series on a fixed interval.
func (h *StreamHub) poll() {
	ticker := time.NewTicker(streamPollInterval)
	defer ticker.Stop()

	for {
		select {
		case <-h.stop:
			return
		case <-ticker.C:
			h.fetchAll()
		}
	}
}

// fetchAll polls each active series once, regardless of how many clients share
// it.
func (h *StreamHub) fetchAll() {
	h.mu.RLock()
	series := make([]streamSeries, 0, len(h.clients))
	seen := make(map[streamSeries]struct{}, len(h.clients))
	for c := range h.clients {
		if _, ok := seen[c.series]; ok {
			continue
		}
		seen[c.series] = struct{}{}
		series = append(series, c.series)
	}
	h.mu.RUnlock()

	for _, s := range series {
		h.fetchSeries(s)
	}
}

func (h *StreamHub) fetchSeries(series streamSeries) {
	if h.gateway == nil || h.gateway.query == nil {
		return
	}

	now := time.Now()
	h.mu.Lock()
	from, ok := h.cursors[series]
	if ok {
		h.cursors[series] = now
	}
	h.mu.Unlock()
	if !ok {
		// The last client for this series disconnected while we were polling.
		return
	}

	ctx, cancel := context.WithTimeout(context.Background(), streamPollInterval)
	defer cancel()

	candles, err := h.gateway.query.GetCandles(ctx, series.TenantID, series.Symbol, series.Interval, from.UnixMilli(), now.UnixMilli())
	if err != nil {
		h.logger.Warn("SSE candle fetch failed",
			"tenant", series.TenantID,
			"symbol", series.Symbol,
			"interval", series.Interval,
			"error", err,
		)
		return
	}

	for _, c := range candles {
		h.broadcast(series, "candle", map[string]any{
			"open_time_ms": c.OpenTime,
			"open":         c.Open,
			"high":         c.High,
			"low":          c.Low,
			"close":        c.Close,
			"volume":       c.Volume,
			"symbol":       series.Symbol,
			"interval":     series.Interval,
		})
	}
}

// streamAuthMiddleware authorizes the stream connection from either a
// short-lived query-string token or the standard bearer token. Token identity
// always wins so a caller cannot combine a token with forged headers.
func (g *Gateway) streamAuthMiddleware(bearerMW func(http.Handler) http.Handler) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			raw := r.URL.Query().Get("token")
			if raw == "" {
				bearerMW(next).ServeHTTP(w, r)
				return
			}

			// Validate the requested series against the token when supplied;
			// an absent or malformed value is left for the handler to reject.
			symbol, _ := normalizeStreamSymbol(r.URL.Query().Get("symbol"))
			interval, _ := normalizeStreamInterval(r.URL.Query().Get("interval"))

			claims, err := g.streamTokens.Verify(raw, symbol, interval)
			if err != nil {
				g.logger.Warn("rejected stream token", "error", err)
				writeError(w, http.StatusUnauthorized, "invalid or expired stream token")
				return
			}

			r.Header.Set("X-Tenant-Id", claims.TenantID)
			ctx := tenant.NewContext(r.Context(), tenant.Identity{ID: claims.TenantID, Slug: claims.TenantID})
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}

// handleSSE handles incoming SSE connection requests.
func (g *Gateway) handleSSE(w http.ResponseWriter, r *http.Request) {
	symbol, ok := normalizeStreamSymbol(r.URL.Query().Get("symbol"))
	if !ok {
		writeError(w, http.StatusBadRequest, "symbol is required and must be 3-24 uppercase alphanumeric characters")
		return
	}
	interval, ok := normalizeStreamInterval(r.URL.Query().Get("interval"))
	if !ok {
		writeError(w, http.StatusBadRequest, "unsupported interval")
		return
	}

	tenantID := r.Header.Get("X-Tenant-Id")
	if tenantID == "" {
		if ident, err := tenant.FromContext(r.Context()); err == nil {
			tenantID = ident.ID
		}
	}
	if tenantID == "" {
		writeError(w, http.StatusUnauthorized, "tenant identity is required")
		return
	}

	flusher, ok := w.(http.Flusher)
	if !ok {
		writeError(w, http.StatusInternalServerError, "streaming not supported")
		return
	}

	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")

	// The server sets a short WriteTimeout for request/response traffic; a
	// long-lived stream must opt out or it silently stops delivering events.
	// Recorders and some proxies do not support deadlines, which is fine.
	_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})

	client := &streamClient{
		ch:     make(chan []byte, 64),
		cancel: make(chan struct{}),
		series: streamSeries{TenantID: tenantID, Symbol: symbol, Interval: interval},
	}
	g.streamHub.addClient(client)
	defer g.streamHub.removeClient(client)

	// Send the initial connected event.
	fmt.Fprintf(w, "event: connected\ndata: {}\n\n")
	flusher.Flush()

	ctx := r.Context()
	for {
		select {
		case <-ctx.Done():
			return
		case <-client.cancel:
			return
		case msg := <-client.ch:
			fmt.Fprintf(w, "data: %s\n\n", msg)
			flusher.Flush()
		}
	}
}
