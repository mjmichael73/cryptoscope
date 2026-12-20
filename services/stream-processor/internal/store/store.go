// Package store defines the persistence ports for the stream processor and the
// concrete adapters that implement them.
//
// The ETL logic depends only on the interfaces here, which keeps it decoupled
// from ClickHouse and MongoDB and lets us test it with fakes.
package store

import (
	"context"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

// RawArchive stores the raw ingested payloads for audit and replay.
type RawArchive interface {
	SaveTick(ctx context.Context, tenantID string, tick domain.Tick) error
}

// CandleStore persists finalized candles for the analytics read side.
type CandleStore interface {
	// SaveCandles upserts a batch. The write must be idempotent so a redelivery
	// converges rather than duplicating rows.
	SaveCandles(ctx context.Context, tenantID string, candles []domain.Candle) error
}

// LargePrintStore persists individual trades above the ingest notional
// threshold so the read side can mark them on a chart.
type LargePrintStore interface {
	// SaveLargePrints appends prints for one symbol. The write must be
	// idempotent so a redelivered tick does not duplicate a marker.
	SaveLargePrints(ctx context.Context, tenantID, symbol string, prints []domain.LargePrint) error
}

// DepthStore persists order-book snapshots for the liquidity read side.
type DepthStore interface {
	// SaveDepthSnapshot appends one complete book observation. The write must
	// be idempotent so a redelivered message converges instead of duplicating
	// a row.
	SaveDepthSnapshot(ctx context.Context, tenantID string, snapshot domain.DepthSnapshot) error
}

// LiquidationStore persists forced orders for the derivatives read side.
type LiquidationStore interface {
	// SaveLiquidation appends one forced order. The write must be idempotent
	// so a redelivered message converges instead of duplicating a row.
	SaveLiquidation(ctx context.Context, tenantID string, liquidation domain.Liquidation) error
}

// EventPublisher emits domain events for downstream consumers (alert-service).
type EventPublisher interface {
	Publish(ctx context.Context, key string, value any) error
}

// DeadLetterPublisher emits a copy of input that could not be processed. It is
// separate from EventPublisher so the malformed-traffic topic is configured
// independently; a publish failure must reach the caller so the source record
// is retried rather than lost.
type DeadLetterPublisher interface {
	Publish(ctx context.Context, key string, value any) error
}
