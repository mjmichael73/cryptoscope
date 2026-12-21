package etl

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/store"
)

const eventTypeLiquidationUpdated = "liquidation_updated"

// Liquidations persists forced orders consumed from the liquidation topic and
// announces each stored order on the domain-events topic.
//
// A forced order is a complete observation with no candle state, so the
// handler parses the record, writes it durably, and publishes the event the
// alert service evaluates liquidation rules on. A malformed record is dropped
// with a log instead of being retried forever, because redelivery cannot make
// bad JSON valid.
type Liquidations struct {
	liquidations store.LiquidationStore
	publisher    store.EventPublisher
	eventsTopic  string
	tenantID     string
	logger       *slog.Logger
}

// NewLiquidations builds a liquidation handler. The tenant id matches the one
// the candle path writes, keeping market data readable through the
// tenant-scoped query service and the event tenant-scoped for alert rules.
func NewLiquidations(
	liquidations store.LiquidationStore,
	publisher store.EventPublisher,
	eventsTopic string,
	tenantID string,
	logger *slog.Logger,
) *Liquidations {
	return &Liquidations{
		liquidations: liquidations,
		publisher:    publisher,
		eventsTopic:  eventsTopic,
		tenantID:     tenantID,
		logger:       logger,
	}
}

// Handle processes one raw liquidation message.
func (l *Liquidations) Handle(ctx context.Context, msg domain.Message) error {
	var liquidation domain.Liquidation
	if err := json.Unmarshal(msg.Value, &liquidation); err != nil {
		l.logger.Warn("discarding unparseable liquidation",
			"offset", msg.Offset,
			"error", err.Error(),
		)
		return nil
	}
	if liquidation.Symbol == "" || liquidation.TsMillis <= 0 ||
		liquidation.Price <= 0 || liquidation.Size <= 0 ||
		(liquidation.Side != "long" && liquidation.Side != "short") {
		l.logger.Warn("discarding incomplete liquidation",
			"symbol", liquidation.Symbol,
			"offset", msg.Offset,
		)
		return nil
	}
	if err := l.liquidations.SaveLiquidation(ctx, l.tenantID, liquidation); err != nil {
		return fmt.Errorf("save liquidation: %w", err)
	}

	// The clickhouse write is idempotent for a redelivered record, so a publish
	// failure can safely return an error and let Kafka retry both steps.
	event := domain.LiquidationUpdatedEvent{
		EventType:   eventTypeLiquidationUpdated,
		AggregateID: fmt.Sprintf("%s:%d", liquidation.Symbol, liquidation.TsMillis),
		TenantID:    l.tenantID,
		Data:        liquidation,
		Timestamp:   liquidation.TsMillis,
	}
	if err := l.publisher.Publish(ctx, liquidation.Symbol, event); err != nil {
		return fmt.Errorf("publish liquidation event: %w", err)
	}
	return nil
}
