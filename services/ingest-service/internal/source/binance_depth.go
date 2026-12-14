package source

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// DepthSink receives parsed order-book snapshots from a long-lived stream.
type DepthSink func(domain.DepthSnapshot)

// DepthStream is a long-lived order-book subscription. Run reconnects with
// backoff until the context is cancelled and must never block on one
// connection.
type DepthStream interface {
	Name() string
	Run(ctx context.Context, symbols []string, sink DepthSink) error
}

const (
	// binanceDepthLevels is the number of price levels per side requested from
	// Binance's partial book depth stream. Twenty levels are enough for a
	// liquidity heatmap and keep the Kafka records small.
	binanceDepthLevels = 20
	// binanceDepthUpdate is the snapshot cadence. One second matches the tick
	// pipeline's aggregation grain: faster snapshots would mostly repeat the
	// same book.
	binanceDepthUpdate = "1000ms"
)

// BinanceDepthStream subscribes to partial book depth over the public Binance
// WebSocket stream (for example btcusdt@depth20@1000ms).
//
// Partial depth sends the full top-N book on every frame, so no local book
// maintenance or resync is needed: each frame is a complete snapshot. Diff
// depth would be cheaper on the wire but requires snapshot/diff reconciliation
// and gap recovery, which is not worth it for a top-20 view.
type BinanceDepthStream struct {
	cfg StreamConfig
}

// NewBinanceDepthStream builds a Binance depth stream. Zero config fields fall
// back to the defaults documented on StreamConfig.
func NewBinanceDepthStream(cfg StreamConfig) *BinanceDepthStream {
	return &BinanceDepthStream{cfg: cfg.withDefaults()}
}

// Name returns the provider name.
func (s *BinanceDepthStream) Name() string { return "binance" }

// Run subscribes to symbols until ctx is cancelled, one connection per chunk of
// symbols, and forwards every parsed snapshot to sink.
func (s *BinanceDepthStream) Run(ctx context.Context, symbols []string, sink DepthSink) error {
	if len(symbols) == 0 {
		return nil
	}
	chunks := splitSymbols(symbols, binanceMaxStreamsPerConnection)
	if len(chunks) == 1 {
		return s.runChunk(ctx, chunks[0], sink)
	}

	chunkCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	errs := make(chan error, len(chunks))
	var wg sync.WaitGroup
	for _, chunk := range chunks {
		wg.Add(1)
		go func(chunk []string) {
			defer wg.Done()
			errs <- s.runChunk(chunkCtx, chunk, sink)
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
		cancel()
		<-done
		return err
	}
}

// runChunk keeps one connection alive, reconnecting with backoff.
func (s *BinanceDepthStream) runChunk(ctx context.Context, symbols []string, sink DepthSink) error {
	return runReconnectLoop(
		ctx,
		s.cfg.Logger,
		"binance depth stream disconnected, reconnecting",
		[]any{slog.Int("symbols", len(symbols))},
		s.cfg.BackoffBase,
		s.cfg.BackoffMax,
		func(ctx context.Context) error { return s.consume(ctx, symbols, sink) },
		func(context.Context) {},
	)
}

// consume handles one connection: dial, then read and parse snapshots until the
// peer or the context closes it.
func (s *BinanceDepthStream) consume(ctx context.Context, symbols []string, sink DepthSink) error {
	conn, stop, err := dialStream(ctx, s.cfg.Dialer, binanceDepthEndpoint(s.cfg.URL, symbols))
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
			return fmt.Errorf("read binance depth stream: %w", err)
		}
		snapshot, ok, parseErr := parseBinanceDepthFrame(payload)
		if parseErr != nil {
			// One malformed frame must not drop the subscription.
			s.cfg.Logger.Warn("discarding malformed binance depth payload",
				slog.String("error", parseErr.Error()),
			)
			continue
		}
		if !ok {
			continue
		}
		sink(snapshot)
	}
}

// binanceDepthEndpoint builds the combined-stream URL for the partial depth
// streams of symbols.
func binanceDepthEndpoint(base string, symbols []string) string {
	streams := make([]string, 0, len(symbols))
	seen := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		stream := strings.ToLower(symbol) + "@depth" + strconv.Itoa(binanceDepthLevels) + "@" + binanceDepthUpdate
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

// binanceDepthEnvelope is the combined-stream wrapper. The partial-depth
// payload carries no symbol field; the stream name identifies it.
type binanceDepthEnvelope struct {
	Stream string            `json:"stream"`
	Data   *binanceDepthBook `json:"data"`
}

type binanceDepthBook struct {
	LastUpdateID int64       `json:"lastUpdateId"`
	Bids         [][2]string `json:"bids"`
	Asks         [][2]string `json:"asks"`
}

// parseBinanceDepthFrame maps one stream frame into a DepthSnapshot. ok is
// false for a frame that carries no usable book.
func parseBinanceDepthFrame(payload []byte) (domain.DepthSnapshot, bool, error) {
	var envelope binanceDepthEnvelope
	if err := json.Unmarshal(payload, &envelope); err != nil {
		return domain.DepthSnapshot{}, false, fmt.Errorf("decode binance depth payload: %w", err)
	}
	symbol := strings.ToUpper(strings.SplitN(envelope.Stream, "@", 2)[0])
	if symbol == "" || envelope.Data == nil {
		return domain.DepthSnapshot{}, false, nil
	}
	bids := parseDepthLevels(envelope.Data.Bids)
	asks := parseDepthLevels(envelope.Data.Asks)
	if len(bids) == 0 || len(asks) == 0 {
		return domain.DepthSnapshot{}, false, nil
	}
	return domain.DepthSnapshot{
		Symbol:   symbol,
		Source:   "binance",
		TsMillis: time.Now().UnixMilli(),
		Bids:     bids,
		Asks:     asks,
	}, true, nil
}

// parseDepthLevels converts the wire's string pairs into levels, skipping
// malformed ones instead of failing the whole frame.
func parseDepthLevels(raw [][2]string) []domain.DepthLevel {
	levels := make([]domain.DepthLevel, 0, len(raw))
	for _, pair := range raw {
		price, err := strconv.ParseFloat(pair[0], 64)
		if err != nil || price <= 0 {
			continue
		}
		size, err := strconv.ParseFloat(pair[1], 64)
		if err != nil || size < 0 {
			continue
		}
		levels = append(levels, domain.DepthLevel{Price: price, Size: size})
	}
	return levels
}
