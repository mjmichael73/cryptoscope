package etl

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"strings"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/aggregate"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

// ---------------------------------------------------------------------------
// Fakes
// ---------------------------------------------------------------------------

type fakeArchive struct {
	saved []domain.Tick
	err   error
}

func (f *fakeArchive) SaveTick(_ context.Context, _ string, tick domain.Tick) error {
	if f.err != nil {
		return f.err
	}
	f.saved = append(f.saved, tick)
	return nil
}

type fakeCandles struct {
	saved []domain.Candle
	err   error
}

func (f *fakeCandles) SaveCandles(_ context.Context, _ string, candles []domain.Candle) error {
	if f.err != nil {
		return f.err
	}
	f.saved = append(f.saved, candles...)
	return nil
}

type savedPrint struct {
	symbol string
	print  domain.LargePrint
}

type fakePrints struct {
	saved []savedPrint
	err   error
}

func (f *fakePrints) SaveLargePrints(_ context.Context, _ string, symbol string, prints []domain.LargePrint) error {
	if f.err != nil {
		return f.err
	}
	for _, print := range prints {
		f.saved = append(f.saved, savedPrint{symbol: symbol, print: print})
	}
	return nil
}

type fakeDeadLetters struct {
	keys      []string
	published []domain.DeadLetter
	err       error
}

func (f *fakeDeadLetters) Publish(_ context.Context, key string, value any) error {
	if f.err != nil {
		return f.err
	}
	record, ok := value.(domain.DeadLetter)
	if !ok {
		return nil
	}
	f.keys = append(f.keys, key)
	f.published = append(f.published, record)
	return nil
}

type fakePublisher struct {
	published      []domain.CandleUpdatedEvent
	printPublished []domain.LargePrintUpdatedEvent
	err            error
}

func (f *fakePublisher) Publish(_ context.Context, _ string, value any) error {
	if f.err != nil {
		return f.err
	}
	event, ok := value.(domain.CandleUpdatedEvent)
	if ok {
		f.published = append(f.published, event)
	}
	printEvent, ok := value.(domain.LargePrintUpdatedEvent)
	if ok {
		f.printPublished = append(f.printPublished, printEvent)
	}
	return nil
}

func newProcessor(archive *fakeArchive, candles *fakeCandles, publisher *fakePublisher) *Processor {
	return newProcessorWithDeadLetters(archive, candles, publisher, &fakeDeadLetters{})
}

func newProcessorWithDeadLetters(archive *fakeArchive, candles *fakeCandles, publisher *fakePublisher, deadLetters *fakeDeadLetters) *Processor {
	return newProcessorWithPrints(archive, candles, publisher, deadLetters, &fakePrints{})
}

func newProcessorWithPrints(archive *fakeArchive, candles *fakeCandles, publisher *fakePublisher, deadLetters *fakeDeadLetters, prints *fakePrints) *Processor {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	return New(Options{
		Aggregator:  aggregate.New([]string{"1m"}),
		Archive:     archive,
		Candles:     candles,
		Prints:      prints,
		Publisher:   publisher,
		DeadLetters: deadLetters,
		EventsTopic: "domain.events",
		TenantID:    "tenant-1",
		Logger:      logger,
	})
}

func newProcessorIntervals(archive *fakeArchive, candles *fakeCandles, publisher *fakePublisher, intervals []string) *Processor {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	return New(Options{
		Aggregator:  aggregate.New(intervals),
		Archive:     archive,
		Candles:     candles,
		Prints:      &fakePrints{},
		Publisher:   publisher,
		DeadLetters: &fakeDeadLetters{},
		EventsTopic: "domain.events",
		TenantID:    "tenant-1",
		Logger:      logger,
	})
}

func payload(t *testing.T, tick domain.Tick) domain.Message {
	t.Helper()
	b, err := json.Marshal(tick)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	return domain.Message{Topic: "market.ticks.raw", Value: b}
}

// ---------------------------------------------------------------------------
// Basic Handle flow
// ---------------------------------------------------------------------------

func TestHandleArchivesAndAggregates(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle: %v", err)
	}

	if len(archive.saved) != 2 {
		t.Fatalf("expected 2 archived ticks, got %d", len(archive.saved))
	}
	if len(candles.saved) != 1 {
		t.Fatalf("expected 1 closed candle persisted, got %d", len(candles.saved))
	}
}

