package domain

import (
	"math"
	"testing"
)

func TestDepthSnapshotValid(t *testing.T) {
	good := DepthSnapshot{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		TsMillis: 1_700_000_000_000,
		Bids:     []DepthLevel{{Price: 100, Size: 2}},
		Asks:     []DepthLevel{{Price: 101, Size: 1}},
	}
	if !good.Valid() {
		t.Fatal("expected a complete snapshot to be valid")
	}

	cases := map[string]DepthSnapshot{
		"missing symbol": good,
		"missing source": good,
		"no timestamp":   good,
		"empty bids":     good,
		"empty asks":     good,
		"bad bid price":  good,
		"negative size":  good,
	}
	bad := cases["missing symbol"]
	bad.Symbol = ""
	cases["missing symbol"] = bad
	bad = cases["missing source"]
	bad.Source = ""
	cases["missing source"] = bad
	bad = cases["no timestamp"]
	bad.TsMillis = 0
	cases["no timestamp"] = bad
	bad = cases["empty bids"]
	bad.Bids = nil
	cases["empty bids"] = bad
	bad = cases["empty asks"]
	bad.Asks = nil
	cases["empty asks"] = bad
	bad = cases["bad bid price"]
	bad.Bids = []DepthLevel{{Price: 0, Size: 1}}
	cases["bad bid price"] = bad
	bad = cases["negative size"]
	bad.Asks = []DepthLevel{{Price: 101, Size: -1}}
	cases["negative size"] = bad

	for name, snapshot := range cases {
		t.Run(name, func(t *testing.T) {
			if snapshot.Valid() {
				t.Fatalf("expected %s to be invalid", name)
			}
		})
	}
}

func TestDepthSnapshotImbalance(t *testing.T) {
	snapshot := DepthSnapshot{
		Bids: []DepthLevel{{Price: 100, Size: 3}, {Price: 99, Size: 1}},
		Asks: []DepthLevel{{Price: 101, Size: 1}},
	}
	// (4 - 1) / (4 + 1) = 0.6: bids dominate the top of the book.
	if got := snapshot.Imbalance(); math.Abs(got-0.6) > 1e-9 {
		t.Fatalf("expected 0.6 imbalance, got %v", got)
	}

	empty := DepthSnapshot{}
	if got := empty.Imbalance(); got != 0 {
		t.Fatalf("expected an empty book to have zero imbalance, got %v", got)
	}

	sellHeavy := DepthSnapshot{
		Bids: []DepthLevel{{Price: 100, Size: 1}},
		Asks: []DepthLevel{{Price: 101, Size: 3}},
	}
	if got := sellHeavy.Imbalance(); math.Abs(got-(-0.5)) > 1e-9 {
		t.Fatalf("expected -0.5 imbalance, got %v", got)
	}
}
