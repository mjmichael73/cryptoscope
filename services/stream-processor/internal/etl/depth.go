package etl

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/store"
)

// Depth persists order-book snapshots consumed from the depth topic.
//
// A snapshot is already aggregated by the venue and carries no candle state,
// so there is no in-memory window to restore: the handler parses the record and
// writes it durably. A malformed record is dropped with a log instead of being
// retried forever, because redelivery cannot make bad JSON valid.
type Depth struct {
	depth    store.DepthStore
	tenantID string
	logger   *slog.Logger
}

// NewDepth builds a depth handler. The tenant id matches the one the candle
// path writes, keeping market data readable through the tenant-scoped query
// service.
func NewDepth(depthStore store.DepthStore, tenantID string, logger *slog.Logger) *Depth {
	return &Depth{depth: depthStore, tenantID: tenantID, logger: logger}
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
	return nil
}
