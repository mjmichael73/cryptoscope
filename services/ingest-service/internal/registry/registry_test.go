package registry

import (
	"context"
	"errors"
	"log/slog"
	"testing"
	"time"
)

// fakeSet is an in-memory SetStore whose reads can change between calls and
// whose failures can be forced.
type fakeSet struct {
	members []string
	reads   int
	onRead  func(call int)
	addErr  error
	readErr error
	adds    []string
}

func (f *fakeSet) Add(_ context.Context, _ string, members ...string) error {
	if f.addErr != nil {
		return f.addErr
	}
	f.adds = append(f.adds, members...)
	return nil
}

func (f *fakeSet) Members(_ context.Context, _ string) ([]string, error) {
	f.reads++
	if f.onRead != nil {
		f.onRead(f.reads)
	}
	if f.readErr != nil {
		return nil, f.readErr
	}
	return append([]string(nil), f.members...), nil
}

func TestNormalize(t *testing.T) {
	got := Normalize([]string{" ethusdt ", "BTCUSDT", "", "btcusdt", "ETHUSDT"})
	want := []string{"BTCUSDT", "ETHUSDT"}
	if !Same(got, want) || len(got) != len(want) {
		t.Fatalf("Normalize() = %v, want %v", got, want)
	}
}

func TestSame(t *testing.T) {
	if !Same([]string{"A", "B"}, []string{"A", "B"}) {
		t.Fatal("equal lists must match")
	}
	if Same([]string{"A"}, []string{"A", "B"}) {
		t.Fatal("different lengths must not match")
	}
	if Same([]string{"A", "B"}, []string{"A", "C"}) {
		t.Fatal("different elements must not match")
	}
}

func TestRegistryReadMergesDefaults(t *testing.T) {
	reg := New(&fakeSet{members: []string{"ETHUSDT", "btcusdt"}}, []string{"BTCUSDT"})

	got, err := reg.Read(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !Same(got, []string{"BTCUSDT", "ETHUSDT"}) || len(got) != 2 {
		t.Fatalf("expected the merged, normalized set, got %v", got)
	}
}

func TestRegistryLoadFallsBackOnError(t *testing.T) {
	reg := New(&fakeSet{readErr: errors.New("redis down")}, []string{" btcusdt "})

	if got := reg.Load(context.Background()); !Same(got, []string{"BTCUSDT"}) {
		t.Fatalf("expected normalized defaults, got %v", got)
	}
}

func TestRegistrySeedAddsSymbols(t *testing.T) {
	store := &fakeSet{}
	reg := New(store, nil)

	if err := reg.Seed(context.Background(), []string{"BTCUSDT", "ETHUSDT"}); err != nil {
		t.Fatal(err)
	}
	if len(store.adds) != 2 || store.adds[0] != "BTCUSDT" || store.adds[1] != "ETHUSDT" {
		t.Fatalf("expected both symbols registered, got %v", store.adds)
	}
}

func TestRegistrySeedAttemptsEverySymbol(t *testing.T) {
	reg := New(&fakeSet{addErr: errors.New("redis down")}, nil)

	if err := reg.Seed(context.Background(), []string{"BTCUSDT", "ETHUSDT"}); err == nil {
		t.Fatal("expected the store error to surface")
	}
}

func TestRegistryRunRestartsOnSymbolChange(t *testing.T) {
	store := &fakeSet{members: []string{"BTCUSDT"}}
	store.onRead = func(call int) {
		if call >= 2 {
			store.members = []string{"BTCUSDT", "SOLUSDT"}
		}
	}
	reg := New(store, nil)

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	calls := make(chan []string, 4)
	errCh := make(chan error, 1)
	go func() {
		errCh <- reg.Run(ctx, slog.Default(), 5*time.Millisecond,
			func(runCtx context.Context, symbols []string) error {
				calls <- symbols
				<-runCtx.Done()
				return runCtx.Err()
			})
	}()

	first := <-calls
	if !Same(first, []string{"BTCUSDT"}) {
		t.Fatalf("expected the initial set, got %v", first)
	}
	second := <-calls
	if !Same(second, []string{"BTCUSDT", "SOLUSDT"}) {
		t.Fatalf("expected the refreshed set, got %v", second)
	}

	cancel()
	select {
	case err := <-errCh:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("expected context.Canceled, got %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("Run did not stop after the context was cancelled")
	}
}
