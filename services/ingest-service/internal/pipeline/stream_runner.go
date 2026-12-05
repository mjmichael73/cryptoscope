package pipeline

import (
	"context"
	"errors"
	"log/slog"
	"sync"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
)

// TickMetrics records ticks published from trade streams. It is satisfied by
// *telemetry.Recorder and may be nil when metrics are not wired.
type TickMetrics interface {
	RecordStreamTick(source, symbol string)
}

// TradeStream is a long-lived provider trade stream. It is satisfied by the
// WebSocket sources and kept as an interface so the runner can be tested
// without a network.
type TradeStream interface {
	Name() string
	Run(ctx context.Context, symbols []string, sink source.TradeSink) error
}

// StreamRunner publishes trades from long-lived streams.
//
// Streams deliver individual trades, but Kafka messages and the dedupe key work
// per second, so the runner folds them with a TradeBatcher and publishes one
// tick per symbol per second. Trades are published a second behind the wall
// clock so a bucket is complete before it is sent.
type StreamRunner struct {
	streams  []TradeStream
	symbols  []string
	flush    time.Duration
	pipeline *Pipeline
	logger   *slog.Logger
	// largePrintNotional is passed to the batcher so trades at or above it are
	// forwarded as chart markers. Zero disables collection.
	largePrintNotional float64
	// metrics records published stream ticks for coverage freshness. Optional.
	metrics TickMetrics
}

// NewStreamRunner builds a runner. A flush interval below one second is raised
// to one second, because the pipeline's dedupe key includes the second and a
// shorter cadence would drop ticks the batcher cannot separate.
func NewStreamRunner(
	streams []TradeStream,
	symbols []string,
	flush time.Duration,
	pipeline *Pipeline,
	logger *slog.Logger,
) *StreamRunner {
	if flush < time.Second {
		flush = time.Second
	}
	return &StreamRunner{
		streams:  streams,
		symbols:  symbols,
		flush:    flush,
		pipeline: pipeline,
		logger:   logger,
	}
}

// SetLargePrintNotional configures the notional threshold at or above which a
// streamed trade is forwarded as a large-print marker.
func (r *StreamRunner) SetLargePrintNotional(notional float64) {
	r.largePrintNotional = notional
}

// SetTickMetrics enables per-tick coverage recording for published batches.
func (r *StreamRunner) SetTickMetrics(metrics TickMetrics) {
	r.metrics = metrics
}

// Run starts every stream and publishes completed one-second buckets until the
// context is cancelled. On shutdown the open buckets are drained and published
// with a fresh context, because the cancelled one cannot reach Kafka.
func (r *StreamRunner) Run(ctx context.Context) error {
	batcher := source.NewTradeBatcherWithThreshold(r.largePrintNotional)
	streamCtx, cancel := context.WithCancel(ctx)
	defer cancel()

	var wg sync.WaitGroup
	for _, stream := range r.streams {
		wg.Add(1)
		go func(stream TradeStream) {
			defer wg.Done()
			err := stream.Run(streamCtx, r.symbols, batcher.Add)
			if err != nil && !errors.Is(err, context.Canceled) {
				r.logger.Error("trade stream stopped",
					slog.String("stream", stream.Name()),
					slog.String("error", err.Error()),
				)
			}
		}(stream)
	}

	ticker := time.NewTicker(r.flush)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			cancel()
			wg.Wait()

			drainCtx, drainCancel := context.WithTimeout(context.Background(), 5*time.Second)
			r.publish(drainCtx, batcher.Drain())
			drainCancel()
			return ctx.Err()
		case now := <-ticker.C:
			r.publish(ctx, batcher.Flush(now.UnixMilli()))
		}
	}
}

// publish sends a batch through the same validate/dedupe/publish path the REST
// scheduler uses.
func (r *StreamRunner) publish(ctx context.Context, ticks []domain.Tick) {
	if len(ticks) == 0 {
		return
	}
	result, err := r.pipeline.Process(ctx, ticks)
	if err != nil {
		r.logger.Error("pipeline process failed",
			slog.Int("ticks", len(ticks)),
			slog.String("error", err.Error()),
		)
		return
	}
	r.logger.Debug("processed stream batch",
		slog.Int("published", result.Published),
		slog.Int("skipped", result.Skipped),
		slog.Int("invalid", result.Invalid),
	)
	if r.metrics != nil {
		// Record freshness per series name the tick was priced under, so a
		// silent series is distinguishable from a quiet market in metrics.
		for _, tick := range ticks {
			r.metrics.RecordStreamTick(tick.Source, tick.Symbol)
		}
	}
}
