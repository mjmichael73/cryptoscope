package source

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestPrintCollectorThresholdsAndTrims(t *testing.T) {
	collector := newPrintCollector(1_000)
	collector.add(100, 5, true, 2_000)   // 500: below threshold
	collector.add(100, 10, false, 1_000) // 1000: kept
	collector.add(0, 10, true, 1_000)    // unusable price
	collector.add(100, -1, true, 1_000)  // unusable size
	collector.add(100, 10, true, 0)      // unusable time

	prints := collector.result()
	if len(prints) != 1 {
		t.Fatalf("expected one print above the threshold, got %+v", prints)
	}
	if prints[0].Notional != 1_000 || prints[0].Buy || prints[0].TsMillis != 1_000 {
		t.Fatalf("unexpected print: %+v", prints[0])
	}
}

func TestPrintCollectorDisabledByZeroThreshold(t *testing.T) {
	collector := newPrintCollector(0)
	collector.add(50_000, 100, true, 1_000)
	if prints := collector.result(); len(prints) != 0 {
		t.Fatalf("expected collection to be disabled, got %+v", prints)
	}
}

func TestPrintCollectorKeepsLargestAndOrdersByTime(t *testing.T) {
	collector := newPrintCollector(1)
	for i := 0; i < maxLargePrintsPerTick+5; i++ {
		// Later trades are smaller, so the first ones must survive the cap.
		collector.add(100, float64(100-i), true, int64(10_000+i))
	}
	prints := collector.result()
	if len(prints) != maxLargePrintsPerTick {
		t.Fatalf("expected %d prints, got %d", maxLargePrintsPerTick, len(prints))
	}
	for i := 1; i < len(prints); i++ {
		if prints[i-1].TsMillis > prints[i].TsMillis {
			t.Fatalf("prints are not ordered by time: %+v", prints)
		}
	}
	if prints[len(prints)-1].Size != 100-float64(maxLargePrintsPerTick-1) {
		t.Fatalf("expected the largest prints to survive, got %+v", prints)
	}
}

func TestAggregateBinanceTradesForwardsLargePrints(t *testing.T) {
	tick, ok := aggregateBinanceTrades("BTCUSDT", []binanceAggTrade{
		{ID: 1, Price: "50000", Qty: "0.1", Time: 1_000, BuyerIsMaker: false},
		{ID: 2, Price: "50000", Qty: "3", Time: 2_000, BuyerIsMaker: true},
	}, 100_000)
	if !ok {
		t.Fatal("expected a tick")
	}
	if len(tick.LargePrints) != 1 {
		t.Fatalf("expected one large print, got %+v", tick.LargePrints)
	}
	print := tick.LargePrints[0]
	if print.Size != 3 || print.Notional != 150_000 || print.Buy {
		t.Fatalf("a maker-buy trade is a taker sell: %+v", print)
	}
	if print.TsMillis != 2_000 {
		t.Fatalf("expected the trade's own time, got %d", print.TsMillis)
	}
}

func TestTradeBatcherForwardsLargePrints(t *testing.T) {
	batcher := NewTradeBatcherWithThreshold(100_000)
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 50_000, Size: 3, Buy: true, TsMillis: 1_700_000_000_100})
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 50_000, Size: 0.1, Buy: true, TsMillis: 1_700_000_000_200})

	ticks := batcher.Flush(1_700_000_001_000)
	if len(ticks) != 1 {
		t.Fatalf("expected one tick, got %+v", ticks)
	}
	if len(ticks[0].LargePrints) != 1 || ticks[0].LargePrints[0].Size != 3 {
		t.Fatalf("expected only the large trade to be marked, got %+v", ticks[0].LargePrints)
	}
}

func TestCoinbaseFetchForwardsLargePrints(t *testing.T) {
	polls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		polls++
		if polls == 1 {
			_, _ = w.Write([]byte(`[{"trade_id":10,"price":"50000","size":"0.1","side":"sell","time":"2026-01-15T10:30:00Z"}]`))
			return
		}
		_, _ = w.Write([]byte(`[
			{"trade_id":11,"price":"50000","size":"3","side":"sell","time":"2026-01-15T10:30:01Z"},
			{"trade_id":10,"price":"50000","size":"0.1","side":"sell","time":"2026-01-15T10:30:00Z"}
		]`))
	}))
	defer server.Close()

	c := NewCoinbase(server.URL)
	c.SetLargePrintNotional(100_000)
	if _, err := c.Fetch(context.Background(), []string{"BTCUSDT"}); err != nil {
		t.Fatalf("seed poll: %v", err)
	}
	result, err := c.Fetch(context.Background(), []string{"BTCUSDT"})
	if err != nil {
		t.Fatalf("poll: %v", err)
	}
	if len(result.Ticks) != 1 {
		t.Fatalf("expected one tick, got %+v", result)
	}
	prints := result.Ticks[0].LargePrints
	if len(prints) != 1 {
		t.Fatalf("expected one large print, got %+v", prints)
	}
	if !prints[0].Buy || prints[0].Size != 3 {
		t.Fatalf("a maker sell is a taker buy: %+v", prints[0])
	}
}
