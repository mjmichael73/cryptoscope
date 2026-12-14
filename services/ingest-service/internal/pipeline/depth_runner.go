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

// DepthRunner publishes order-book snapshots from long-lived depth streams.
//
// Unlike ticks, snapshots are already complete observations at their own
// cadence, so there is nothing to batch: each valid snapshot is published as it
// arrives, keyed by symbol so one symbol's book stays ordered in its partition.
type DepthRunner struct {
	streams   []source.DepthStream
	symbols   []string
	publisher Publisher
	logger    *slog.Logger
}

// NewDepthRunner builds a DepthRunner.
func NewDepthRunner(
	streams []source.DepthStream,
	symbols []string,
	publisher Publisher,
	logger *slog.Logger,
) *DepthRunner {
	return &DepthRunner{streams: streams, symbols: symbols, publisher: publisher, logger: logger}
}

// Run starts every depth stream and blocks until the context is cancelled. A
// stream that stops with an unexpected error is logged; the others keep
// running, and the runner only returns when its caller's context ends.
func (r *DepthRunner) Run(ctx context.Context) error {
	streamCtx, cancel := context.WithCancel(ctx)
	defer cancel()

	var wg sync.WaitGroup
	for _, stream := range r.streams {
		wg.Add(1)
		go func(stream source.DepthStream) {
			defer wg.Done()
			err := stream.Run(streamCtx, r.symbols, r.publish)
			if err != nil && !errors.Is(err, context.Canceled) {
				r.logger.Error("depth stream stopped",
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

// publish validates one snapshot and sends it downstream.
func (r *DepthRunner) publish(snapshot domain.DepthSnapshot) {
	if !snapshot.Valid() {
		r.logger.Warn("discarding invalid depth snapshot",
			slog.String("symbol", snapshot.Symbol),
			slog.String("source", snapshot.Source),
		)
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := r.publisher.Publish(ctx, snapshot.Symbol, snapshot); err != nil {
		r.logger.Error("publishing depth snapshot failed",
			slog.String("symbol", snapshot.Symbol),
			slog.String("error", err.Error()),
		)
	}
}
