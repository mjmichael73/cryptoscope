package etl

import (
	"context"
	"encoding/json"
	"errors"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

type fakeLiquidationStore struct {
	saved []domain.Liquidation
	err   error
}

func (f *fakeLiquidationStore) SaveLiquidation(_ context.Context, _ string, liquidation domain.Liquidation) error {
	if f.err != nil {
		return f.err
	}
	f.saved = append(f.saved, liquidation)
	return nil
}

type fakeLiquidationPublisher struct {
	published []domain.LiquidationUpdatedEvent
	keys      []string
	err       error
}

func (f *fakeLiquidationPublisher) Publish(_ context.Context, key string, value any) error {
	if f.err != nil {
		return f.err
	}
	event, ok := value.(domain.LiquidationUpdatedEvent)
	if !ok {
		return errors.New("unexpected event type")
	}
	f.published = append(f.published, event)
	f.keys = append(f.keys, key)
	return nil
}

func liquidationMessage(t *testing.T, liquidation domain.Liquidation) domain.Message {
	t.Helper()
	payload, err := json.Marshal(liquidation)
	if err != nil {
		t.Fatalf("marshal liquidation: %v", err)
	}
	return domain.Message{Value: payload}
}

func validLiquidation() domain.Liquidation {
	return domain.Liquidation{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		Side:     "long",
		Price:    100,
		Size:     2,
		TsMillis: 1_700_000_000_000,
	}
}

func TestLiquidationsHandleSavesRecord(t *testing.T) {
	store := &fakeLiquidationStore{}
	publisher := &fakeLiquidationPublisher{}
	handler := NewLiquidations(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), liquidationMessage(t, validLiquidation())); err != nil {
		t.Fatalf("expected the liquidation to be saved, got %v", err)
	}
	if len(store.saved) != 1 || store.saved[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected one saved liquidation, got %+v", store.saved)
	}
}

func TestLiquidationsHandlePublishesDomainEvent(t *testing.T) {
	store := &fakeLiquidationStore{}
	publisher := &fakeLiquidationPublisher{}
	handler := NewLiquidations(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), liquidationMessage(t, validLiquidation())); err != nil {
		t.Fatalf("expected the liquidation to be saved, got %v", err)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected one published event, got %+v", publisher.published)
	}
	event := publisher.published[0]
	if event.EventType != "liquidation_updated" {
		t.Fatalf("event type: want liquidation_updated, got %s", event.EventType)
	}
	if event.TenantID != "tenant-1" {
		t.Fatalf("tenant: want tenant-1, got %s", event.TenantID)
	}
	if event.Data.Symbol != "BTCUSDT" || event.Data.Side != "long" || event.Data.TsMillis != 1_700_000_000_000 {
		t.Fatalf("event data does not carry the liquidation: %+v", event.Data)
	}
	if event.AggregateID != "BTCUSDT:1700000000000" {
		t.Fatalf("aggregate id: want BTCUSDT:1700000000000, got %s", event.AggregateID)
	}
	if len(publisher.keys) != 1 || publisher.keys[0] != "BTCUSDT" {
		t.Fatalf("expected the event keyed by symbol, got %v", publisher.keys)
	}
}

func TestLiquidationsHandleDropsUnusableRecords(t *testing.T) {
	badSide := validLiquidation()
	badSide.Side = "sideways"
	badPrice := validLiquidation()
	badPrice.Price = 0
	cases := map[string]domain.Message{
		"malformed json": {Value: []byte("not json")},
		"missing symbol": liquidationMessage(t, domain.Liquidation{Side: "long", Price: 1, Size: 1, TsMillis: 1}),
		"missing time":   liquidationMessage(t, domain.Liquidation{Symbol: "BTCUSDT", Side: "long", Price: 1, Size: 1}),
		"unknown side":   liquidationMessage(t, badSide),
		"zero price":     liquidationMessage(t, badPrice),
	}
	for name, msg := range cases {
		t.Run(name, func(t *testing.T) {
			store := &fakeLiquidationStore{}
			publisher := &fakeLiquidationPublisher{}
			handler := NewLiquidations(store, publisher, "domain.events", "tenant-1", depthLogger())
			if err := handler.Handle(context.Background(), msg); err != nil {
				t.Fatalf("expected the record to be dropped without an error, got %v", err)
			}
			if len(store.saved) != 0 {
				t.Fatalf("expected nothing saved, got %+v", store.saved)
			}
			if len(publisher.published) != 0 {
				t.Fatalf("expected nothing published, got %+v", publisher.published)
			}
		})
	}
}

func TestLiquidationsHandleReturnsStoreErrors(t *testing.T) {
	store := &fakeLiquidationStore{err: errors.New("clickhouse down")}
	publisher := &fakeLiquidationPublisher{}
	handler := NewLiquidations(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), liquidationMessage(t, validLiquidation())); err == nil {
		t.Fatal("expected the store error to be returned so the offset is not committed")
	}
	if len(publisher.published) != 0 {
		t.Fatalf("expected no event when the save failed, got %+v", publisher.published)
	}
}

func TestLiquidationsHandleReturnsPublishErrors(t *testing.T) {
	store := &fakeLiquidationStore{}
	publisher := &fakeLiquidationPublisher{err: errors.New("kafka down")}
	handler := NewLiquidations(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), liquidationMessage(t, validLiquidation())); err == nil {
		t.Fatal("expected the publish error so the offset is not committed")
	}
}
