package source

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/url"
	"strings"
	"sync"
	"time"
)

// binanceMaxStreamsPerConnection bounds one Binance connection. A larger symbol
// set is split across connections, so one failed connection only affects its
// own chunk and the subscription URL stays a reasonable length.
const binanceMaxStreamsPerConnection = 100

// binanceReadIdleTimeout is longer than Binance's three-minute ping interval.
// The read deadline is refreshed on every message, so a live stream never hits
// it while a dead one is detected instead of hanging forever.
const binanceReadIdleTimeout = 8 * time.Minute

// BinanceTradeStream subscribes to aggregate trades over the public Binance
// WebSocket stream (for example btcusdt@aggTrade).
//
// Unlike the REST poller, the stream delivers every trade as it happens, so a
// candle's volume is complete for the interval. Reconnects resume from the
// persisted aggregate-trade id, and trades at or below it are skipped so a
// reconnect cannot double-count volume.
type BinanceTradeStream struct {
	cfg StreamConfig
}

// NewBinanceTradeStream builds a Binance trade stream. Zero config fields fall
// back to the defaults documented on StreamConfig.
func NewBinanceTradeStream(cfg StreamConfig) *BinanceTradeStream {
	return &BinanceTradeStream{cfg: cfg.withDefaults()}
}

// Name returns the provider name.
func (s *BinanceTradeStream) Name() string { return "binance" }

// Run subscribes to symbols until ctx is cancelled. The symbol set is split
// into chunks of binanceMaxStreamsPerConnection, one reconnect loop each, and
// every trade that is new for its series is passed to sink.
func (s *BinanceTradeStream) Run(ctx context.Context, symbols []string, sink TradeSink) error {
	if len(symbols) == 0 {
		return nil
	}
	book := newCursorBook(s.cfg.CursorStore, s.Name(), s.cfg.CursorSaveInterval, s.cfg.Logger)
	book.restore(ctx, symbols)

	chunks := splitSymbols(symbols, binanceMaxStreamsPerConnection)
	if len(chunks) == 1 {
		return s.runChunk(ctx, chunks[0], book, sink)
	}

	chunkCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	errs := make(chan error, len(chunks))
	var wg sync.WaitGroup
	for _, chunk := range chunks {
		wg.Add(1)
		go func(chunk []string) {
			defer wg.Done()
			errs <- s.runChunk(chunkCtx, chunk, book, sink)
		}(chunk)
	}
	done := make(chan struct{})
	go func() {
		wg.Wait()
		close(done)
	}()

	select {
	case <-ctx.Done():
		cancel()
		<-done
		return ctx.Err()
	case err := <-errs:
		// A chunk only returns once its context ends; stop the others.
		cancel()
		<-done
		return err
	}
}

// runChunk keeps one connection alive, reconnecting with backoff.
func (s *BinanceTradeStream) runChunk(
	ctx context.Context, symbols []string, book *cursorBook, sink TradeSink,
) error {
	attempt := 0
	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		err := s.consume(ctx, symbols, book, sink)
		// Persist the last counted trades before waiting, so a restart while
		// disconnected resumes from them.
		book.save(ctx)
		if ctx.Err() != nil {
			return ctx.Err()
		}

		attempt++
		delay := reconnectDelay(attempt, s.cfg.BackoffBase, s.cfg.BackoffMax)
		s.cfg.Logger.Warn("binance trade stream disconnected, reconnecting",
			slog.Int("symbols", len(symbols)),
			slog.Int("attempt", attempt),
			slog.Duration("delay", delay),
			slog.String("error", err.Error()),
		)
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(delay):
		}
	}
}