func TestHandleDropsMalformedPayload(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	if err := proc.Handle(context.Background(), domain.Message{Topic: "market.ticks.raw", Value: []byte("{not json")}); err != nil {
		t.Fatalf("malformed payload should not error, got %v", err)
	}
	if len(archive.saved) != 0 {
		t.Fatalf("malformed payload should not be archived")
	}
}

func TestHandleDeadLettersMalformedPayload(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	deadLetters := &fakeDeadLetters{}
	proc := newProcessorWithDeadLetters(archive, candles, &fakePublisher{}, deadLetters)

	raw := []byte("{not json")
	msg := domain.Message{Topic: "market.ticks.raw", Partition: 2, Offset: 77, Key: "BTCUSDT", Value: raw}
	if err := proc.Handle(context.Background(), msg); err != nil {
		t.Fatalf("dead-lettering a malformed payload should not error, got %v", err)
	}
	if len(deadLetters.published) != 1 {
		t.Fatalf("expected 1 dead letter, got %d", len(deadLetters.published))
	}
	record := deadLetters.published[0]
	if record.SourceTopic != msg.Topic || record.Partition != msg.Partition || record.Offset != msg.Offset {
		t.Fatalf("dead letter lost source coordinates: %+v", record)
	}
	if record.Key != msg.Key {
		t.Fatalf("expected key %s, got %s", msg.Key, record.Key)
	}
	if !bytes.Equal(record.Payload, raw) {
		t.Fatalf("expected original payload to be preserved, got %q", record.Payload)
	}
	if record.Error == "" {
		t.Fatal("expected the parse error on the dead letter")
	}
	if record.FailedAtMs == 0 {
		t.Fatal("expected failed_at_ms to be set")
	}
	if len(archive.saved) != 0 || len(candles.saved) != 0 {
		t.Fatal("malformed payload must not reach the stores")
	}
}

func TestHandleReturnsErrorWhenDeadLetterPublishFails(t *testing.T) {
	archive := &fakeArchive{}
	deadLetters := &fakeDeadLetters{err: errors.New("kafka down")}
	proc := newProcessorWithDeadLetters(archive, &fakeCandles{}, &fakePublisher{}, deadLetters)

	err := proc.Handle(context.Background(), domain.Message{Value: []byte("{not json")})
	if err == nil {
		t.Fatal("expected an error so the message stays uncommitted when dead-lettering fails")
	}
	if !strings.Contains(err.Error(), "publish dead letter") {
		t.Fatalf("expected the dead-letter failure to be reported, got %v", err)
	}
	if len(archive.saved) != 0 {
		t.Fatal("malformed payload must not be archived")
	}
}

func TestHandleDeadLetterKeyFallsBackToCoordinates(t *testing.T) {
	deadLetters := &fakeDeadLetters{}
	proc := newProcessorWithDeadLetters(&fakeArchive{}, &fakeCandles{}, &fakePublisher{}, deadLetters)

	if err := proc.Handle(context.Background(), domain.Message{Topic: "market.ticks.raw", Partition: 1, Offset: 9, Value: []byte("nope")}); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if len(deadLetters.published) != 1 {
		t.Fatalf("expected 1 dead letter, got %d", len(deadLetters.published))
	}
	if want := "market.ticks.raw:1:9"; deadLetters.keys[0] != want {
		t.Fatalf("dead-letter key: want %s, got %s", want, deadLetters.keys[0])
	}
}

func TestHandleEmptyPayload(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	// Empty JSON object — valid but with zero values.
	if err := proc.Handle(context.Background(), domain.Message{Value: []byte(`{}`)}); err != nil {
		t.Fatalf("empty payload should not error, got %v", err)
	}
	if len(archive.saved) != 1 {
		t.Fatalf("expected empty payload to be archived, got %d", len(archive.saved))
	}
}

// ---------------------------------------------------------------------------
// Error propagation
// ---------------------------------------------------------------------------

func TestHandleReturnsErrorWhenArchiveFails(t *testing.T) {
	archive := &fakeArchive{err: errors.New("boom")}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 1, TsMillis: 0})); err == nil {
		t.Fatal("expected error when archive fails")
	}
}

