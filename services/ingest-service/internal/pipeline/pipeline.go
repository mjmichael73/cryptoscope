// Package pipeline turns fetched ticks into Kafka messages, dropping duplicates
// on the way. It is the heart of the ingest service.
package pipeline

import (
	"context"
	"log/slog"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// Deduper reserves a dedupe key while its work is in flight and records the
// reservation as completed once the work succeeds. A reservation that is never
// confirmed, for example because publishing failed, must not suppress a retry.
type Deduper interface {
	// Claim reserves key. It returns ok=false when the key is already reserved
	// or completed, and a token identifying the reservation otherwise.
	Claim(ctx context.Context, key string) (token string, ok bool, err error)
	// Confirm marks the reservation completed so future callers skip the key.
	Confirm(ctx context.Context, key, token string) error
	// Release abandons the reservation so the key can be claimed again.
	Release(ctx context.Context, key, token string) error
}

// Publisher sends a tick downstream, keyed by symbol so a symbol's ticks stay
// ordered within a partition.
type Publisher interface {
	Publish(ctx context.Context, key string, value any) error
}

// Pipeline validates, deduplicates, and publishes ticks.
type Pipeline struct {
	deduper   Deduper
	publisher Publisher
	logger    *slog.Logger
}

// New builds a Pipeline.
func New(deduper Deduper, publisher Publisher, logger *slog.Logger) *Pipeline {
	return &Pipeline{deduper: deduper, publisher: publisher, logger: logger}
}

// Result summarizes what happened to a batch of ticks.
type Result struct {
	Published int
	Skipped   int
	Invalid   int
}

// Process handles a batch of ticks. Invalid ticks are counted and dropped,
// duplicates are skipped, and the rest are published. A tick is marked as seen
// only after it is published; a publish failure stops the batch, releases the
// tick's reservation, and returns the error so the caller can retry.
func (p *Pipeline) Process(ctx context.Context, ticks []domain.Tick) (Result, error) {
	var result Result
	for _, tick := range ticks {
		if !tick.Valid() {
			result.Invalid++
			continue
		}

		key := tick.DedupeKey()
		token, claimed, err := p.deduper.Claim(ctx, key)
		if err != nil {
			return result, err
		}
		if !claimed {
			result.Skipped++
			continue
		}

		if err := p.publisher.Publish(ctx, tick.Symbol, tick); err != nil {
			// The tick was never published, so drop the reservation and let the
			// next poll retry it instead of treating it as a duplicate forever.
			if releaseErr := p.deduper.Release(ctx, key, token); releaseErr != nil {
				p.logger.Warn("failed to release dedupe claim after publish failure",
					slog.String("symbol", tick.Symbol),
					slog.String("error", releaseErr.Error()),
				)
			}
			return result, err
		}

		if err := p.deduper.Confirm(ctx, key, token); err != nil {
			return result, err
		}
		result.Published++
	}

	p.logger.Info("processed tick batch",
		slog.Int("published", result.Published),
		slog.Int("skipped", result.Skipped),
		slog.Int("invalid", result.Invalid),
	)
	return result, nil
}
