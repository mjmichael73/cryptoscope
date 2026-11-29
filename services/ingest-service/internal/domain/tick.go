// Package domain holds the value types the ingest service works with.
package domain

import (
	"crypto/sha1"
	"encoding/hex"
	"fmt"
)

// LargePrint is one trade large enough to be worth marking on a chart. Ingest
// forwards only trades at or above the configured notional threshold, and at
// most maxLargePrintsPerTick per tick, so a busy second cannot bloat the Kafka
// record.
type LargePrint struct {
	// TsMillis is the exchange trade time in Unix milliseconds.
	TsMillis int64   `json:"ts_millis"`
	Price    float64 `json:"price"`
	Size     float64 `json:"size"`
	// Buy reports whether the taker was the buyer.
	Buy bool `json:"buy"`
	// Notional is Price * Size in the quote currency.
	Notional float64 `json:"notional"`
}

// Tick is a single normalized price observation from a market data source.
// Every source is mapped into this shape so the rest of the pipeline does not
// care where a price came from.
type Tick struct {
	Symbol string  `json:"symbol"`
	Price  float64 `json:"price"`
	// Volume is the base-asset quantity traded since the previous poll, not a
	// rolling provider figure, so the aggregator can add it to one candle.
	Volume float64 `json:"volume"`
	// BuyVolume is the part of Volume where the taker was the buyer. The rest
	// is taker sell volume, which is what cumulative volume delta needs.
	BuyVolume float64 `json:"buy_volume"`
	// TradeCount is how many trades the tick represents; snapshot sources that
	// cannot count trades send 0 and the aggregator counts the tick as one.
	TradeCount int64  `json:"trade_count"`
	Source     string `json:"source"`
	TsMillis   int64  `json:"ts_millis"`
	// LargePrints holds the trades in this observation that crossed the
	// configured notional threshold, oldest first. It is empty when large-print
	// collection is disabled.
	LargePrints []LargePrint `json:"large_prints,omitempty"`
}

// DedupeKey returns a deterministic key for the tick. The same observation from
// the same source at the same second collapses to one key, which is what lets
// the pipeline drop duplicates after a retry.
func (t Tick) DedupeKey() string {
	seconds := t.TsMillis / 1000
	raw := fmt.Sprintf("%s|%s|%d", t.Source, t.Symbol, seconds)
	sum := sha1.Sum([]byte(raw))
	return hex.EncodeToString(sum[:])
}

// Valid reports whether the tick carries the minimum fields the pipeline needs.
func (t Tick) Valid() bool {
	if t.Symbol == "" || t.Source == "" || t.Price <= 0 || t.TsMillis <= 0 {
		return false
	}
	// A negative quantity or buy share would corrupt a candle's volume and its
	// taker split, so reject it rather than storing nonsense.
	if t.Volume < 0 || t.BuyVolume < 0 || t.BuyVolume > t.Volume {
		return false
	}
	for _, print := range t.LargePrints {
		if print.Price <= 0 || print.Size < 0 || print.TsMillis <= 0 {
			return false
		}
	}
	return true
}