func TestHandleReturnsErrorWhenCandleStoreFails(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{err: errors.New("clickhouse down")}
	proc := newProcessor(archive, candles, &fakePublisher{})

	// First tick opens a candle.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	// Second tick closes a candle — candle store fails.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err == nil {
		t.Fatal("expected error when candle store fails on rollover")
	}
	// Archive should still have both ticks.
	if len(archive.saved) != 2 {
		t.Fatalf("expected 2 archived ticks, got %d", len(archive.saved))
	}

	// Once ClickHouse recovers, redelivery must close the original candle and
	// leave the rollover tick in the next bar exactly once.
	candles.err = nil
	rollover := payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})
	if err := proc.Handle(context.Background(), rollover); err != nil {
		t.Fatalf("retry after ClickHouse recovery: %v", err)
	}
	if len(candles.saved) != 1 || candles.saved[0].OpenTimeMs != 0 || candles.saved[0].Volume != 1 {
		t.Fatalf("retry did not persist the original closed candle once: %+v", candles.saved)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 210, Volume: 2, TsMillis: 70_000})); err != nil {
		t.Fatalf("handle tick after recovery: %v", err)
	}
	if err := proc.Flush(context.Background()); err != nil {
		t.Fatalf("flush after recovery: %v", err)
	}
	if len(candles.saved) != 2 || candles.saved[1].OpenTimeMs != 60_000 || candles.saved[1].Volume != 3 {
		t.Fatalf("rollover tick was lost or counted more than once: %+v", candles.saved)
	}
}

func TestHandleReturnsErrorWhenPublisherFails(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{err: errors.New("kafka down")}
	proc := newProcessor(archive, candles, publisher)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err == nil {
		t.Fatal("expected error when publisher fails")
	}
	// Candles should still be persisted even though publishing failed.
	if len(candles.saved) != 1 {
		t.Fatalf("expected 1 saved candle despite publisher error, got %d", len(candles.saved))
	}

	// The candle upsert succeeded, but the event publish did not. Kafka
	// redelivery must retry that same rollover without moving its volume into
	// the next open bar.
	publisher.err = nil
	rollover := payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})
	if err := proc.Handle(context.Background(), rollover); err != nil {
		t.Fatalf("retry after broker recovery: %v", err)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected the candle event to publish on retry, got %d", len(publisher.published))
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 210, Volume: 2, TsMillis: 70_000})); err != nil {
		t.Fatalf("handle tick after recovery: %v", err)
	}
	if err := proc.Flush(context.Background()); err != nil {
		t.Fatalf("flush after recovery: %v", err)
	}
	last := candles.saved[len(candles.saved)-1]
	if last.OpenTimeMs != 60_000 || last.Volume != 3 {
		t.Fatalf("rollover tick was lost or counted more than once: %+v", last)
	}
}

// ---------------------------------------------------------------------------
// Large-print domain events
// ---------------------------------------------------------------------------

func TestHandlePublishesLargePrintEvent(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	tick := domain.Tick{
		Symbol:   "BTCUSDT",
		Price:    100,
		Volume:   5,
		TsMillis: 1_000,
		LargePrints: []domain.LargePrint{
			{TsMillis: 900, Price: 100, Size: 5, Buy: true, Notional: 500},
		},
	}
	if err := proc.Handle(context.Background(), payload(t, tick)); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if len(publisher.printPublished) != 1 {
		t.Fatalf("expected one large-print event, got %d", len(publisher.printPublished))
	}
	event := publisher.printPublished[0]
	if event.EventType != "large_print_updated" || event.TenantID != "tenant-1" {
		t.Fatalf("unexpected event envelope: %+v", event)
	}
	if event.AggregateID != "BTCUSDT:900" {
		t.Fatalf("unexpected aggregate id: %s", event.AggregateID)
	}
	if event.Data.Symbol != "BTCUSDT" || event.Data.Notional != 500 || !event.Data.Buy {
		t.Fatalf("unexpected event data: %+v", event.Data)
	}
	if event.Timestamp != 900 {
		t.Fatalf("unexpected timestamp: %d", event.Timestamp)
	}
}

func TestHandlePublishesOneEventPerLargePrint(t *testing.T) {
	publisher := &fakePublisher{}
	proc := newProcessor(&fakeArchive{}, &fakeCandles{}, publisher)

	tick := domain.Tick{
		Symbol:   "BTCUSDT",
		Price:    100,
		Volume:   3,
		TsMillis: 1_000,
		LargePrints: []domain.LargePrint{
			{TsMillis: 800, Price: 100, Size: 1, Buy: true, Notional: 100},
			{TsMillis: 900, Price: 100, Size: 2, Buy: false, Notional: 200},
		},
	}
	if err := proc.Handle(context.Background(), payload(t, tick)); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if len(publisher.printPublished) != 2 {
		t.Fatalf("expected two large-print events, got %d", len(publisher.printPublished))
	}
}

