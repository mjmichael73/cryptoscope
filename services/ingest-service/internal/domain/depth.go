package domain

import "math"

// DepthLevel is one price level of an order-book snapshot: the aggregated
// resting size at a price, in the base asset.
type DepthLevel struct {
	Price float64 `json:"price"`
	Size  float64 `json:"size"`
}

// DepthSnapshot is a top-of-book observation from one venue. It is a point in
// time, not a delta: the exchange sends the full top-N book, so consumers can
// treat each record independently instead of replaying changes.
type DepthSnapshot struct {
	Symbol string `json:"symbol"`
	Source string `json:"source"`
	// TsMillis is the observation time in Unix milliseconds. Partial-depth
	// streams do not carry an exchange timestamp, so the consumer stamps it.
	TsMillis int64        `json:"ts_millis"`
	Bids     []DepthLevel `json:"bids"`
	Asks     []DepthLevel `json:"asks"`
}

// Valid reports whether the snapshot carries the minimum fields the pipeline
// needs. A book without both sides is useless for imbalance and heatmap reads,
// so it is rejected rather than stored as a half-empty row.
func (s DepthSnapshot) Valid() bool {
	if s.Symbol == "" || s.Source == "" || s.TsMillis <= 0 {
		return false
	}
	if len(s.Bids) == 0 || len(s.Asks) == 0 {
		return false
	}
	for _, level := range append(append([]DepthLevel{}, s.Bids...), s.Asks...) {
		if level.Price <= 0 || level.Size < 0 {
			return false
		}
		if math.IsNaN(level.Price) || math.IsNaN(level.Size) || math.IsInf(level.Price, 0) {
			return false
		}
	}
	return true
}

// Imbalance is the resting-size imbalance of the top of the book in [-1, 1]:
// positive when bids dominate, negative when asks do, zero for an empty book.
// It is a cheap order-flow gauge: heavy bid depth suggests support, heavy ask
// depth suggests supply.
func (s DepthSnapshot) Imbalance() float64 {
	var bid, ask float64
	for _, level := range s.Bids {
		bid += level.Size
	}
	for _, level := range s.Asks {
		ask += level.Size
	}
	if bid+ask == 0 {
		return 0
	}
	return (bid - ask) / (bid + ask)
}
