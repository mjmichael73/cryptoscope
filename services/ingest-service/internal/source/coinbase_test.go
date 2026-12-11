package source

import (
	"context"
	"fmt"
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

func TestCoinbaseFetchUsesThePricedQuoteProduct(t *testing.T) {
	requested := make(chan string, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requested <- r.URL.Path
		_, _ = w.Write([]byte(`[]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got := <-requested; got != "/products/BTC-USD/trades" {
		t.Fatalf("expected the USD trades product to be requested, got %s", got)
	}
}

func TestCoinbaseFirstPollSeedsTheCursorWithoutATick(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[
			{"trade_id":10,"price":"50000.00","size":"0.5","side":"buy","time":"2026-01-15T10:30:00Z"}
		]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 || len(result.Misses) != 0 {
		t.Fatalf("first poll must only seed the cursor, got %+v", result)
	}
}

func TestCoinbaseEmptyFirstPollDoesNotSeedTheCursor(t *testing.T) {
	polls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		polls++
		if polls == 1 {
			_, _ = w.Write([]byte(`[]`))
			return
		}
		_, _ = w.Write([]byte(`[
			{"trade_id":10,"price":"50000.00","size":"0.5","side":"buy","time":"2026-01-15T10:30:00Z"}
		]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("empty poll: %v", err)
	}
	// An empty page must not seed cursor 0: the next page is still the seed and
	// must not be replayed as new volume.
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("an empty first poll must not replay the next page as new trades, got %+v", result.Ticks)
	}
}

func TestCoinbaseCursorDoesNotMoveBackwards(t *testing.T) {
	polls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		polls++
		switch polls {
		case 1:
			_, _ = w.Write([]byte(`[{"trade_id":100,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:00Z"}]`))
		case 2:
			_, _ = w.Write([]byte(`[
				{"trade_id":105,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:05Z"},
				{"trade_id":104,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:04Z"},
				{"trade_id":103,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:03Z"},
				{"trade_id":102,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:02Z"},
				{"trade_id":101,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:01Z"}
			]`))
		case 3:
			// A lagging page whose newest id is below the cursor must not move
			// the cursor backwards.
			_, _ = w.Write([]byte(`[
				{"trade_id":103,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:03Z"},
				{"trade_id":102,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:02Z"},
				{"trade_id":101,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:01Z"},
				{"trade_id":100,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:00Z"}
			]`))
		default:
			_, _ = w.Write([]byte(`[
				{"trade_id":106,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:06Z"},
				{"trade_id":105,"price":"50000","size":"1","side":"buy","time":"2026-01-15T10:30:05Z"}
			]`))
		}
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	for i := 0; i < 3; i++ {
		if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
			t.Fatalf("poll %d: %v", i+1, err)
		}
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("final poll: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected one tick, got %+v", result)
	}
	if result.Ticks[0].Volume != 1 {
		t.Fatalf("expected only trade 106 to be new, got volume %v", result.Ticks[0].Volume)
	}
}

func TestCoinbaseFoldsNewTradesIntoTakerSplit(t *testing.T) {
	polls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		polls++
		if polls == 1 {
			_, _ = w.Write([]byte(`[{"trade_id":10,"price":"50000.00","size":"0.4","side":"sell","time":"2026-01-15T10:30:00Z"}]`))
			return
		}
		// Coinbase's side is the maker order side. The 0.5 trade has a maker
		// sell, so its taker bought; the 0.3 trade has a maker buy, so its
		// taker sold.
		_, _ = w.Write([]byte(`[
			{"trade_id":12,"price":"50100.00","size":"0.5","side":"sell","time":"2026-01-15T10:30:12Z"},
			{"trade_id":11,"price":"50090.00","size":"0.3","side":"buy","time":"2026-01-15T10:30:11Z"},
			{"trade_id":10,"price":"50000.00","size":"0.4","side":"sell","time":"2026-01-15T10:30:00Z"}
		]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected 1 tick, got %d", len(result.Ticks))
	}

	tick := result.Ticks[0]
	// A BTC-USD quote must not be labelled BTCUSDT, or it would aggregate into
	// the Binance USDT candle series.
	if tick.Symbol != "BTCUSD" || tick.Source != "coinbase" {
		t.Fatalf("unexpected tick identity: %+v", tick)
	}
	if tick.Price != 50100 {
		t.Fatalf("expected the newest trade price 50100, got %v", tick.Price)
	}
	if tick.Volume != 0.8 {
		t.Fatalf("expected 0.8 volume from the two new trades, got %v", tick.Volume)
	}
	if tick.BuyVolume != 0.5 {
		t.Fatalf("expected 0.5 taker-buy volume from the maker-sell trade, got %v", tick.BuyVolume)
	}
	if tick.TradeCount != 2 {
		t.Fatalf("expected 2 trades, got %d", tick.TradeCount)
	}
	if tick.TsMillis == 0 {
		t.Fatal("expected the newest trade time to be parsed")
	}
}

func TestCoinbaseNoNewTradesIsNotAMiss(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`[{"trade_id":10,"price":"50000","size":"0.5","side":"buy","time":"2026-01-15T10:30:00Z"}]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 || len(result.Misses) != 0 || len(result.TradeGaps) != 0 {
		t.Fatalf("expected a quiet poll, got %+v", result)
	}
}

func TestCoinbaseReportsTradeBurstGap(t *testing.T) {
	seed := true
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if seed {
			seed = false
			_, _ = w.Write([]byte(`[{"trade_id":1000,"price":"50000","size":"0.1","side":"buy","time":"2026-01-15T10:30:00Z"}]`))
			return
		}
		// A full page whose oldest id is far beyond the cursor means trades
		// were dropped by the page limit.
		_, _ = w.Write([]byte(coinbaseTradesPage(1500, coinbaseTradePageSize)))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.TradeGaps) != 1 {
		t.Fatalf("expected one trade gap, got %+v", result.TradeGaps)
	}
	gap := result.TradeGaps[0]
	if gap.Symbol != "BTCUSDT" {
		t.Fatalf("expected the gap to name BTCUSDT, got %s", gap.Symbol)
	}
	if gap.MissedTrades != 499 {
		t.Fatalf("expected 499 missed trades, got %d", gap.MissedTrades)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected the visible trades to still produce a tick, got %d", len(result.Ticks))
	}
}

func TestCoinbaseReportsFailedProductAsMiss(t *testing.T) {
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

func TestCoinbaseReportsUnsupportedSymbol(t *testing.T) {
	requested := make(chan struct{}, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requested <- struct{}{}
		_, _ = w.Write([]byte(`[]`))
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

func TestCoinbaseReportsPartialBatch(t *testing.T) {
	polls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Fail one product and price the other so the batch is partial rather
		// than wholly failed.
		if strings.Contains(r.URL.Path, "ETH-USD") {
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		polls++
		if polls == 1 {
			_, _ = w.Write([]byte(`[{"trade_id":10,"price":"50000","size":"0.5","side":"buy","time":"2026-01-15T10:30:00Z"}]`))
			return
		}
		_, _ = w.Write([]byte(`[
			{"trade_id":11,"price":"50100","size":"0.2","side":"buy","time":"2026-01-15T10:30:10Z"},
			{"trade_id":10,"price":"50000","size":"0.5","side":"buy","time":"2026-01-15T10:30:00Z"}
		]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	// Seed both products; ETH fails, so only BTC is seeded.
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT", "ETHUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Misses) != 1 || result.Misses[0].Symbol != "ETHUSDT" {
		t.Fatalf("expected ETHUSDT to be reported missing, got %+v", result.Misses)
	}
	if len(result.Ticks) != 1 || result.Ticks[0].Symbol != "BTCUSD" {
		t.Fatalf("expected the BTCUSD tick to survive, got %+v", result.Ticks)
	}
}

func TestCoinbaseMalformedBodyIsARequestFailure(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{}`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected 0 ticks for an undecodable response, got %d", len(result.Ticks))
	}
	if len(result.Misses) != 1 || result.Misses[0].Reason != ReasonRequestFailed {
		t.Fatalf("expected request_failed, got %+v", result.Misses)
	}
}

func TestCoinbaseUnparsableTradesAreReported(t *testing.T) {
	seeded := false
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !seeded {
			seeded = true
			_, _ = w.Write([]byte(`[{"trade_id":10,"price":"50000","size":"0.5","side":"buy","time":"2026-01-15T10:30:00Z"}]`))
			return
		}
		_, _ = w.Write([]byte(`[{"trade_id":11,"price":"nope","size":"0.5","side":"buy","time":"2026-01-15T10:30:01Z"}]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Misses) != 1 || result.Misses[0].Reason != ReasonUnparsablePrice {
		t.Fatalf("expected unparsable_price, got %+v", result.Misses)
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
		{"BTCUSD", "BTC-USD"},
		{"UNKNOWN", ""},
		// Degenerate inputs keep today's behavior; the mapping is not a validator.
		{"USDT", "-USD"},
		{"USD", "-USD"},
	}
	for _, tc := range cases {
		got := toProduct(tc.input)
		if got != tc.expected {
			t.Fatalf("toProduct(%s): expected %s, got %s", tc.input, tc.expected, got)
		}
	}
}

// coinbaseTradesPage builds a newest-first trade page of count trades starting
// at trade id first, alternating taker sides.
func coinbaseTradesPage(first int64, count int) string {
	var buf strings.Builder
	buf.WriteString("[")
	for i := count - 1; i >= 0; i-- {
		if i != count-1 {
			buf.WriteString(",")
		}
		side := "buy"
		if i%2 == 0 {
			side = "sell"
		}
		fmt.Fprintf(
			&buf,
			`{"trade_id":%d,"price":"50000","size":"0.001","side":"%s","time":"2026-01-15T10:30:00Z"}`,
			first+int64(i),
			side,
		)
	}
	buf.WriteString("]")
	return buf.String()
}
