package source

import (
	"context"
	"fmt"
	"log/slog"
	"math/rand"
	"sync"
	"time"

	"github.com/gorilla/websocket"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
)

const (
	// defaultBackoffBase is the first reconnect wait.
	defaultBackoffBase = time.Second
	// defaultBackoffMax caps the reconnect wait.
	defaultBackoffMax = 30 * time.Second
	// defaultCursorSaveInterval throttles cursor writes: a busy symbol produces
	// many trades per second and only the newest id matters.
	defaultCursorSaveInterval = 2 * time.Second
)

// StreamConfig configures one WebSocket trade stream.
type StreamConfig struct {
	// URL is the provider WebSocket endpoint.
	URL string
	// CursorStore persists trade ids across restarts. Nil keeps them in memory.
	CursorStore cursor.Store
	// Logger receives reconnect and cursor warnings. Nil uses slog.Default.
	Logger *slog.Logger
	// BackoffBase and BackoffMax bound the reconnect delay.
	BackoffBase time.Duration
	BackoffMax  time.Duration
	// CursorSaveInterval is the minimum gap between cursor writes.
	CursorSaveInterval time.Duration
	// Dialer overrides the WebSocket dialer; tests use it to reach httptest.
	Dialer *websocket.Dialer
}

// withDefaults fills every unset field.
func (c StreamConfig) withDefaults() StreamConfig {
	if c.Logger == nil {
		c.Logger = slog.Default()
	}
	if c.BackoffBase <= 0 {
		c.BackoffBase = defaultBackoffBase
	}
	if c.BackoffMax < c.BackoffBase {
		c.BackoffMax = defaultBackoffMax
	}
	if c.CursorSaveInterval <= 0 {
		c.CursorSaveInterval = defaultCursorSaveInterval
	}
	if c.Dialer == nil {
		c.Dialer = websocket.DefaultDialer
	}
	return c
}

// reconnectDelay returns the wait before reconnect attempt n (1-based):
// exponential from base to max, plus up to 25% jitter so independent streams do
// not reconnect in lockstep after a provider outage.
func reconnectDelay(attempt int, base, max time.Duration) time.Duration {
	if attempt < 1 {
		attempt = 1
	}
	delay := base
	for i := 1; i < attempt && delay < max; i++ {
		delay *= 2
	}
	if delay > max {
		delay = max
	}
	jitter := time.Duration(rand.Int63n(int64(delay)/4 + 1))
	return delay + jitter
}

// cursorBook holds the provider cursors of one stream in memory and persists
// them on a throttle. Keys stay in the provider's namespace (a Binance symbol
// or a Coinbase product id) because trade ids are per series.
type cursorBook struct {
	mu       sync.Mutex
	store    cursor.Store
	source   string
	logger   *slog.Logger
	values   map[string]int64
	lastSave time.Time
	interval time.Duration
}

func newCursorBook(store cursor.Store, source string, interval time.Duration, logger *slog.Logger) *cursorBook {
	return &cursorBook{
		store:    store,
		source:   source,
		logger:   logger,
		values:   map[string]int64{},
		interval: interval,
	}
}

// restore loads every persisted cursor for keys. A failed load is logged and
// treated as absent, which costs a re-seed rather than losing the stream.
func (b *cursorBook) restore(ctx context.Context, keys []string) {
	if b.store == nil {
		return
	}
	for _, key := range keys {
		value, ok, err := b.store.Load(ctx, b.source, key)
		if err != nil {
			b.logger.Warn("failed to load trade cursor",
				slog.String("source", b.source),
				slog.String("series", key),
				slog.String("error", err.Error()),
			)
			continue
		}
		if ok {
			b.set(key, value)
		}
	}
}

// accept records value for key and reports whether it is newer than the stored
// cursor. A trade at or below the cursor was already counted and must be
// skipped, which is what stops a reconnect from double-counting volume.
func (b *cursorBook) accept(key string, value int64) bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	if value <= 0 {
		return true
	}
	if value <= b.values[key] {
		return false
	}
	b.values[key] = value
	return true
}

func (b *cursorBook) set(key string, value int64) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if value > b.values[key] {
		b.values[key] = value
	}
}

// save writes the cursors whose throttle window elapsed. A failed save is
// logged and retried on the next pass; the stream keeps running.
func (b *cursorBook) save(ctx context.Context) {
	if b.store == nil {
		return
	}
	b.mu.Lock()
	if time.Since(b.lastSave) < b.interval {
		b.mu.Unlock()
		return
	}
	b.lastSave = time.Now()
	snapshot := make(map[string]int64, len(b.values))
	for key, value := range b.values {
		snapshot[key] = value
	}
	b.mu.Unlock()

	for key, value := range snapshot {
		if err := b.store.Save(ctx, b.source, key, value); err != nil {
			b.logger.Warn("failed to save trade cursor",
				slog.String("source", b.source),
				slog.String("series", key),
				slog.String("error", err.Error()),
			)
		}
	}
}

// runReconnectLoop keeps one stream connection alive until ctx ends. consume
// handles a single connection; the cursors are flushed after every attempt so a
// restart while disconnected resumes from the last counted trades; and a
// reconnect waits an exponential, jittered backoff. attrs are attached to the
// reconnect warning (the caller's per-stream fields).
func runReconnectLoop(
	ctx context.Context,
	logger *slog.Logger,
	message string,
	attrs []any,
	backoffBase, backoffMax time.Duration,
	consume func(context.Context) error,
	flush func(context.Context),
) error {
	attempt := 0
	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		err := consume(ctx)
		flush(ctx)
		if ctx.Err() != nil {
			return ctx.Err()
		}

		attempt++
		delay := reconnectDelay(attempt, backoffBase, backoffMax)
		fields := append([]any{}, attrs...)
		fields = append(fields,
			slog.Int("attempt", attempt),
			slog.Duration("delay", delay),
			slog.String("error", err.Error()),
		)
		logger.Warn(message, fields...)
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(delay):
		}
	}
}

// splitSymbols groups symbols into chunks of at most size, preserving order.
func splitSymbols(symbols []string, size int) [][]string {
	if size <= 0 || len(symbols) <= size {
		return [][]string{symbols}
	}
	seen := make(map[string]struct{}, len(symbols))
	unique := make([]string, 0, len(symbols))
	for _, symbol := range symbols {
		if _, ok := seen[symbol]; ok {
			continue
		}
		seen[symbol] = struct{}{}
		unique = append(unique, symbol)
	}
	chunks := make([][]string, 0, (len(unique)+size-1)/size)
	for start := 0; start < len(unique); start += size {
		end := start + size
		if end > len(unique) {
			end = len(unique)
		}
		chunks = append(chunks, unique[start:end])
	}
	return chunks
}

// dialStream opens one stream connection. The returned stop function must be
// called when the connection is done: it ends the watcher that closes the
// connection on context cancellation, because gorilla's read loop otherwise
// blocks until the peer closes.
func dialStream(
	ctx context.Context, dialer *websocket.Dialer, url string,
) (*websocket.Conn, func(), error) {
	conn, _, err := dialer.DialContext(ctx, url, nil)
	if err != nil {
		return nil, nil, fmt.Errorf("dial stream: %w", err)
	}
	stop := make(chan struct{})
	go func() {
		select {
		case <-ctx.Done():
			_ = conn.Close()
		case <-stop:
		}
	}()
	return conn, func() { close(stop) }, nil
}
