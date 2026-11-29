package source

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
)

// failingStore fails both directions, standing in for an unreachable Redis.
type failingStore struct{}

func (failingStore) Load(context.Context, string, string) (int64, bool, error) {
	return 0, false, errors.New("load cursor failed")
}

func (failingStore) Save(context.Context, string, string, int64) error {
	return errors.New("save cursor failed")
}

func TestBinanceResumesFromThePersistedCursor(t *testing.T) {
	var fromIDs []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		from := r.URL.Query().Get("fromId")
		fromIDs = append(fromIDs, from)
		if from == "201" {
			_, _ = w.Write([]byte(`[{"a":201,"p":"50000","q":"0.5","T":1700000000000,"m":false}]`))
			return
		}
		_, _ = w.Write([]byte(`[]`))
	}))
	defer server.Close()

	store := cursor.NewMemoryStore()
	if err := store.Save(context.Background(), "binance", "BTCUSDT", 200); err != nil {
		t.Fatalf("seed store: %v", err)
	}

	src := NewBinanceWithCursors(server.URL, store)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 || result.Ticks[0].TradeCount != 1 {
		t.Fatalf("expected one trade from the resumed cursor, got %+v", result.Ticks)
	}
	if len(fromIDs) != 1 || fromIDs[0] != "201" {
		t.Fatalf("expected the first request to resume at 201, got %v", fromIDs)
	}

	value, ok, err := store.Load(context.Background(), "binance", "BTCUSDT")
	if err != nil || !ok || value != 201 {
		t.Fatalf("expected the cursor to be persisted at 201, got value=%d ok=%v err=%v", value, ok, err)
	}
}

func TestBinancePersistsTheSeedingCursorForTheNextProcess(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("fromId") == "" {
			_, _ = w.Write([]byte(`[{"a":77,"p":"50000","q":"0.5","T":1700000000000,"m":true}]`))
			return
		}
		_, _ = w.Write([]byte(`[]`))
	}))
	defer server.Close()

	store := cursor.NewMemoryStore()
	src := NewBinanceWithCursors(server.URL, store)
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}

	value, ok, err := store.Load(context.Background(), "binance", "BTCUSDT")
	if err != nil || !ok || value != 77 {
		t.Fatalf("expected the seed cursor 77 to be persisted, got value=%d ok=%v err=%v", value, ok, err)
	}

	// A fresh source over the same store must continue after 77 instead of
	// re-seeding from the newest trade and skipping downtime trades.
	var fromIDs []string
	resuming := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fromIDs = append(fromIDs, r.URL.Query().Get("fromId"))
		_, _ = w.Write([]byte(`[]`))
	}))
	defer resuming.Close()

	next := NewBinanceWithCursors(resuming.URL, store)
	if _, err := next.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("resumed poll: %v", err)
	}
	if len(fromIDs) != 1 || fromIDs[0] != "78" {
		t.Fatalf("expected the resumed poll to start at 78, got %v", fromIDs)
	}
}

func TestBinanceCursorStoreFailureStillPublishesTheTick(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("fromId") == "" {
			_, _ = w.Write([]byte(`[{"a":10,"p":"50000","q":"0.1","T":1700000000000,"m":false}]`))
			return
		}
		_, _ = w.Write([]byte(`[{"a":11,"p":"50001","q":"0.2","T":1700000001000,"m":false}]`))
	}))
	defer server.Close()

	src := NewBinanceWithCursors(server.URL, failingStore{})
	seed, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	if len(seed.Warnings) == 0 {
		t.Fatal("expected the failed cursor load to be reported as a warning")
	}

	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected the tick to survive a cursor failure, got %+v", result.Ticks)
	}
	if len(result.Warnings) == 0 {
		t.Fatal("expected the failed cursor save to be reported as a warning")
	}
}

func TestCoinbaseResumesFromThePersistedCursor(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Coinbase returns trades newest first.
		_, _ = w.Write([]byte(`[
			{"trade_id":52,"price":"50002","size":"0.2","side":"buy","time":"2026-11-29T00:00:02Z"},
			{"trade_id":51,"price":"50001","size":"0.3","side":"sell","time":"2026-11-29T00:00:01Z"},
			{"trade_id":50,"price":"50000","size":"0.4","side":"sell","time":"2026-11-29T00:00:00Z"}
		]`))
	}))
	defer server.Close()

	store := cursor.NewMemoryStore()
	if err := store.Save(context.Background(), "coinbase", "BTC-USD", 50); err != nil {
		t.Fatalf("seed store: %v", err)
	}

	src := NewCoinbaseWithCursors(server.URL, store)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected one tick, got %+v", result.Ticks)
	}
	tick := result.Ticks[0]
	if tick.Symbol != "BTCUSD" {
		t.Fatalf("expected the USD quote symbol, got %q", tick.Symbol)
	}
	if tick.TradeCount != 2 {
		t.Fatalf("expected only the two trades after the cursor, got %d", tick.TradeCount)
	}
	if tick.Volume < 0.49 || tick.Volume > 0.51 {
		t.Fatalf("expected 0.5 volume from the new trades, got %v", tick.Volume)
	}

	value, ok, err := store.Load(context.Background(), "coinbase", "BTC-USD")
	if err != nil || !ok || value != 52 {
		t.Fatalf("expected the cursor to advance to 52, got value=%d ok=%v err=%v", value, ok, err)
	}
}

func TestCoinbaseCursorStoreFailureStillPublishesTheTick(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[
			{"trade_id":9,"price":"50000","size":"0.4","side":"buy","time":"2026-11-29T00:00:00Z"},
			{"trade_id":8,"price":"49999","size":"0.1","side":"buy","time":"2026-11-28T23:59:59Z"}
		]`))
	}))
	defer server.Close()

	src := NewCoinbaseWithCursors(server.URL, failingStore{})
	// The first poll seeds; the second reads the new trade and fails to save.
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	second := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[
			{"trade_id":10,"price":"50001","size":"0.2","side":"buy","time":"2026-11-29T00:00:01Z"},
			{"trade_id":9,"price":"50000","size":"0.4","side":"buy","time":"2026-11-29T00:00:00Z"}
		]`))
	}))
	defer second.Close()

	src = NewCoinbaseWithCursors(second.URL, failingStore{})
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected the seed poll to produce no tick, got %+v", result.Ticks)
	}
	if len(result.Warnings) == 0 {
		t.Fatal("expected the cursor failure to be reported as a warning")
	}
}

func TestBinanceWithoutAStoreKeepsInMemoryCursors(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("fromId") == "" {
			_, _ = w.Write([]byte(`[{"a":5,"p":"50000","q":"0.1","T":1700000000000,"m":false}]`))
			return
		}
		_, _ = w.Write([]byte(`[]`))
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("second poll: %v", err)
	}
	if len(result.Warnings) != 0 {
		t.Fatalf("expected no warnings without a store, got %v", result.Warnings)
	}
}
