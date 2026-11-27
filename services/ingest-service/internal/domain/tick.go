// Package domain holds the value types the ingest service works with.
package domain

import (
	"crypto/sha1"
	"encoding/hex"
	"fmt"
)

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
	return t.Volume >= 0 && t.BuyVolume >= 0 && t.BuyVolume <= t.Volume
}
