package source

import (
	"math"
	"testing"
)

func TestTradeBatcherFoldsTradesOfOneSecondIntoOneTick(t *testing.T) {
	batcher := NewTradeBatcher()
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 100, Size: 0.5, Buy: true, TsMillis: 1_700_000_000_100})
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 101, Size: 0.25, Buy: false, TsMillis: 1_700_000_000_900})

	// The bucket's second is still open, so a flush at the same time keeps it.
	if ticks := batcher.Flush(1_700_000_000_999); len(ticks) != 0 {
		t.Fatalf("expected the current second to stay open, got %+v", ticks)
	}

	ticks := batcher.Flush(1_700_000_001_000)
	if len(ticks) != 1 {
		t.Fatalf("expected one tick for the closed second, got %+v", ticks)
	}
	tick := ticks[0]
	if tick.Symbol != "BTCUSDT" || tick.Source != "binance" {
		t.Fatalf("unexpected tick identity: %+v", tick)
	}
	if tick.Price != 101 {
		t.Fatalf("expected the newest trade price 101, got %v", tick.Price)
	}
	if math.Abs(tick.Volume-0.75) > 1e-9 {
		t.Fatalf("expected 0.75 volume, got %v", tick.Volume)
	}
	if math.Abs(tick.BuyVolume-0.5) > 1e-9 {
		t.Fatalf("expected 0.5 taker-buy volume, got %v", tick.BuyVolume)
	}
	if tick.TradeCount != 2 {
		t.Fatalf("expected 2 trades, got %d", tick.TradeCount)
	}
	if tick.TsMillis != 1_700_000_000_900 {
		t.Fatalf("expected the newest trade time, got %d", tick.TsMillis)
	}
	// The tick must be valid for the pipeline, or it would never publish.
	if !tick.Valid() {
		t.Fatalf("expected a valid tick, got %+v", tick)
	}
}

func TestTradeBatcherKeepsSymbolsAndSecondsSeparate(t *testing.T) {
	batcher := NewTradeBatcher()
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 100, Size: 1, TsMillis: 1_700_000_000_000})
	batcher.Add(Trade{Symbol: "ETHUSDT", Source: "binance", Price: 10, Size: 2, TsMillis: 1_700_000_000_000})
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 102, Size: 3, TsMillis: 1_700_000_001_000})

	ticks := batcher.Flush(1_700_000_002_000)
	if len(ticks) != 3 {
		t.Fatalf("expected three ticks, got %+v", ticks)
	}
	// Deterministic ordering: older second first, then by symbol.
	if ticks[0].Symbol != "BTCUSDT" || ticks[0].TsMillis != 1_700_000_000_000 {
		t.Fatalf("unexpected first tick %+v", ticks[0])
	}
	if ticks[1].Symbol != "ETHUSDT" {
		t.Fatalf("unexpected second tick %+v", ticks[1])
	}
	if ticks[2].Symbol != "BTCUSDT" || ticks[2].Volume != 3 {
		t.Fatalf("unexpected third tick %+v", ticks[2])
	}
}

func TestTradeBatcherDrainEmitsTheOpenSecond(t *testing.T) {
	batcher := NewTradeBatcher()
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 100, Size: 1, TsMillis: 1_700_000_000_500})

	ticks := batcher.Drain()
	if len(ticks) != 1 {
		t.Fatalf("expected the open second to be drained, got %+v", ticks)
	}
	if len(batcher.Drain()) != 0 {
		t.Fatal("expected drain to clear the batcher")
	}
}

func TestTradeBatcherIgnoresUnusableTrades(t *testing.T) {
	batcher := NewTradeBatcher()
	batcher.Add(Trade{Symbol: "", Source: "binance", Price: 1, Size: 1, TsMillis: 1})
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 0, Size: 1, TsMillis: 1_700_000_000_000})
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 1, Size: -1, TsMillis: 1_700_000_000_000})
	batcher.Add(Trade{Symbol: "BTCUSDT", Source: "binance", Price: 1, Size: 1, TsMillis: 0})

	if ticks := batcher.Drain(); len(ticks) != 0 {
		t.Fatalf("expected unusable trades to be ignored, got %+v", ticks)
	}
}

func TestSplitSymbolsCapsAndDeduplicates(t *testing.T) {
	chunks := splitSymbols([]string{"A", "B", "A", "C"}, 2)
	if len(chunks) != 2 {
		t.Fatalf("expected two chunks, got %v", chunks)
	}
	if len(chunks[0]) != 2 || chunks[0][0] != "A" || chunks[0][1] != "B" {
		t.Fatalf("unexpected first chunk %v", chunks[0])
	}
	if len(chunks[1]) != 1 || chunks[1][0] != "C" {
		t.Fatalf("unexpected second chunk %v", chunks[1])
	}
}
