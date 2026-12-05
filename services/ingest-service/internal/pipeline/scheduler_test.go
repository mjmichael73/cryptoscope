package pipeline

import (
	"bytes"
	"context"
	"errors"
	"log/slog"
	"strings"
	"testing"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/coverage"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
)

type fakeSource struct {
	name    string
	fetchFn func(ctx context.Context, symbols []string) (source.FetchResult, error)
}

func (f *fakeSource) Name() string { return f.name }

func (f *fakeSource) Fetch(ctx context.Context, symbols []string) (source.FetchResult, error) {
	if f.fetchFn != nil {
		return f.fetchFn(ctx, symbols)
	}
	return source.FetchResult{}, nil
}

type fetchRecord struct {
	source    string
	requested int
	fetched   []string
	missing   []string
	err       error
}

type fakeMetrics struct {
	records []fetchRecord
}

func (f *fakeMetrics) RecordFetch(sourceName string, requested int, fetched, missing []string, err error) {
	f.records = append(f.records, fetchRecord{
		source:    sourceName,
		requested: requested,
		fetched:   fetched,
		missing:   missing,
		err:       err,
	})
}

func TestSchedulerLogsCursorWarnings(t *testing.T) {
	var buf bytes.Buffer
	logger := slog.New(slog.NewTextHandler(&buf, nil))
	src := &fakeSource{
		name: "test-source",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{
				Ticks:    []domain.Tick{{Symbol: "BTCUSDT", Price: 50000, Source: "test-source", TsMillis: 1000}},
				Warnings: []string{"save binance cursor for BTCUSDT: redis down"},
			}, nil
		},
	}
	p := New(&fakeDeduper{seen: map[string]bool{}}, &fakePublisher{}, logger)
	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT"}, time.Second, p, nil, logger)

	s.pollOnce(context.Background())
	if !strings.Contains(buf.String(), "redis down") {
		t.Fatalf("expected the cursor warning to be logged, got %q", buf.String())
	}
}

func TestSchedulerPollOnceFetchesAndProcesses(t *testing.T) {
	src := &fakeSource{
		name: "test-source",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{Ticks: []domain.Tick{
				{Symbol: "BTCUSDT", Price: 50000, Source: "test-source", TsMillis: 1000},
			}}, nil
		},
	}
	pub := &fakePublisher{}
	deduper := &fakeDeduper{seen: map[string]bool{}}
	p := New(deduper, pub, testLogger())

	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT"}, 10*time.Millisecond, p, nil, testLogger())

	s.pollOnce(context.Background())
	if len(pub.published) != 1 {
		t.Fatalf("expected 1 published, got %d", len(pub.published))
	}
}

func TestSchedulerPollOnceMultipleSources(t *testing.T) {
	src1 := &fakeSource{
		name: "src1",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{Ticks: []domain.Tick{{Symbol: "BTCUSDT", Price: 50000, Source: "src1", TsMillis: 1000}}}, nil
		},
	}
	src2 := &fakeSource{
		name: "src2",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{Ticks: []domain.Tick{{Symbol: "ETHUSDT", Price: 3000, Source: "src2", TsMillis: 1000}}}, nil
		},
	}
	pub := &fakePublisher{}
	deduper := &fakeDeduper{seen: map[string]bool{}}
	p := New(deduper, pub, testLogger())

	s := NewScheduler([]source.Source{src1, src2}, []string{"BTCUSDT", "ETHUSDT"}, 10*time.Millisecond, p, nil, testLogger())

	s.pollOnce(context.Background())
	if len(pub.published) != 2 {
		t.Fatalf("expected 2 published, got %d", len(pub.published))
	}
}

func TestSchedulerPollOnceEmptyFetch(t *testing.T) {
	src := &fakeSource{
		name: "empty-source",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{}, nil
		},
	}
	pub := &fakePublisher{}
	deduper := &fakeDeduper{seen: map[string]bool{}}
	p := New(deduper, pub, testLogger())

	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT"}, 10*time.Millisecond, p, nil, testLogger())

	s.pollOnce(context.Background())
	if len(pub.published) != 0 {
		t.Fatalf("expected 0 published, got %d", len(pub.published))
	}
}

func TestSchedulerRunRespectsContextCancel(t *testing.T) {
	src := &fakeSource{
		name: "test-source",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{Ticks: []domain.Tick{{Symbol: "BTCUSDT", Price: 50000, Source: "test-source", TsMillis: 1000}}}, nil
		},
	}
	pub := &fakePublisher{}
	deduper := &fakeDeduper{seen: map[string]bool{}}
	p := New(deduper, pub, testLogger())

	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT"}, time.Hour, p, nil, testLogger())

	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	err := s.Run(ctx)
	if err == nil {
		t.Fatal("expected error after context cancel")
	}
}

