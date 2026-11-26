package source

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestCoinbaseName(t *testing.T) {
	c := NewCoinbase("https://api.exchange.coinbase.com")
	if c.Name() != "coinbase" {
		t.Fatalf("expected coinbase, got %s", c.Name())
	}
}

func TestCoinbaseFetchReturnsParsedTicks(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(`{"price":"50000.00","volume":"100.5","time":"2026-01-15T10:30:00Z"}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected 1 tick, got %d", len(result.Ticks))
	}
	// A BTC-USD quote must not be labelled BTCUSDT, or it would aggregate into
	// the Binance USDT candle series.
	if result.Ticks[0].Symbol != "BTCUSD" {
		t.Fatalf("expected BTCUSD, got %s", result.Ticks[0].Symbol)
	}
	if result.Ticks[0].Price != 50000.00 {
		t.Fatalf("expected 50000.00, got %f", result.Ticks[0].Price)
	}
	if result.Ticks[0].Source != "coinbase" {
		t.Fatalf("expected coinbase source, got %s", result.Ticks[0].Source)
	}
	if len(result.Misses) != 0 {
		t.Fatalf("expected no misses, got %+v", result.Misses)
	}
}

func TestCoinbaseFetchFiltersSymbols(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(`{"price":"50000.00","volume":"100","time":"2026-01-15T10:30:00Z"}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 2 {
		t.Fatalf("expected 2 ticks, got %d", len(result.Ticks))
	}
	if result.Ticks[0].Symbol != "BTCUSD" {
		t.Fatalf("expected BTCUSD, got %s", result.Ticks[0].Symbol)
	}
	if result.Ticks[1].Symbol != "ETHUSD" {
		t.Fatalf("expected ETHUSD, got %s", result.Ticks[1].Symbol)
	}
}

func TestCoinbaseFetchReportsFailedProductAsMiss(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusTooManyRequests)
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("Fetch should not propagate per-symbol errors, got: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected 0 ticks for non-200 response, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 1 {
		t.Fatalf("expected the failed product to be reported, got %+v", result.Misses)
	}
	if result.Misses[0].Symbol != "BTCUSDT" || result.Misses[0].Reason != ReasonRequestFailed {
		t.Fatalf("expected BTCUSDT request_failed, got %+v", result.Misses[0])
	}
}

func TestCoinbaseFetchReportsUnsupportedSymbol(t *testing.T) {
	requested := make(chan struct{}, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requested <- struct{}{}
		w.Write([]byte(`{"price":"1.00"}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"UNKNOWN"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected no ticks, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 1 || result.Misses[0].Reason != ReasonUnsupportedSymbol {
		t.Fatalf("expected an unsupported_symbol miss, got %+v", result.Misses)
	}
	select {
	case <-requested:
		t.Fatal("an unmappable symbol should not reach the provider")
	default:
	}
}

func TestCoinbaseFetchReportsPartialBatch(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Fail one product and price the other so the batch is partial rather
		// than wholly failed.
		if strings.Contains(r.URL.Path, "ETH-USD") {
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		w.Write([]byte(`{"price":"50000.00","volume":"100"}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 || result.Ticks[0].Symbol != "BTCUSD" {
		t.Fatalf("expected the BTCUSD tick to survive, got %+v", result.Ticks)
	}
	if len(result.Misses) != 1 || result.Misses[0].Symbol != "ETHUSDT" {
		t.Fatalf("expected ETHUSDT to be reported missing, got %+v", result.Misses)
	}
}

func TestCoinbaseFetchEmptyResponse(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(`{}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected 0 ticks for empty response, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 1 {
		t.Fatalf("expected the empty response to be reported, got %+v", result.Misses)
	}
}

func TestCoinbaseFetchUsesThePricedQuoteSymbol(t *testing.T) {
	requested := make(chan string, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requested <- r.URL.Path
		w.Write([]byte(`{"price":"2.50","volume":"10"}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got := <-requested; got != "/products/BTC-USD/ticker" {
		t.Fatalf("expected the USD product to be requested, got %s", got)
	}
	if len(result.Ticks) != 1 || result.Ticks[0].Symbol != "BTCUSD" {
		t.Fatalf("expected one BTCUSD tick, got %+v", result.Ticks)
	}
}

func TestProductSymbol(t *testing.T) {
	cases := []struct {
		product  string
		expected string
	}{
		{"BTC-USD", "BTCUSD"},
		{"ETH-USD", "ETHUSD"},
		{"BTC-USDT", "BTCUSDT"},
	}
	for _, tc := range cases {
		if got := productSymbol(tc.product); got != tc.expected {
			t.Fatalf("productSymbol(%s): expected %s, got %s", tc.product, tc.expected, got)
		}
	}
}

func TestToProduct(t *testing.T) {
	cases := []struct {
		input    string
		expected string
	}{
		{"BTCUSDT", "BTC-USD"},
		{"ETHUSDT", "ETH-USD"},
		{"SOLUSDT", "SOL-USD"},
		{"XRPUSDT", "XRP-USD"},
		{"DOGEUSDT", "DOGE-USD"},
		{"UNKNOWN", ""},
	}
	for _, tc := range cases {
		got := toProduct(tc.input)
		if got != tc.expected {
			t.Fatalf("toProduct(%s): expected %s, got %s", tc.input, tc.expected, got)
		}
	}
}
