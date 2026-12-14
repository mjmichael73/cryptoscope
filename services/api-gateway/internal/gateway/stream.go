package gateway

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/mojimich2015/cryptoscope/libs/go/tenant"
	cryptov1 "github.com/mojimich2015/cryptoscope/proto/cryptoscope/v1"
)

const (
	streamPollInterval = 5 * time.Second
	// depthPollInterval matches the one-second depth capture cadence, so a
	// depth subscriber sees each new book shortly after it is stored instead of
	// waiting for the slower candle poll.
	depthPollInterval = time.Second

	streamChannelCandles = "candles"
	streamChannelDepth   = "depth"
)

// streamSeries is one tenant-bound market series. It is the unit the hub polls
// and fans out, and the smallest scope a client can be authorized for.
type streamSeries struct {
	TenantID string
	Symbol   string
	Interval string
	// Channel is "depth" for order-book subscriptions and empty for candles.
	Channel string
}

// channel normalizes the zero value to the candle channel so series built
// before depth existed keep their identity.
func (s streamSeries) channel() string {
	if s.Channel == "" {
		return streamChannelCandles
	}
	return s.Channel
}

// streamClient represents one SSE connection, which may carry several series
// sharing a tenant and interval.
type streamClient struct {
	ch     chan []byte
	cancel chan struct{}
	series []streamSeries
}

// subscribesTo reports whether this connection asked for series. Delivery is
// checked per series so a client never receives a series it did not request.
func (c *streamClient) subscribesTo(series streamSeries) bool {
	for _, subscribed := range c.series {
		if subscribed == series {
			return true
		}
	}
	return false
}

// StreamHub manages SSE connections and periodic candle polling. Each distinct
// tenant/symbol/interval subscription is polled once per tick and the fetched
// candles are delivered only to the clients subscribed to that series.
type StreamHub struct {
	gateway *Gateway
	mu      sync.RWMutex
	clients map[*streamClient]struct{}
	// cursors tracks the last polled timestamp per active series.
	cursors map[streamSeries]time.Time
	// lastCandle is the newest candle open_time already delivered per series.
	// Persisted candles only appear once their interval closes, so polls read
	// an overlapping window and this keeps delivered bars from repeating.
	lastCandle map[streamSeries]int64
	// lastDepth is the newest depth snapshot ts_ms already delivered per
	// series, for the same dedupe on the depth channel.
	lastDepth map[streamSeries]int64
	logger    *slog.Logger
	stop      chan struct{}
}

