// Package etl ties the consumer, aggregator, and stores together.
//
// The flow is deliberately simple: read a tick, archive it, fold it into the
// aggregator, and persist any candles the tick closed. Offsets are committed
// only after the work is durable, which keeps processing at-least-once.
//
// When a candle closes the processor also publishes a candle_updated domain
// event so downstream services (alert-service) can evaluate rules against the
// new bar.
package etl

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"time"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/aggregate"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/store"
)

const eventTypeCandleUpdated = "candle_updated"

const eventTypeLargePrintUpdated = "large_print_updated"

// Processor folds ticks into candles and persists both sides.
type Processor struct {
	aggregator  *aggregate.Aggregator
	archive     store.RawArchive
	candles     store.CandleStore
	prints      store.LargePrintStore
	publisher   store.EventPublisher
	deadLetters store.DeadLetterPublisher
	eventsTopic string
	tenantID    string
	logger      *slog.Logger
}

// Options is everything a Processor needs. Fields are named at the call site,
// which keeps the two stores that share one ClickHouse connection readable.
type Options struct {
	Aggregator  *aggregate.Aggregator
	Archive     store.RawArchive
	Candles     store.CandleStore
	Prints      store.LargePrintStore
	Publisher   store.EventPublisher
	DeadLetters store.DeadLetterPublisher
	EventsTopic string
	TenantID    string
	Logger      *slog.Logger
}

// New builds a Processor. The tenant id is passed in because, in this
// single-tenant ingestion path, every tick belongs to the platform tenant;
// per-tenant routing lives at the gateway.
func New(opts Options) *Processor {
	return &Processor{
		aggregator:  opts.Aggregator,
		archive:     opts.Archive,
		candles:     opts.Candles,
		prints:      opts.Prints,
		publisher:   opts.Publisher,
		deadLetters: opts.DeadLetters,
		eventsTopic: opts.EventsTopic,
		tenantID:    opts.TenantID,
		logger:      opts.Logger,
	}
}

// Handle processes a single raw Kafka message. It returns an error when the
// work is not durable so the caller can avoid committing the offset. A payload
// that is not valid JSON cannot be retried into success, so a copy is written to
// the dead-letter topic instead; if that copy cannot be written the error is
// returned and the message stays uncommitted for redelivery.
func (p *Processor) Handle(ctx context.Context, msg domain.Message) error {
	var tick domain.Tick
	if err := json.Unmarshal(msg.Value, &tick); err != nil {
		return p.deadLetter(ctx, msg, err)
	}

	if err := p.archive.SaveTick(ctx, p.tenantID, tick); err != nil {
		return err
	}

	// Prints are persisted per observation, not per candle: they carry the
	// trade's own time, which a bar cannot reconstruct.
	if len(tick.LargePrints) > 0 {
		if err := p.prints.SaveLargePrints(ctx, p.tenantID, tick.Symbol, tick.LargePrints); err != nil {
			return err
		}
		if err := p.publishPrintEvents(ctx, tick.Symbol, tick.LargePrints); err != nil {
			return err
		}
	}

	checkpoint := p.aggregator.Checkpoint()
	closed := p.aggregator.Add(tick)
	if len(closed) == 0 {
		return nil
	}

	// Add advances the in-memory window before the closed bar is durable. Keep
	// the pre-tick state until both the candle write and event publish succeed,
	// so a Kafka retry cannot fold the same rollover tick into the next bar.
	durable := false
	defer func() {
		if !durable {
			p.aggregator.Restore(checkpoint)
		}
	}()

	if err := p.candles.SaveCandles(ctx, p.tenantID, closed); err != nil {
		return err
	}

	if err := p.publishEvents(ctx, closed); err != nil {
		return err
	}
	durable = true
	return nil
}

// deadLetter publishes a copy of msg with the parse error and its source
// coordinates. A failed publish is returned so the caller retries the record.
func (p *Processor) deadLetter(ctx context.Context, msg domain.Message, cause error) error {
	record := domain.DeadLetter{
		SourceTopic: msg.Topic,
		Partition:   msg.Partition,
		Offset:      msg.Offset,
		Key:         msg.Key,
		Error:       cause.Error(),
		Payload:     msg.Value,
		FailedAtMs:  time.Now().UnixMilli(),
	}
	key := msg.Key
	if key == "" {
		key = fmt.Sprintf("%s:%d:%d", msg.Topic, msg.Partition, msg.Offset)
	}
	if err := p.deadLetters.Publish(ctx, key, record); err != nil {
		return fmt.Errorf("publish dead letter for %s[%d]@%d: %w", msg.Topic, msg.Partition, msg.Offset, err)
	}
	p.logger.Warn("dead-lettered malformed tick",
		slog.String("topic", msg.Topic),
		slog.Int("partition", msg.Partition),
		slog.Int64("offset", msg.Offset),
		slog.String("error", cause.Error()),
	)
	return nil
}

// Flush persists any open candles. Call it on shutdown.
func (p *Processor) Flush(ctx context.Context) error {
	closed := p.aggregator.Flush()
	if len(closed) == 0 {
		return nil
	}
	return p.candles.SaveCandles(ctx, p.tenantID, closed)
}

func (p *Processor) publishEvents(ctx context.Context, candles []domain.Candle) error {
	for _, c := range candles {
		event := domain.CandleUpdatedEvent{
			EventType:   eventTypeCandleUpdated,
			AggregateID: fmt.Sprintf("%s:%s:%d", c.Symbol, c.Interval, c.OpenTimeMs),
			TenantID:    p.tenantID,
			Data:        c,
			Timestamp:   c.OpenTimeMs + aggregate.IntervalMs[c.Interval],
		}
		if err := p.publisher.Publish(ctx, c.Symbol, event); err != nil {
			return err
		}
	}
	return nil
}

// publishPrintEvents announces each stored print so the alert service can
// evaluate large-print comparators. The ClickHouse write is idempotent for a
// redelivered tick and the alert service dedupes by print identity, so a
// publish failure can return an error and let Kafka retry both steps.
func (p *Processor) publishPrintEvents(ctx context.Context, symbol string, prints []domain.LargePrint) error {
	for _, print := range prints {
		event := domain.LargePrintUpdatedEvent{
			EventType:   eventTypeLargePrintUpdated,
			AggregateID: fmt.Sprintf("%s:%d", symbol, print.TsMillis),
			TenantID:    p.tenantID,
			Data: domain.LargePrintEventData{
				Symbol:   symbol,
				TsMillis: print.TsMillis,
				Price:    print.Price,
				Size:     print.Size,
				Buy:      print.Buy,
				Notional: print.Notional,
			},
			Timestamp: print.TsMillis,
		}
		if err := p.publisher.Publish(ctx, symbol, event); err != nil {
			return err
		}
	}
	return nil
}
