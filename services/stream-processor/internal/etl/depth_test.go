package etl

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"math"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

type fakeDepthStore struct {
	saved []domain.DepthSnapshot
	err   error
}

func (f *fakeDepthStore) SaveDepthSnapshot(_ context.Context, _ string, snapshot domain.DepthSnapshot) error {
	if f.err != nil {
		return f.err
	}
	f.saved = append(f.saved, snapshot)
	return nil
}

type fakeDepthPublisher struct {
	published []domain.DepthUpdatedEvent
	keys      []string
	err       error
}

func (f *fakeDepthPublisher) Publish(_ context.Context, key string, value any) error {
	if f.err != nil {
		return f.err
	}
	event, ok := value.(domain.DepthUpdatedEvent)
	if !ok {
		return errors.New("unexpected event type")
	}
	f.published = append(f.published, event)
	f.keys = append(f.keys, key)
	return nil
}

func depthLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func depthMessage(t *testing.T, snapshot domain.DepthSnapshot) domain.Message {
	t.Helper()
	payload, err := json.Marshal(snapshot)
	if err != nil {
		t.Fatalf("marshal snapshot: %v", err)
	}
	return domain.Message{Value: payload}
}

func validDepthSnapshot() domain.DepthSnapshot {
	return domain.DepthSnapshot{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		TsMillis: 1_700_000_000_000,
		Bids:     []domain.DepthLevel{{Price: 100, Size: 2}},
		Asks:     []domain.DepthLevel{{Price: 101, Size: 1}},
	}
}

func TestDepthHandleSavesSnapshot(t *testing.T) {
	store := &fakeDepthStore{}
	publisher := &fakeDepthPublisher{}
	handler := NewDepth(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), depthMessage(t, validDepthSnapshot())); err != nil {
		t.Fatalf("expected the snapshot to be saved, got %v", err)
	}
	if len(store.saved) != 1 || store.saved[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected one saved snapshot, got %+v", store.saved)
	}
}

func TestDepthHandlePublishesImbalance(t *testing.T) {
	store := &fakeDepthStore{}
	publisher := &fakeDepthPublisher{}
	handler := NewDepth(store, publisher, "domain.events", "tenant-1", depthLogger())
	snapshot := validDepthSnapshot()
	snapshot.Bids = []domain.DepthLevel{{Price: 100, Size: 2}, {Price: 99, Size: 1}}
	snapshot.Asks = []domain.DepthLevel{{Price: 101, Size: 1}}

	if err := handler.Handle(context.Background(), depthMessage(t, snapshot)); err != nil {
		t.Fatalf("expected the snapshot to be saved, got %v", err)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected one published event, got %+v", publisher.published)
	}
	event := publisher.published[0]
	if event.EventType != "depth_updated" {
		t.Fatalf("event type: want depth_updated, got %s", event.EventType)
	}
	if event.TenantID != "tenant-1" {
		t.Fatalf("tenant: want tenant-1, got %s", event.TenantID)
	}
	if event.Data.Symbol != "BTCUSDT" || event.Data.TsMillis != 1_700_000_000_000 {
		t.Fatalf("event data does not carry the snapshot identity: %+v", event.Data)
	}
	if event.Data.BidSize != 3 || event.Data.AskSize != 1 {
		t.Fatalf("sizes: want bid 3 ask 1, got %+v", event.Data)
	}
	if math.Abs(event.Data.Imbalance-0.5) > 1e-9 {
		t.Fatalf("imbalance: want 0.5, got %v", event.Data.Imbalance)
	}
	if len(publisher.keys) != 1 || publisher.keys[0] != "BTCUSDT" {
		t.Fatalf("expected the event keyed by symbol, got %v", publisher.keys)
	}
}

func TestDepthHandleDropsUnusableRecords(t *testing.T) {
	cases := map[string]domain.Message{
		"malformed json":    {Value: []byte("not json")},
		"missing symbol":    depthMessage(t, domain.DepthSnapshot{TsMillis: 1, Bids: []domain.DepthLevel{{Price: 1, Size: 1}}, Asks: []domain.DepthLevel{{Price: 2, Size: 1}}}),
		"missing timestamp": depthMessage(t, domain.DepthSnapshot{Symbol: "BTCUSDT", Bids: []domain.DepthLevel{{Price: 1, Size: 1}}, Asks: []domain.DepthLevel{{Price: 2, Size: 1}}}),
		"one-sided book":    depthMessage(t, domain.DepthSnapshot{Symbol: "BTCUSDT", TsMillis: 1, Bids: []domain.DepthLevel{{Price: 1, Size: 1}}}),
	}
	for name, msg := range cases {
		t.Run(name, func(t *testing.T) {
			store := &fakeDepthStore{}
			publisher := &fakeDepthPublisher{}
			handler := NewDepth(store, publisher, "domain.events", "tenant-1", depthLogger())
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

func TestDepthHandleReturnsStoreErrors(t *testing.T) {
	store := &fakeDepthStore{err: errors.New("clickhouse down")}
	publisher := &fakeDepthPublisher{}
	handler := NewDepth(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), depthMessage(t, validDepthSnapshot())); err == nil {
		t.Fatal("expected the store error to be returned so the offset is not committed")
	}
	if len(publisher.published) != 0 {
		t.Fatalf("expected no event when the save failed, got %+v", publisher.published)
	}
}

func TestDepthHandleReturnsPublishErrors(t *testing.T) {
	store := &fakeDepthStore{}
	publisher := &fakeDepthPublisher{err: errors.New("kafka down")}
	handler := NewDepth(store, publisher, "domain.events", "tenant-1", depthLogger())

	if err := handler.Handle(context.Background(), depthMessage(t, validDepthSnapshot())); err == nil {
		t.Fatal("expected the publish error so the offset is not committed")
	}
}