// NewStreamHub creates a hub that periodically fetches new candles and
// broadcasts them to the clients subscribed to each series.
func NewStreamHub(g *Gateway, logger *slog.Logger) *StreamHub {
	h := &StreamHub{
		gateway:    g,
		clients:    make(map[*streamClient]struct{}),
		cursors:    make(map[streamSeries]time.Time),
		lastCandle: make(map[streamSeries]int64),
		lastDepth:  make(map[streamSeries]int64),
		logger:     logger,
		stop:       make(chan struct{}),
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
	now := time.Now()
	for _, series := range c.series {
		if series.channel() == streamChannelDepth {
			if _, ok := h.lastDepth[series]; !ok {
				// Depth history was already loaded over REST; only newer
				// snapshots are pushed.
				h.lastDepth[series] = 0
			}
			continue
		}
		if _, ok := h.cursors[series]; !ok {
			// New subscriptions start from now; the client already loaded
			// history for the series it asked for.
			h.cursors[series] = now
		}
		if _, ok := h.lastCandle[series]; !ok {
			// The latest closed bar is the one the client already has, so the
			// first event it sees is the next bar to close.
			width := streamIntervalMs[series.Interval]
			h.lastCandle[series] = now.Truncate(width).Add(-width).UnixMilli()
		}
	}
	subscriber := ""
	if len(c.series) > 0 {
		subscriber = c.series[0].TenantID
	}
	h.logger.Debug("SSE client connected",
		"tenant", subscriber,
		"series", len(c.series),
		"total", len(h.clients),
	)
}

func (h *StreamHub) removeClient(c *streamClient) {
	h.mu.Lock()
	defer h.mu.Unlock()
	delete(h.clients, c)
	for _, series := range c.series {
		if !h.seriesHasClientsLocked(series) {
			delete(h.cursors, series)
			delete(h.lastCandle, series)
			delete(h.lastDepth, series)
		}
	}
	h.logger.Debug("SSE client disconnected", "total", len(h.clients))
}

func (h *StreamHub) seriesHasClientsLocked(series streamSeries) bool {
	for client := range h.clients {
		if client.subscribesTo(series) {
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
		if !c.subscribesTo(series) {
			continue
		}
		select {
		case c.ch <- payload:
		default:
			// Client too slow — drop the update.
		}
	}
}

// poll fetches new data for every active series. Candles and depth run on
// separate tickers: depth is captured every second, while closed candles only
// change every few seconds at the shortest interval.
func (h *StreamHub) poll() {
	candles := time.NewTicker(streamPollInterval)
	depth := time.NewTicker(depthPollInterval)
	defer candles.Stop()
	defer depth.Stop()

	for {
		select {
		case <-h.stop:
			return
		case <-candles.C:
			h.fetchAll(streamChannelCandles)
		case <-depth.C:
			h.fetchAll(streamChannelDepth)
		}
	}
}

// fetchAll polls each active series of channel once, regardless of how many
// clients share it.
func (h *StreamHub) fetchAll(channel string) {
	h.mu.RLock()
	series := make([]streamSeries, 0, len(h.clients))
	seen := make(map[streamSeries]struct{}, len(h.clients))
	for c := range h.clients {
		for _, subscribed := range c.series {
			if subscribed.channel() != channel {
				continue
			}
			if _, ok := seen[subscribed]; ok {
				continue
			}
			seen[subscribed] = struct{}{}
			series = append(series, subscribed)
		}
	}
	h.mu.RUnlock()

	for _, s := range series {
		switch channel {
		case streamChannelDepth:
			h.fetchDepthSeries(s)
		default:
			h.fetchSeries(s)
		}
	}
}

func (h *StreamHub) fetchSeries(series streamSeries) {
	if series.channel() != streamChannelCandles {
		return
	}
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

	// Candles are written only when their interval closes, so the newest bar in
	// the store is up to one interval behind the wall clock. Read two intervals
	// back to always include it; lastCandle stops the overlap from repeating a
	// bar that was already delivered.
	lookback := 2 * streamIntervalMs[series.Interval]
	candles, err := h.gateway.query.GetCandles(ctx, series.TenantID, series.Symbol, series.Interval, from.Add(-lookback).UnixMilli(), now.UnixMilli())
	if err != nil {
		h.logger.Warn("SSE candle fetch failed",
			"tenant", series.TenantID,
			"symbol", series.Symbol,
			"interval", series.Interval,
			"error", err,
		)
		return
	}

	fresh := make([]*cryptov1.Candle, 0, len(candles))
	h.mu.Lock()
	for _, c := range candles {
		if c.OpenTime <= h.lastCandle[series] {
			continue
		}
		fresh = append(fresh, c)
		h.lastCandle[series] = c.OpenTime
	}
	h.mu.Unlock()

	for _, c := range fresh {
		h.broadcast(series, "candle", map[string]any{
			"open_time_ms": c.OpenTime,
			"open":         c.Open,
			"high":         c.High,
			"low":          c.Low,
			"close":        c.Close,
			"volume":       c.Volume,
			"buy_volume":   c.BuyVolume,
			"symbol":       series.Symbol,
			"interval":     series.Interval,
		})
	}
}

// depthPollLimit is how many snapshots one depth poll reads. At the
// one-second capture cadence it covers a minute of missed updates after a
// reconnect; the ts_ms dedupe drops everything already delivered.
const depthPollLimit = 60

// fetchDepthSeries polls the newest order-book snapshots for one depth series
// and broadcasts the ones not yet delivered.
func (h *StreamHub) fetchDepthSeries(series streamSeries) {
	if h.gateway == nil || h.gateway.query == nil {
		return
	}

	h.mu.Lock()
	_, active := h.lastDepth[series]
	h.mu.Unlock()
	if !active {
		// The last client for this series disconnected while we were polling.
		return
	}

	ctx, cancel := context.WithTimeout(context.Background(), streamPollInterval)
	defer cancel()
	snapshots, err := h.gateway.query.GetDepth(ctx, series.TenantID, series.Symbol, depthPollLimit)
	if err != nil {
		h.logger.Warn("SSE depth fetch failed",
			"tenant", series.TenantID,
			"symbol", series.Symbol,
			"error", err,
		)
		return
	}

	fresh := make([]*cryptov1.DepthSnapshot, 0, len(snapshots))
	h.mu.Lock()
	for _, snapshot := range snapshots {
		if snapshot.TsMs <= h.lastDepth[series] {
			continue
		}
		h.lastDepth[series] = snapshot.TsMs
		fresh = append(fresh, snapshot)
	}
	h.mu.Unlock()

	for _, snapshot := range fresh {
		h.broadcast(series, "depth", map[string]any{
			"symbol":    series.Symbol,
			"source":    snapshot.Source,
			"ts_ms":     snapshot.TsMs,
			"imbalance": snapshot.Imbalance,
			"bids":      depthLevelPayload(snapshot.Bids),
			"asks":      depthLevelPayload(snapshot.Asks),
		})
	}
}

// depthLevelPayload converts proto levels into the JSON shape the frontend
// consumes, matching the REST depth response.
func depthLevelPayload(levels []*cryptov1.DepthLevel) []map[string]float64 {
	payload := make([]map[string]float64, 0, len(levels))
	for _, level := range levels {
		payload = append(payload, map[string]float64{"price": level.Price, "size": level.Size})
	}
	return payload
}

// streamClaimsKey carries the verified token claims from the auth middleware to
// the stream handler, so a request without an explicit symbol set can be
// resolved from the token alone.
type streamClaimsKey struct{}

func streamClaimsFromContext(ctx context.Context) (streamTokenClaims, bool) {
	claims, ok := ctx.Value(streamClaimsKey{}).(streamTokenClaims)
	return claims, ok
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
			// an absent or malformed value is left for the handler to reject or
			// to resolve from the token itself.
			symbols, _ := requestedStreamSymbols(r)
			interval := ""
			if strings.TrimSpace(r.URL.Query().Get("interval")) != "" {
				interval, _ = normalizeStreamInterval(r.URL.Query().Get("interval"))
			}

			claims, err := g.streamTokens.Verify(raw, symbols, interval)
			if err != nil {
				g.logger.Warn("rejected stream token", "error", err)
				writeError(w, http.StatusUnauthorized, "invalid or expired stream token")
				return
			}

			r.Header.Set("X-Tenant-Id", claims.TenantID)
			ctx := tenant.NewContext(r.Context(), tenant.Identity{ID: claims.TenantID, Slug: claims.TenantID})
			ctx = context.WithValue(ctx, streamClaimsKey{}, claims)
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}

// requestedStreamSymbols reads the symbol set a client asked for. `symbols` is
// the multi-series form and takes precedence; `symbol` keeps the single-series
// contract working. An empty request is reported as (nil, true) so the caller
// can decide whether to fall back to the token's own set.
func requestedStreamSymbols(r *http.Request) ([]string, bool) {
	raw := r.URL.Query().Get("symbols")
	values := []string{}
	if trimmed := strings.TrimSpace(raw); trimmed != "" {
		values = strings.Split(trimmed, ",")
	} else if single := strings.TrimSpace(r.URL.Query().Get("symbol")); single != "" {
		values = []string{single}
	}
	if len(values) == 0 {
		return nil, true
	}

	seen := make(map[string]struct{}, len(values))
	symbols := make([]string, 0, len(values))
	for _, value := range values {
		symbol, ok := normalizeStreamSymbol(value)
		if !ok {
			return nil, false
		}
		if _, duplicate := seen[symbol]; duplicate {
			continue
		}
		seen[symbol] = struct{}{}
		symbols = append(symbols, symbol)
	}
	if len(symbols) == 0 || len(symbols) > maxStreamSymbols {
		return nil, false
	}
	return symbols, true
}

// handleSSE handles incoming candle SSE connection requests.
func (g *Gateway) handleSSE(w http.ResponseWriter, r *http.Request) {
	interval, ok := normalizeStreamInterval(r.URL.Query().Get("interval"))
	if !ok {
		writeError(w, http.StatusBadRequest, "unsupported interval")
		return
	}

	requested, ok := requestedStreamSymbols(r)
	if !ok {
		writeError(w, http.StatusBadRequest, "symbols must hold 1-20 comma-separated uppercase symbols")
		return
	}

	tenantID, ok := streamTenant(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "tenant identity is required")
		return
	}

	// A token pins both identity and scope: the request may narrow the signed
	// set (the middleware already proved the subset) but never widen it.
	symbols := requested
	if claims, ok := streamClaimsFromContext(r.Context()); ok {
		tenantID = claims.TenantID
		if len(symbols) == 0 {
			symbols = claims.Symbols
		}
		if strings.TrimSpace(r.URL.Query().Get("interval")) == "" && claims.Interval != "" {
			interval = claims.Interval
		}
	}
	if len(symbols) == 0 {
		writeError(w, http.StatusBadRequest, "symbol is required and must be 3-24 uppercase alphanumeric characters")
		return
	}

	series := make([]streamSeries, 0, len(symbols))
	for _, symbol := range symbols {
		series = append(series, streamSeries{TenantID: tenantID, Symbol: symbol, Interval: interval})
	}
	g.serveStreamEvents(w, r, series, map[string]any{
		"symbols":  symbols,
		"interval": interval,
	})
}

// handleDepthSSE handles order-book depth SSE connections. Depth has no
// interval, so the series identity is the tenant and symbol alone and the
// stream token's interval is not checked.
func (g *Gateway) handleDepthSSE(w http.ResponseWriter, r *http.Request) {
	requested, ok := requestedStreamSymbols(r)
	if !ok {
		writeError(w, http.StatusBadRequest, "symbols must hold 1-20 comma-separated uppercase symbols")
		return
	}

	tenantID, ok := streamTenant(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "tenant identity is required")
		return
	}

	symbols := requested
	if claims, ok := streamClaimsFromContext(r.Context()); ok {
		tenantID = claims.TenantID
		if len(symbols) == 0 {
			symbols = claims.Symbols
		}
	}
	if len(symbols) == 0 {
		writeError(w, http.StatusBadRequest, "symbol is required and must be 3-24 uppercase alphanumeric characters")
		return
	}

	series := make([]streamSeries, 0, len(symbols))
	for _, symbol := range symbols {
		series = append(series, streamSeries{
			TenantID: tenantID,
			Symbol:   symbol,
			Channel:  streamChannelDepth,
		})
	}
	g.serveStreamEvents(w, r, series, map[string]any{
		"symbols": symbols,
		"channel": streamChannelDepth,
	})
}

// streamTenant resolves tenant identity from the header the auth middleware
// sets, falling back to the request context.
func streamTenant(r *http.Request) (string, bool) {
	tenantID := r.Header.Get("X-Tenant-Id")
	if tenantID == "" {
		if ident, err := tenant.FromContext(r.Context()); err == nil {
			tenantID = ident.ID
		}
	}
	return tenantID, tenantID != ""
}

// serveStreamEvents writes one SSE connection: it registers the client with the
// hub, sends the connected event, and forwards broadcasts until the client or
// the request goes away.
func (g *Gateway) serveStreamEvents(
	w http.ResponseWriter,
	r *http.Request,
	series []streamSeries,
	connectedPayload map[string]any,
) {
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
		series: series,
	}
	g.streamHub.addClient(client)
	defer g.streamHub.removeClient(client)

	// Send the initial connected event, naming the series that are live.
	connected, err := json.Marshal(connectedPayload)
	if err != nil {
		connected = []byte("{}")
	}
	fmt.Fprintf(w, "event: connected\ndata: %s\n\n", connected)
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