func TestHandlePublishesNoLargePrintEventWithoutPrints(t *testing.T) {
	publisher := &fakePublisher{}
	proc := newProcessor(&fakeArchive{}, &fakeCandles{}, publisher)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 1_000})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if len(publisher.printPublished) != 0 {
		t.Fatalf("expected no large-print events, got %d", len(publisher.printPublished))
	}
}

func TestHandleReturnsErrorWhenLargePrintPublishFails(t *testing.T) {
	publisher := &fakePublisher{err: errors.New("kafka down")}
	proc := newProcessor(&fakeArchive{}, &fakeCandles{}, publisher)

	tick := domain.Tick{
		Symbol:      "BTCUSDT",
		Price:       100,
		Volume:      1,
		TsMillis:    1_000,
		LargePrints: []domain.LargePrint{{TsMillis: 900, Price: 100, Size: 1, Buy: true, Notional: 100}},
	}
	if err := proc.Handle(context.Background(), payload(t, tick)); err == nil {
		t.Fatal("expected error when large-print event publish fails")
	}
}

// ---------------------------------------------------------------------------
// Flush
// ---------------------------------------------------------------------------

func TestFlushPersistsOpenCandles(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	_ = proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0}))
	if err := proc.Flush(context.Background()); err != nil {
		t.Fatalf("flush: %v", err)
	}
	if len(candles.saved) != 1 {
		t.Fatalf("expected flushed candle, got %d", len(candles.saved))
	}
}

func TestFlushReturnsNilWhenNothingOpen(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	if err := proc.Flush(context.Background()); err != nil {
		t.Fatalf("flush on empty processor should not error, got %v", err)
	}
	if len(candles.saved) != 0 {
		t.Fatalf("flush on empty processor should not save candles, got %d", len(candles.saved))
	}
}

func TestFlushReturnsErrorWhenCandleStoreFails(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{err: errors.New("flush failed")}
	proc := newProcessor(archive, candles, &fakePublisher{})

	_ = proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0}))
	if err := proc.Flush(context.Background()); err == nil {
		t.Fatal("expected error when flush candle store fails")
	}
}

// ---------------------------------------------------------------------------
// Multi-interval ETL
// ---------------------------------------------------------------------------

func TestHandleMultiIntervalClosesMultipleCandles(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessorIntervals(archive, candles, publisher, []string{"1m", "1h"})

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle 1: %v", err)
	}
	// Tick at 1h boundary closes both 1m and 1h candles.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 3_600_000})); err != nil {
		t.Fatalf("handle 2: %v", err)
	}

	if len(candles.saved) != 2 {
		t.Fatalf("expected 2 saved candles (1m + 1h), got %d", len(candles.saved))
	}
	if len(publisher.published) != 2 {
		t.Fatalf("expected 2 published events, got %d", len(publisher.published))
	}

	intervals := map[string]bool{"1m": false, "1h": false}
	for _, c := range candles.saved {
		intervals[c.Interval] = true
	}
	for iv, seen := range intervals {
		if !seen {
			t.Fatalf("interval %s not in saved candles", iv)
		}
	}
}

// ---------------------------------------------------------------------------
// Event publishing details
// ---------------------------------------------------------------------------

func TestHandlePublishesCandleUpdatedEvent(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle 1: %v", err)
	}
	if len(publisher.published) != 0 {
		t.Fatalf("expected no events on first tick, got %d", len(publisher.published))
	}

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle 2: %v", err)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected 1 candle_updated event, got %d", len(publisher.published))
	}

	event := publisher.published[0]
	if event.EventType != "candle_updated" {
		t.Fatalf("expected event_type candle_updated, got %s", event.EventType)
	}
	if event.TenantID != "tenant-1" {
		t.Fatalf("expected tenant-1, got %s", event.TenantID)
	}
	if event.Data.Symbol != "BTCUSDT" {
		t.Fatalf("expected symbol BTCUSDT, got %s", event.Data.Symbol)
	}
	if event.Data.Close != 100 {
		t.Fatalf("expected close 100, got %v", event.Data.Close)
	}
	if event.AggregateID != "BTCUSDT:1m:0" {
		t.Fatalf("expected aggregate_id BTCUSDT:1m:0, got %s", event.AggregateID)
	}
}

func TestHandlePublishesEventForEveryClosedInterval(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 10, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle 1: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 20, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle 2: %v", err)
	}

	if len(publisher.published) != 1 {
		t.Fatalf("expected 1 published event, got %d", len(publisher.published))
	}
}

