// Package domain holds the value types the stream processor works with.
package domain

// Message is one raw record read from Kafka. It carries the original bytes and
// the metadata needed to locate and replay the source record.
type Message struct {
	Topic     string
	Partition int
	Offset    int64
	Key       string
	Value     []byte
}

// DeadLetter is the record published when a consumed message cannot be
// processed. The payload keeps the original bytes encoded as base64 in JSON so
// the message can be inspected and replayed from the dead-letter topic.
type DeadLetter struct {
	SourceTopic string `json:"source_topic"`
	Partition   int    `json:"partition"`
	Offset      int64  `json:"offset"`
	Key         string `json:"key"`
	Error       string `json:"error"`
	Payload     []byte `json:"payload"`
	FailedAtMs  int64  `json:"failed_at_ms"`
}

// LargePrint is one trade that crossed the ingest notional threshold. It keeps
// the trade's own time and price, so a chart can mark the print itself rather
// than a bar aggregate.
type LargePrint struct {
	TsMillis int64   `json:"ts_millis"`
	Price    float64 `json:"price"`
	Size     float64 `json:"size"`
	// Buy reports whether the taker was the buyer.
	Buy bool `json:"buy"`
	// Notional is Price * Size in the quote currency.
	Notional float64 `json:"notional"`
}

// Tick mirrors the message produced by the ingest service. The processor only
// reads ticks, so this is a lean copy of the fields it needs.
type Tick struct {
	Symbol   string  `json:"symbol"`
	Price    float64 `json:"price"`
	Volume   float64 `json:"volume"`
	Source   string  `json:"source"`
	TsMillis int64   `json:"ts_millis"`
	// BuyVolume is the taker-buy part of Volume; TradeCount is how many trades
	// the tick represents (0 for older producers, which count as one tick).
	BuyVolume  float64 `json:"buy_volume"`
	TradeCount int64   `json:"trade_count"`
	// LargePrints carries the prints above the ingest threshold for this
	// observation. Older producers simply omit it.
	LargePrints []LargePrint `json:"large_prints,omitempty"`
}

// Candle is an aggregated open, high, low, close bar for one symbol over one
// interval bucket. It is the unit stored in ClickHouse and served to clients.
type Candle struct {
	Symbol     string  `json:"symbol"`
	Interval   string  `json:"interval"`
	OpenTimeMs int64   `json:"open_time_ms"`
	Open       float64 `json:"open"`
	High       float64 `json:"high"`
	Low        float64 `json:"low"`
	Close      float64 `json:"close"`
	Volume     float64 `json:"volume"`
	// BuyVolume is the taker-buy part of Volume; Volume-BuyVolume is taker sell.
	BuyVolume  float64 `json:"buy_volume"`
	TradeCount int64   `json:"trade_count"`
}

// CandleUpdatedEvent is the domain event published to Kafka when a candle
// closes. The wire format must match cryptoscope_shared.events.DomainEvent
// so the Python alert-service can deserialize it.
type CandleUpdatedEvent struct {
	EventType   string `json:"event_type"`
	AggregateID string `json:"aggregate_id"`
	TenantID    string `json:"tenant_id"`
	Data        Candle `json:"data"`
	Timestamp   int64  `json:"timestamp"`
}

// DepthLevel is one price level of an order-book snapshot.
type DepthLevel struct {
	Price float64 `json:"price"`
	Size  float64 `json:"size"`
}

// DepthSnapshot mirrors the order-book record produced by the ingest service.
// It is a complete top-of-book observation, not a delta.
type DepthSnapshot struct {
	Symbol   string       `json:"symbol"`
	Source   string       `json:"source"`
	TsMillis int64        `json:"ts_millis"`
	Bids     []DepthLevel `json:"bids"`
	Asks     []DepthLevel `json:"asks"`
}

// Liquidation mirrors the forced-order record produced by the ingest service.
// Side names the liquidated position: a long was sold out, a short was bought
// back.
type Liquidation struct {
	Symbol   string  `json:"symbol"`
	Source   string  `json:"source"`
	Side     string  `json:"side"`
	Price    float64 `json:"price"`
	Size     float64 `json:"size"`
	TsMillis int64   `json:"ts_millis"`
}

// LiquidationUpdatedEvent is the domain event published to Kafka when a
// forced order is persisted, so the alert service can evaluate liquidation
// comparators. The wire format must match cryptoscope_shared.events.DomainEvent
// so the Python alert-service can deserialize it.
type LiquidationUpdatedEvent struct {
	EventType   string      `json:"event_type"`
	AggregateID string      `json:"aggregate_id"`
	TenantID    string      `json:"tenant_id"`
	Data        Liquidation `json:"data"`
	Timestamp   int64       `json:"timestamp"`
}

// DepthImbalance is the scalar summary of one depth snapshot published to the
// domain-events topic: the resting-size imbalance in [-1, 1], positive when
// bids dominate, with each side's total size.
type DepthImbalance struct {
	Symbol    string  `json:"symbol"`
	TsMillis  int64   `json:"ts_millis"`
	Imbalance float64 `json:"imbalance"`
	BidSize   float64 `json:"bid_size"`
	AskSize   float64 `json:"ask_size"`
}

// DepthUpdatedEvent is the domain event published to Kafka when a depth
// snapshot is persisted, so the alert service can evaluate book-imbalance
// comparators. The wire format must match cryptoscope_shared.events.DomainEvent
// so the Python alert-service can deserialize it.
type DepthUpdatedEvent struct {
	EventType   string         `json:"event_type"`
	AggregateID string         `json:"aggregate_id"`
	TenantID    string         `json:"tenant_id"`
	Data        DepthImbalance `json:"data"`
	Timestamp   int64          `json:"timestamp"`
}

// LargePrintEventData is one stored print announced on the domain-events
// topic: the print itself plus the symbol it belongs to.
type LargePrintEventData struct {
	Symbol   string  `json:"symbol"`
	TsMillis int64   `json:"ts_millis"`
	Price    float64 `json:"price"`
	Size     float64 `json:"size"`
	Buy      bool    `json:"buy"`
	Notional float64 `json:"notional"`
}

// LargePrintUpdatedEvent is the domain event published to Kafka when a large
// print is persisted, so the alert service can evaluate large-print
// comparators. The wire format must match cryptoscope_shared.events.DomainEvent
// so the Python alert-service can deserialize it.
type LargePrintUpdatedEvent struct {
	EventType   string              `json:"event_type"`
	AggregateID string              `json:"aggregate_id"`
	TenantID    string              `json:"tenant_id"`
	Data        LargePrintEventData `json:"data"`
	Timestamp   int64               `json:"timestamp"`
}
