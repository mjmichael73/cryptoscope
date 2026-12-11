package source

import (
	"context"
	"errors"
	"testing"
)

type savedCursor struct {
	source string
	symbol string
	value  int64
}

// fakeStore is an in-memory cursor.Store whose failures can be forced.
type fakeStore struct {
	values  map[string]int64
	loadErr error
	saveErr error
	saved   []savedCursor
}

func (f *fakeStore) Load(_ context.Context, source, symbol string) (int64, bool, error) {
	if f.loadErr != nil {
		return 0, false, f.loadErr
	}
	value, ok := f.values[source+":"+symbol]
	return value, ok, nil
}

func (f *fakeStore) Save(_ context.Context, source, symbol string, value int64) error {
	if f.saveErr != nil {
		return f.saveErr
	}
	f.saved = append(f.saved, savedCursor{source: source, symbol: symbol, value: value})
	return nil
}

func TestCursorTrackerResume(t *testing.T) {
	tracker := newCursorTracker("binance", &fakeStore{values: map[string]int64{"binance:BTCUSDT": 42}})
	var result FetchResult

	value, found := tracker.resume(context.Background(), "BTCUSDT", &result)

	if !found || value != 42 {
		t.Fatalf("expected the persisted cursor, got value=%d found=%v", value, found)
	}
	if !tracker.isSeeded("BTCUSDT") {
		t.Fatal("a resumed series is seeded")
	}
	if len(result.Warnings) != 0 {
		t.Fatalf("unexpected warnings: %v", result.Warnings)
	}
}

func TestCursorTrackerResumeWithoutStore(t *testing.T) {
	tracker := newCursorTracker("binance", nil)
	var result FetchResult

	if value, found := tracker.resume(context.Background(), "BTCUSDT", &result); found || value != 0 {
		t.Fatalf("no store means no cursor, got value=%d found=%v", value, found)
	}
}

func TestCursorTrackerResumeStoreErrorIsWarning(t *testing.T) {
	tracker := newCursorTracker("binance", &fakeStore{loadErr: errors.New("redis down")})
	var result FetchResult

	if _, found := tracker.resume(context.Background(), "BTCUSDT", &result); found {
		t.Fatal("a failed load must be treated as absent")
	}
	if len(result.Warnings) != 1 {
		t.Fatalf("expected one warning, got %v", result.Warnings)
	}
}

func TestCursorTrackerMarkSeeded(t *testing.T) {
	tracker := newCursorTracker("binance", nil)

	tracker.markSeeded("BTCUSDT", 10)

	if !tracker.isSeeded("BTCUSDT") || tracker.current("BTCUSDT") != 10 {
		t.Fatalf("expected a seeded cursor at 10, got seeded=%v value=%d",
			tracker.isSeeded("BTCUSDT"), tracker.current("BTCUSDT"))
	}
}

func TestCursorTrackerAdvancePersists(t *testing.T) {
	store := &fakeStore{}
	tracker := newCursorTracker("binance", store)
	var result FetchResult

	tracker.advance(context.Background(), "BTCUSDT", 7, &result)

	if tracker.current("BTCUSDT") != 7 {
		t.Fatalf("expected the in-memory cursor to move, got %d", tracker.current("BTCUSDT"))
	}
	want := []savedCursor{{source: "binance", symbol: "BTCUSDT", value: 7}}
	if len(store.saved) != 1 || store.saved[0] != want[0] {
		t.Fatalf("expected %v, got %v", want, store.saved)
	}
}

func TestCursorTrackerAdvanceStoreErrorIsWarning(t *testing.T) {
	tracker := newCursorTracker("binance", &fakeStore{saveErr: errors.New("redis down")})
	var result FetchResult

	tracker.advance(context.Background(), "BTCUSDT", 7, &result)

	if tracker.current("BTCUSDT") != 7 {
		t.Fatal("the in-memory cursor still moves when persistence fails")
	}
	if len(result.Warnings) != 1 {
		t.Fatalf("expected one warning, got %v", result.Warnings)
	}
}

func TestCursorTrackerAdvanceSkipsNonPositive(t *testing.T) {
	store := &fakeStore{}
	tracker := newCursorTracker("binance", store)

	tracker.advance(context.Background(), "BTCUSDT", 0, &FetchResult{})

	if len(store.saved) != 0 {
		t.Fatalf("a zero cursor must not be persisted, got %v", store.saved)
	}
}

func TestCursorTrackerAdvanceIfNewer(t *testing.T) {
	store := &fakeStore{}
	tracker := newCursorTracker("coinbase", store)
	ctx := context.Background()

	if !tracker.advanceIfNewer(ctx, "BTC-USD", 5, &FetchResult{}) {
		t.Fatal("the first value should move the cursor")
	}
	if tracker.advanceIfNewer(ctx, "BTC-USD", 3, &FetchResult{}) {
		t.Fatal("an older value must not move the cursor")
	}
	if tracker.current("BTC-USD") != 5 {
		t.Fatalf("expected 5, got %d", tracker.current("BTC-USD"))
	}
	if len(store.saved) != 1 {
		t.Fatalf("only the moving value is persisted, got %v", store.saved)
	}
	if !tracker.advanceIfNewer(ctx, "BTC-USD", 9, &FetchResult{}) {
		t.Fatal("a newer value should move the cursor")
	}
}
