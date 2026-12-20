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

// LiquidationRunner publishes forced orders from long-lived streams.
//
// Like depth snapshots, a liquidation is a complete observation at its own
// cadence, so there is nothing to batch: each valid record is published as it
// arrives, keyed by symbol so one symbol's events stay ordered in its
// partition.
type LiquidationRunner struct {
	streams   []source.LiquidationStream
	symbols   []string
	publisher Publisher
	logger    *slog.Logger
}

// NewLiquidationRunner builds a LiquidationRunner.
func NewLiquidationRunner(
	streams []source.LiquidationStream,
	symbols []string,
	publisher Publisher,
	logger *slog.Logger,
) *LiquidationRunner {
	return &LiquidationRunner{streams: streams, symbols: symbols, publisher: publisher, logger: logger}
}

// Run starts every stream and blocks until the context is cancelled. A stream
// that stops with an unexpected error is logged; the others keep running.
func (r *LiquidationRunner) Run(ctx context.Context) error {
	streamCtx, cancel := context.WithCancel(ctx)
	defer cancel()

	var wg sync.WaitGroup
	for _, stream := range r.streams {
		wg.Add(1)
		go func(stream source.LiquidationStream) {
			defer wg.Done()
			err := stream.Run(streamCtx, r.symbols, r.publish)
			if err != nil && !errors.Is(err, context.Canceled) {
				r.logger.Error("liquidation stream stopped",
					slog.String("stream", stream.Name()),
					slog.String("error", err.Error()),
				)
			}
		}(stream)
	}

	<-ctx.Done()
	cancel()
	wg.Wait()
	return ctx.Err()
}

// publish validates one liquidation and sends it downstream.
func (r *LiquidationRunner) publish(liquidation domain.Liquidation) {
	if !liquidation.Valid() {
		r.logger.Warn("discarding invalid liquidation",
			slog.String("symbol", liquidation.Symbol),
			slog.String("source", liquidation.Source),
		)
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := r.publisher.Publish(ctx, liquidation.Symbol, liquidation); err != nil {
		r.logger.Error("publishing liquidation failed",
			slog.String("symbol", liquidation.Symbol),
			slog.String("error", err.Error()),
		)
	}
}
