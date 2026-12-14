package etl

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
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

func TestDepthHandleSavesSnapshot(t *testing.T) {
	store := &fakeDepthStore{}
	handler := NewDepth(store, "tenant-1", depthLogger())
	snapshot := domain.DepthSnapshot{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		TsMillis: 1_700_000_000_000,
		Bids:     []domain.DepthLevel{{Price: 100, Size: 2}},
		Asks:     []domain.DepthLevel{{Price: 101, Size: 1}},
	}

	if err := handler.Handle(context.Background(), depthMessage(t, snapshot)); err != nil {
		t.Fatalf("expected the snapshot to be saved, got %v", err)
	}
	if len(store.saved) != 1 || store.saved[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected one saved snapshot, got %+v", store.saved)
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
			handler := NewDepth(store, "tenant-1", depthLogger())
			if err := handler.Handle(context.Background(), msg); err != nil {
				t.Fatalf("expected the record to be dropped without an error, got %v", err)
			}
			if len(store.saved) != 0 {
				t.Fatalf("expected nothing saved, got %+v", store.saved)
			}
		})
	}
}

func TestDepthHandleReturnsStoreErrors(t *testing.T) {
	store := &fakeDepthStore{err: errors.New("clickhouse down")}
	handler := NewDepth(store, "tenant-1", depthLogger())
	snapshot := domain.DepthSnapshot{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		TsMillis: 1,
		Bids:     []domain.DepthLevel{{Price: 100, Size: 1}},
		Asks:     []domain.DepthLevel{{Price: 101, Size: 1}},
	}
	if err := handler.Handle(context.Background(), depthMessage(t, snapshot)); err == nil {
		t.Fatal("expected the store error to be returned so the offset is not committed")
	}
}
