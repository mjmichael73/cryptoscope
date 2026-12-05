package telemetry

import (
	"errors"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/testutil"
)

func TestClassify(t *testing.T) {
	cases := []struct {
		name      string
		requested int
		fetched   int
		missing   []string
		err       error
		expected  string
	}{
		{"all symbols priced", 2, 2, nil, nil, OutcomeSuccess},
		{"fewer ticks than requested", 2, 1, []string{"ETHUSDT"}, nil, OutcomePartial},
		{"missing reported without short count", 2, 2, []string{"BTCUSDT"}, nil, OutcomePartial},
		{"nothing priced", 2, 0, []string{"BTCUSDT", "ETHUSDT"}, nil, OutcomeEmpty},
		{"provider error", 2, 0, nil, errors.New("down"), OutcomeError},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := classify(tc.requested, tc.fetched, tc.missing, tc.err); got != tc.expected {
				t.Fatalf("expected %q, got %q", tc.expected, got)
			}
		})
	}
}

func TestRecordFetchCountsOutcomeAndCoverage(t *testing.T) {
	rec := New(prometheus.NewRegistry())

	rec.RecordFetch("binance", 2, []string{"BTCUSDT", "ETHUSDT"}, nil, nil)
	rec.RecordFetch("binance", 2, []string{"BTCUSDT"}, []string{"ETHUSDT"}, nil)
	rec.RecordFetch("binance", 2, nil, []string{"BTCUSDT", "ETHUSDT"}, nil)
	rec.RecordFetch("coinbase", 1, nil, []string{"BTCUSDT"}, errors.New("provider down"))

	assertCounter(t, rec.fetchTotal.WithLabelValues("binance", OutcomeSuccess), 1)
	assertCounter(t, rec.fetchTotal.WithLabelValues("binance", OutcomePartial), 1)
	assertCounter(t, rec.fetchTotal.WithLabelValues("binance", OutcomeEmpty), 1)
	assertCounter(t, rec.fetchTotal.WithLabelValues("coinbase", OutcomeError), 1)

	if got := testutil.ToFloat64(rec.ticksFetched.WithLabelValues("binance")); got != 3 {
		t.Fatalf("expected 3 ticks fetched from binance, got %v", got)
	}
	if got := testutil.ToFloat64(rec.missingSymbols.WithLabelValues("binance", "ETHUSDT")); got != 2 {
		t.Fatalf("expected ETHUSDT to be counted twice, got %v", got)
	}
	if got := testutil.ToFloat64(rec.missingSymbols.WithLabelValues("binance", "BTCUSDT")); got != 1 {
		t.Fatalf("expected BTCUSDT to be counted once, got %v", got)
	}
}

func TestRecordFetchLastSuccessOnlyAdvancesOnTicks(t *testing.T) {
	rec := New(prometheus.NewRegistry())
	rec.now = func() time.Time { return time.Unix(1_700_000_000, 0) }

	rec.RecordFetch("binance", 1, []string{"BTCUSDT"}, nil, nil)
	if got := testutil.ToFloat64(rec.lastSuccess.WithLabelValues("binance")); got != 1_700_000_000 {
		t.Fatalf("expected last success 1700000000, got %v", got)
	}
	if got := testutil.ToFloat64(rec.symbolCovered.WithLabelValues("binance", "BTCUSDT")); got != 1 {
		t.Fatalf("expected BTCUSDT covered, got %v", got)
	}

	// A later empty poll must not look like a successful fetch, otherwise a
	// stalled provider would keep the freshness gauge current.
	rec.now = func() time.Time { return time.Unix(1_700_000_060, 0) }
	rec.RecordFetch("binance", 1, nil, []string{"BTCUSDT"}, nil)
	if got := testutil.ToFloat64(rec.lastSuccess.WithLabelValues("binance")); got != 1_700_000_000 {
		t.Fatalf("expected last success to stay at 1700000000, got %v", got)
	}
	if got := testutil.ToFloat64(rec.symbolCovered.WithLabelValues("binance", "BTCUSDT")); got != 0 {
		t.Fatalf("expected BTCUSDT uncovered after an empty poll, got %v", got)
	}
	if got := testutil.ToFloat64(rec.symbolLastPoll.WithLabelValues("binance", "BTCUSDT")); got != 1_700_000_060 {
		t.Fatalf("expected last poll 1700000060, got %v", got)
	}

	rec.RecordFetch("binance", 1, nil, []string{"BTCUSDT"}, errors.New("down"))
	if got := testutil.ToFloat64(rec.lastSuccess.WithLabelValues("binance")); got != 1_700_000_000 {
		t.Fatalf("expected last success to stay at 1700000000 after an error, got %v", got)
	}
}

func TestRecordStreamTickMarksSymbolCoveredAndFresh(t *testing.T) {
	rec := New(prometheus.NewRegistry())
	rec.now = func() time.Time { return time.Unix(1_700_000_120, 0) }

	rec.RecordStreamTick("binance", "BTCUSDT")

	if got := testutil.ToFloat64(rec.symbolCovered.WithLabelValues("binance", "BTCUSDT")); got != 1 {
		t.Fatalf("expected BTCUSDT covered, got %v", got)
	}
	if got := testutil.ToFloat64(rec.symbolLastPoll.WithLabelValues("binance", "BTCUSDT")); got != 1_700_000_120 {
		t.Fatalf("expected last poll 1700000120, got %v", got)
	}
	if got := testutil.ToFloat64(rec.lastSuccess.WithLabelValues("binance")); got != 1_700_000_120 {
		t.Fatalf("expected last success 1700000120, got %v", got)
	}
}

func assertCounter(t *testing.T, counter prometheus.Counter, expected float64) {
	t.Helper()
	if got := testutil.ToFloat64(counter); got != expected {
		t.Fatalf("expected counter %v, got %v", expected, got)
	}
}
