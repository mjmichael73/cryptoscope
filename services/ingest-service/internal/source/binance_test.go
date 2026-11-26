package source

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestBinanceFetchFiltersToWantedSymbols(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`[
			{"symbol":"BTCUSDT","price":"51000.10"},
			{"symbol":"ETHUSDT","price":"2400.55"},
			{"symbol":"DOGEUSDT","price":"0.12"}
		]`))
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 2 {
		t.Fatalf("expected 2 ticks, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 0 {
		t.Fatalf("expected no misses, got %+v", result.Misses)
	}
	for _, tick := range result.Ticks {
		if tick.Source != "binance" {
			t.Fatalf("expected source binance, got %q", tick.Source)
		}
		if tick.Price <= 0 {
			t.Fatalf("expected positive price, got %v", tick.Price)
		}
	}
}

func TestBinanceFetchHandlesNonOKStatus(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusTooManyRequests)
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err == nil {
		t.Fatal("expected an error on non-OK status")
	}
}

func TestBinanceFetchReportsMissingSymbols(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[{"symbol":"BTCUSDT","price":"51000.10"}]`))
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected 1 tick, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 1 {
		t.Fatalf("expected 1 miss, got %+v", result.Misses)
	}
	if result.Misses[0].Symbol != "ETHUSDT" || result.Misses[0].Reason != ReasonNotListed {
		t.Fatalf("expected ETHUSDT to be reported as not listed, got %+v", result.Misses[0])
	}
	missing := result.MissingSymbols()
	if len(missing) != 1 || missing[0] != "ETHUSDT" {
		t.Fatalf("expected MissingSymbols to return ETHUSDT, got %v", missing)
	}
}

func TestBinanceFetchReportsUnparsablePrice(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[{"symbol":"BTCUSDT","price":"not-a-number"}]`))
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected no ticks, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 1 {
		t.Fatalf("expected 1 miss, got %+v", result.Misses)
	}
	if result.Misses[0].Reason != ReasonUnparsablePrice {
		t.Fatalf("expected unparsable_price, got %q", result.Misses[0].Reason)
	}
}

func TestBinanceFetchEmptyResponseReportsEverySymbol(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[]`))
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected no ticks, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 2 {
		t.Fatalf("expected both symbols to be reported missing, got %+v", result.Misses)
	}
}