func TestHandleEventTimestampEqualsBucketEnd(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	// Bucket 0 for 1m = [0, 60 000). Event timestamp should be 60 000.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle 1: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle 2: %v", err)
	}

	if len(publisher.published) != 1 {
		t.Fatalf("expected 1 event, got %d", len(publisher.published))
	}
	wantTS := int64(60_000) // open_time(0) + interval_width(60 000)
	if publisher.published[0].Timestamp != wantTS {
		t.Fatalf("event timestamp: want %d, got %d", wantTS, publisher.published[0].Timestamp)
	}
}

func TestHandleEventAggregateIDFormat(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	// Bucket 60 000 for 1m.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 10, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 20, Volume: 1, TsMillis: 125_000})); err != nil {
		t.Fatalf("handle: %v", err)
	}

	wantID := "ETHUSDT:1m:60000"
	if publisher.published[0].AggregateID != wantID {
		t.Fatalf("aggregate_id: want %s, got %s", wantID, publisher.published[0].AggregateID)
	}
}

// ---------------------------------------------------------------------------
// Multi-symbol ETL
// ---------------------------------------------------------------------------

func TestHandleMultiSymbolIndependently(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle btc 1: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 10, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle eth 1: %v", err)
	}
	// Only BTCUSDT rolls over.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle btc 2: %v", err)
	}

	if len(candles.saved) != 1 {
		t.Fatalf("expected 1 saved candle (only BTC), got %d", len(candles.saved))
	}
	if candles.saved[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected BTCUSDT, got %s", candles.saved[0].Symbol)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected 1 event, got %d", len(publisher.published))
	}
}

func TestHandleMultiSymbolBothRollOver(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle btc: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 10, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle eth: %v", err)
	}
	// Both roll over.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle btc 2: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "ETHUSDT", Price: 20, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle eth 2: %v", err)
	}

	if len(candles.saved) != 2 {
		t.Fatalf("expected 2 saved candles, got %d", len(candles.saved))
	}
	if len(publisher.published) != 2 {
		t.Fatalf("expected 2 events, got %d", len(publisher.published))
	}
}

// ---------------------------------------------------------------------------
// Consecutive rollovers (long tick history)
// ---------------------------------------------------------------------------

func TestHandleConsecutiveRollovers(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	publisher := &fakePublisher{}
	proc := newProcessor(archive, candles, publisher)

	// Five ticks spanning five consecutive 1m buckets.
	timestamps := []int64{0, 65_000, 125_000, 185_000, 245_000}
	for i, ts := range timestamps {
		if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: float64(100 + i), Volume: 1, TsMillis: ts})); err != nil {
			t.Fatalf("handle %d: %v", i, err)
		}
	}

	// 4 rollovers → 4 closed candles + 1 open.
	if len(candles.saved) != 4 {
		t.Fatalf("expected 4 saved candles, got %d", len(candles.saved))
	}
	if len(publisher.published) != 4 {
		t.Fatalf("expected 4 events, got %d", len(publisher.published))
	}

	// All archived.
	if len(archive.saved) != 5 {
		t.Fatalf("expected 5 archived ticks, got %d", len(archive.saved))
	}
}

// ---------------------------------------------------------------------------
// Malformed payload does not skip subsequent ticks
// ---------------------------------------------------------------------------

func TestHandleMalformedPayloadThenValid(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessor(archive, candles, &fakePublisher{})

	// Malformed.
	_ = proc.Handle(context.Background(), domain.Message{Value: []byte("{bad")})
	// Valid.
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle after malformed: %v", err)
	}

	if len(archive.saved) != 1 {
		t.Fatalf("expected 1 archived tick after malformed payload, got %d", len(archive.saved))
	}
}

// ---------------------------------------------------------------------------
// Empty intervals list
// ---------------------------------------------------------------------------

func TestHandleWithEmptyIntervals(t *testing.T) {
	archive := &fakeArchive{}
	candles := &fakeCandles{}
	proc := newProcessorIntervals(archive, candles, &fakePublisher{}, []string{})

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, Volume: 1, TsMillis: 0})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 200, Volume: 1, TsMillis: 65_000})); err != nil {
		t.Fatalf("handle: %v", err)
	}

	// No candles should be closed or saved.
	if len(candles.saved) != 0 {
		t.Fatalf("expected 0 saved candles with empty intervals, got %d", len(candles.saved))
	}
}
