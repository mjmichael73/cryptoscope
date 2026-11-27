package source

import (
	"context"
	"fmt"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestBinanceFirstPollSeedsTheCursorWithoutATick(t *testing.T) {
	var fromIDs []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		from := r.URL.Query().Get("fromId")
		fromIDs = append(fromIDs, from)
		switch from {
		case "":
			// Newest trade only; it must not contribute a candle.
			_, _ = w.Write([]byte(`[{"a":100,"p":"50000","q":"0.5","T":1700000000000,"m":true}]`))
		default:
			_, _ = w.Write([]byte(`[]`))
		}
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("first poll must only seed the cursor, got %+v", result.Ticks)
	}
	if len(result.Misses) != 0 {
		t.Fatalf("expected no misses, got %+v", result.Misses)
	}
	if len(fromIDs) != 1 || fromIDs[0] != "" {
		t.Fatalf("expected one uncursored request, got %v", fromIDs)
	}
}

func TestBinanceFoldsNewTradesIntoTakerSplit(t *testing.T) {
	var fromIDs []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		from := r.URL.Query().Get("fromId")
		fromIDs = append(fromIDs, from)
		switch from {
		case "":
			_, _ = w.Write([]byte(`[{"a":100,"p":"50000","q":"0.1","T":1700000000000,"m":true}]`))
		case "101":
			_, _ = w.Write([]byte(`[
				{"a":101,"p":"50010","q":"0.2","T":1700000001000,"m":false},
				{"a":102,"p":"50020","q":"0.3","T":1700000002000,"m":true},
				{"a":103,"p":"50030","q":"0.4","T":1700000003000,"m":false}
			]`))
		default:
			_, _ = w.Write([]byte(`[]`))
		}
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected 1 tick, got %d", len(result.Ticks))
	}

	tick := result.Ticks[0]
	if tick.Symbol != "BTCUSDT" || tick.Source != "binance" {
		t.Fatalf("unexpected tick identity: %+v", tick)
	}
	if tick.Price != 50030 {
		t.Fatalf("expected the newest trade price 50030, got %v", tick.Price)
	}
	if math.Abs(tick.Volume-0.9) > 1e-9 {
		t.Fatalf("expected 0.9 volume, got %v", tick.Volume)
	}
	if math.Abs(tick.BuyVolume-0.6) > 1e-9 {
		t.Fatalf("expected 0.6 taker-buy volume, got %v", tick.BuyVolume)
	}
	if tick.TradeCount != 3 {
		t.Fatalf("expected 3 trades, got %d", tick.TradeCount)
	}
	if tick.TsMillis != 1700000003000 {
		t.Fatalf("expected the last trade time, got %d", tick.TsMillis)
	}

	// The next poll continues from the last aggregate-trade id.
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("follow-up poll: %v", err)
	}
	if len(fromIDs) != 3 || fromIDs[2] != "104" {
		t.Fatalf("expected the cursor to advance to 104, got %v", fromIDs)
	}
}

func TestBinancePaginatesUntilCaughtUp(t *testing.T) {
	var fromIDs []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		from := r.URL.Query().Get("fromId")
		fromIDs = append(fromIDs, from)
		switch from {
		case "":
			_, _ = w.Write([]byte(`[{"a":99,"p":"50000","q":"0.1","T":1700000000000,"m":true}]`))
		case "100":
			_, _ = w.Write([]byte(binanceTrades(100, binanceTradePageSize)))
		case "1100":
			_, _ = w.Write([]byte(`[{"a":1100,"p":"50000","q":"0.001","T":1700000100000,"m":false}]`))
		default:
			_, _ = w.Write([]byte(`[]`))
		}
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected 1 tick, got %d", len(result.Ticks))
	}
	if want := binanceTradePageSize + 1; result.Ticks[0].TradeCount != int64(want) {
		t.Fatalf("expected %d trades across both pages, got %d", want, result.Ticks[0].TradeCount)
	}

	if _, err := src.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("follow-up poll: %v", err)
	}
	if last := fromIDs[len(fromIDs)-1]; last != "1101" {
		t.Fatalf("expected the cursor to advance past both pages, got %s", last)
	}
}

func TestBinanceNoNewTradesIsNotAMiss(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("fromId") == "" {
			_, _ = w.Write([]byte(`[{"a":7,"p":"50000","q":"0.1","T":1700000000000,"m":false}]`))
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
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 || len(result.Misses) != 0 {
		t.Fatalf("expected a quiet poll with no ticks or misses, got %+v", result)
	}
}

func TestBinanceUnknownSymbolIsAMiss(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte(`{"code":-1121,"msg":"Invalid symbol."}`))
	}))
	defer server.Close()

	src := NewBinance(server.URL)
	result, err := src.Fetch(context.Background(), []string{"NOPEUSDT"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Misses) != 1 || result.Misses[0].Reason != ReasonNotListed {
		t.Fatalf("expected a not_listed miss, got %+v", result.Misses)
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

func TestBinanceUnparsableTradesAreReportedAndSkipped(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("fromId") == "" {
			_, _ = w.Write([]byte(`[{"a":10,"p":"50000","q":"0.1","T":1700000000000,"m":false}]`))
			return
		}
		if r.URL.Query().Get("fromId") == "11" {
			_, _ = w.Write([]byte(`[{"a":11,"p":"not-a-number","q":"0.2","T":1700000001000,"m":false}]`))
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
		t.Fatalf("unexpected error: %v", err)
	}
	if len(result.Ticks) != 0 {
		t.Fatalf("expected no ticks, got %+v", result.Ticks)
	}
	if len(result.Misses) != 1 || result.Misses[0].Reason != ReasonUnparsablePrice {
		t.Fatalf("expected unparsable_price, got %+v", result.Misses)
	}

	// The bad trade must not block the cursor forever.
	next, err := src.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("follow-up poll: %v", err)
	}
	if len(next.Misses) != 0 || len(next.Ticks) != 0 {
		t.Fatalf("expected the cursor to move past the bad trade, got %+v", next)
	}
}

// binanceTrades builds a page of aggregate trades starting at id first.
func binanceTrades(first, count int) string {
	var buf strings.Builder
	buf.WriteString("[")
	for i := 0; i < count; i++ {
		if i > 0 {
			buf.WriteString(",")
		}
		fmt.Fprintf(
			&buf,
			`{"a":%d,"p":"50000","q":"0.001","T":%d,"m":%t}`,
			first+i,
			1700000000000+i,
			i%2 == 0,
		)
	}
	buf.WriteString("]")
	return buf.String()
}
