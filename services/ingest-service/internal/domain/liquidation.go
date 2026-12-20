package domain

// Liquidation is one forced order from a derivatives venue: a position that
// was closed by the exchange because it fell below maintenance margin.
//
// Side names the liquidated position, not the order: a liquidated long is
// closed by an exchange sell, a liquidated short by an exchange buy.
type Liquidation struct {
	Symbol string `json:"symbol"`
	Source string `json:"source"`
	// Side is "long" or "short".
	Side     string  `json:"side"`
	Price    float64 `json:"price"`
	Size     float64 `json:"size"`
	TsMillis int64   `json:"ts_millis"`
}

// Valid reports whether the record carries everything a consumer needs. A
// liquidation without a side, price, or size cannot be placed or aggregated.
func (l Liquidation) Valid() bool {
	if l.Symbol == "" || l.Source == "" || l.TsMillis <= 0 {
		return false
	}
	if l.Price <= 0 || l.Size <= 0 {
		return false
	}
	return l.Side == "long" || l.Side == "short"
}