// consume handles one connection: dial, then read and parse trades until the
// peer or the context closes it.
func (s *BinanceTradeStream) consume(
	ctx context.Context, symbols []string, book *cursorBook, sink TradeSink,
) error {
	conn, stop, err := dialStream(ctx, s.cfg.Dialer, binanceStreamEndpoint(s.cfg.URL, symbols))
	if err != nil {
		return err
	}
	defer func() {
		stop()
		_ = conn.Close()
	}()

	for {
		_ = conn.SetReadDeadline(time.Now().Add(binanceReadIdleTimeout))
		_, payload, err := conn.ReadMessage()
		if err != nil {
			return fmt.Errorf("read binance stream: %w", err)
		}
		trade, ok, parseErr := parseBinanceStreamTrade(payload)
		if parseErr != nil {
			// One malformed frame must not drop the subscription.
			s.cfg.Logger.Warn("discarding malformed binance stream payload",
				slog.String("error", parseErr.Error()),
			)
			continue
		}
		if !ok {
			continue
		}
		if !book.accept(trade.CursorKey, trade.Cursor) {
			continue
		}
		sink(trade)
		book.save(ctx)
	}
}

// binanceStreamEndpoint builds the combined-stream URL for symbols. Binance
// expects lower-case stream names joined by "/".
func binanceStreamEndpoint(base string, symbols []string) string {
	streams := make([]string, 0, len(symbols))
	seen := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		stream := strings.ToLower(symbol) + "@aggTrade"
		if _, ok := seen[stream]; ok {
			continue
		}
		seen[stream] = struct{}{}
		streams = append(streams, stream)
	}

	endpoint, err := url.Parse(base)
	if err != nil {
		return base
	}
	query := endpoint.Query()
	query.Set("streams", strings.Join(streams, "/"))
	endpoint.RawQuery = query.Encode()
	return endpoint.String()
}

// binanceStreamEnvelope is the combined-stream wrapper. A single raw stream
// sends the trade object without it.
type binanceStreamEnvelope struct {
	Stream string              `json:"stream"`
	Data   *binanceStreamTrade `json:"data"`
}

type binanceStreamTrade struct {
	EventType   string `json:"e"`
	Symbol      string `json:"s"`
	AggregateID int64  `json:"a"`
	Price       string `json:"p"`
	Quantity    string `json:"q"`
	Time        int64  `json:"T"`
	Maker       bool   `json:"m"`
	// Ignore is Binance's "M" flag. Without an explicit field, Go's
	// case-insensitive JSON matching maps "M" onto Maker and overwrites the
	// taker side. See binanceAggTrade.
	Ignore bool `json:"M"`
}

// parseBinanceStreamTrade maps one stream frame into a Trade. ok is false for a
// frame that carries no usable trade (a non-trade event or an unparsable
// price); parseErr is reserved for a payload that is not JSON at all.
func parseBinanceStreamTrade(payload []byte) (Trade, bool, error) {
	var envelope binanceStreamEnvelope
	if err := json.Unmarshal(payload, &envelope); err != nil {
		return Trade{}, false, fmt.Errorf("decode binance stream payload: %w", err)
	}
	trade := envelope.Data
	if trade == nil {
		var single binanceStreamTrade
		if err := json.Unmarshal(payload, &single); err != nil {
			return Trade{}, false, fmt.Errorf("decode binance stream payload: %w", err)
		}
		trade = &single
	}
	if trade.EventType != "" && trade.EventType != "aggTrade" {
		return Trade{}, false, nil
	}
	if trade.Symbol == "" {
		return Trade{}, false, nil
	}
	price, err := parseFloat(trade.Price)
	if err != nil || price <= 0 {
		return Trade{}, false, nil
	}
	size, err := parseFloat(trade.Quantity)
	if err != nil || size < 0 {
		return Trade{}, false, nil
	}
	ts := trade.Time
	if ts <= 0 {
		ts = time.Now().UnixMilli()
	}
	symbol := strings.ToUpper(trade.Symbol)
	return Trade{
		Symbol:    symbol,
		CursorKey: symbol,
		Source:    "binance",
		Cursor:    trade.AggregateID,
		Price:     price,
		Size:      size,
		Buy:       !trade.Maker,
		TsMillis:  ts,
	}, true, nil
}
