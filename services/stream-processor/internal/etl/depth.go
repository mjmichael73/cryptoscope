package etl

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/store"
)

const eventTypeDepthUpdated = "depth_updated"

// Depth persists order-book snapshots consumed from the depth topic and
// announces each stored snapshot's imbalance on the domain-events topic.
//
// A snapshot is already aggregated by the venue and carries no candle state,
// so there is no in-memory window to restore: the handler parses the record,
// writes it durably, and publishes the scalar summary the alert service
// evaluates book-imbalance rules on. A malformed record is dropped with a log
// instead of being retried forever, because redelivery cannot make bad JSON
// valid.
type Depth struct {
	depth       store.DepthStore
	publisher   store.EventPublisher
	eventsTopic string
	tenantID    string
	logger      *slog.Logger
}

// NewDepth builds a depth handler. The tenant id matches the one the candle
// path writes, keeping market data readable through the tenant-scoped query
// service.
func NewDepth(
	depthStore store.DepthStore,
	publisher store.EventPublisher,
	eventsTopic string,
	tenantID string,
	logger *slog.Logger,
) *Depth {
	return &Depth{
		depth:       depthStore,
		publisher:   publisher,
		eventsTopic: eventsTopic,
		tenantID:    tenantID,
		logger:      logger,
	}
}

// Handle processes one raw depth message.
func (d *Depth) Handle(ctx context.Context, msg domain.Message) error {
	var snapshot domain.DepthSnapshot
	if err := json.Unmarshal(msg.Value, &snapshot); err != nil {
		d.logger.Warn("discarding unparseable depth snapshot",
			slog.Int64("offset", msg.Offset),
			slog.String("error", err.Error()),
		)
		return nil
	}
	if snapshot.Symbol == "" || snapshot.TsMillis <= 0 || len(snapshot.Bids) == 0 || len(snapshot.Asks) == 0 {
		d.logger.Warn("discarding incomplete depth snapshot",
			slog.String("symbol", snapshot.Symbol),
			slog.Int64("offset", msg.Offset),
		)
		return nil
	}
	if err := d.depth.SaveDepthSnapshot(ctx, d.tenantID, snapshot); err != nil {
		return fmt.Errorf("save depth snapshot: %w", err)
	}

	summary := summarizeDepth(snapshot)
	if summary.BidSize+summary.AskSize <= 0 {
		// An empty book has no pressure to compare; the snapshot is still stored.
		return nil
	}
	// The clickhouse write is idempotent for a redelivered record, so a publish
	// failure can safely return an error and let Kafka retry both steps.
	event := domain.DepthUpdatedEvent{
		EventType:   eventTypeDepthUpdated,
		AggregateID: fmt.Sprintf("%s:%d", snapshot.Symbol, snapshot.TsMillis),
		TenantID:    d.tenantID,
		Data:        summary,
		Timestamp:   snapshot.TsMillis,
	}
	if err := d.publisher.Publish(ctx, snapshot.Symbol, event); err != nil {
		return fmt.Errorf("publish depth event: %w", err)
	}
	return nil
}

// summarizeDepth reduces a snapshot to the resting-size imbalance, using the
// same (bid - ask) / (bid + ask) definition as the query-service read.
func summarizeDepth(snapshot domain.DepthSnapshot) domain.DepthImbalance {
	bidSize := 0.0
	for _, level := range snapshot.Bids {
		bidSize += level.Size
	}
	askSize := 0.0
	for _, level := range snapshot.Asks {
		askSize += level.Size
	}
	imbalance := 0.0
	if bidSize+askSize > 0 {
		imbalance = (bidSize - askSize) / (bidSize + askSize)
	}
	return domain.DepthImbalance{
		Symbol:    snapshot.Symbol,
		TsMillis:  snapshot.TsMillis,
		Imbalance: imbalance,
		BidSize:   bidSize,
		AskSize:   askSize,
	}
}