func TestSchedulerRecordsFetchCoverage(t *testing.T) {
	src := &fakeSource{
		name: "binance",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{
				Ticks: []domain.Tick{{Symbol: "BTCUSDT", Price: 50000, Source: "binance", TsMillis: 1000}},
				Misses: []source.SymbolMiss{
					{Symbol: "ETHUSDT", Reason: source.ReasonNotListed},
				},
			}, nil
		},
	}
	metrics := &fakeMetrics{}
	p := New(&fakeDeduper{seen: map[string]bool{}}, &fakePublisher{}, testLogger())

	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT", "ETHUSDT"}, time.Second, p, metrics, testLogger())
	s.pollOnce(context.Background())

	if len(metrics.records) != 1 {
		t.Fatalf("expected one fetch record, got %+v", metrics.records)
	}
	got := metrics.records[0]
	if got.source != "binance" || got.requested != 2 || len(got.fetched) != 1 || got.fetched[0] != "BTCUSDT" {
		t.Fatalf("unexpected fetch record: %+v", got)
	}
	if len(got.missing) != 1 || got.missing[0] != "ETHUSDT" {
		t.Fatalf("expected ETHUSDT to be recorded as missing, got %+v", got.missing)
	}
	if got.err != nil {
		t.Fatalf("expected a nil error for a partial poll, got %v", got.err)
	}
}

func TestSchedulerRecordsFetchError(t *testing.T) {
	fetchErr := errors.New("provider unavailable")
	src := &fakeSource{
		name: "coinbase",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{}, fetchErr
		},
	}
	metrics := &fakeMetrics{}
	p := New(&fakeDeduper{seen: map[string]bool{}}, &fakePublisher{}, testLogger())

	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT"}, time.Second, p, metrics, testLogger())
	s.pollOnce(context.Background())

	if len(metrics.records) != 1 {
		t.Fatalf("expected one fetch record, got %+v", metrics.records)
	}
	got := metrics.records[0]
	if got.err == nil {
		t.Fatal("expected the fetch error to be recorded")
	}
	if len(got.fetched) != 0 || got.requested != 1 {
		t.Fatalf("unexpected counts: %+v", got)
	}
	if len(got.missing) != 1 || got.missing[0] != "BTCUSDT" {
		t.Fatalf("expected every requested symbol recorded as missing on error, got %+v", got.missing)
	}
}

func TestSchedulerPersistsCoverageSnapshots(t *testing.T) {
	store := coverage.NewMemoryStore()
	src := &fakeSource{
		name: "binance",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{
				Ticks: []domain.Tick{{Symbol: "BTCUSDT", Price: 50000, Source: "binance", TsMillis: 1000}},
				Misses: []source.SymbolMiss{
					{Symbol: "ETHUSDT", Reason: source.ReasonNotListed},
				},
			}, nil
		},
	}
	p := New(&fakeDeduper{seen: map[string]bool{}}, &fakePublisher{}, testLogger())
	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT", "ETHUSDT"}, time.Second, p, nil, testLogger())
	s.now = func() time.Time { return time.Unix(1_700_000_000, 0) }
	s.SetCoverageStore(store)

	s.pollOnce(context.Background())

	covered, ok, err := store.Load(context.Background(), "binance", "BTCUSDT")
	if err != nil || !ok || covered.Status != coverage.StatusOK {
		t.Fatalf("expected BTCUSDT covered snapshot, got %+v ok=%v err=%v", covered, ok, err)
	}
	missing, ok, err := store.Load(context.Background(), "binance", "ETHUSDT")
	if err != nil || !ok || missing.Status != coverage.StatusMissing || missing.Reason != source.ReasonNotListed {
		t.Fatalf("expected ETHUSDT missing snapshot with reason, got %+v ok=%v err=%v", missing, ok, err)
	}
	if missing.UpdatedAt.Unix() != 1_700_000_000 {
		t.Fatalf("expected snapshot time 1700000000, got %v", missing.UpdatedAt)
	}
}

func TestSchedulerPersistsCoverageOnSourceError(t *testing.T) {
	store := coverage.NewMemoryStore()
	src := &fakeSource{
		name: "coinbase",
		fetchFn: func(ctx context.Context, symbols []string) (source.FetchResult, error) {
			return source.FetchResult{}, errors.New("provider unavailable")
		},
	}
	p := New(&fakeDeduper{seen: map[string]bool{}}, &fakePublisher{}, testLogger())
	s := NewScheduler([]source.Source{src}, []string{"BTCUSDT", "ETHUSDT"}, time.Second, p, nil, testLogger())
	s.SetCoverageStore(store)

	s.pollOnce(context.Background())

	for _, symbol := range []string{"BTCUSDT", "ETHUSDT"} {
		snapshot, ok, err := store.Load(context.Background(), "coinbase", symbol)
		if err != nil || !ok || snapshot.Status != coverage.StatusMissing || snapshot.Reason != source.ReasonRequestFailed {
			t.Fatalf("expected %s missing/request_failed snapshot, got %+v ok=%v err=%v", symbol, snapshot, ok, err)
		}
	}
}
