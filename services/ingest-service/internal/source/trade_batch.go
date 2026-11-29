package source

import (
	"context"
	"sort"
	"sync"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// Trade is one exchange trade read from a WebSocket stream.
type Trade struct {
	// Symbol is the internal series symbol the trade is published under, which
	// for Coinbase is the quote the product was priced in (BTCUSD, not BTCUSD's
	// requested USDT symbol).
	Symbol string
	// Source is the provider name, for example "binance".
	Source string
	// Cursor is the provider trade identifier. A trade at or below the
	// persisted cursor was already folded into a candle and must be skipped.
	Cursor int64
	// CursorKey names the provider series the cursor belongs to: a Binance
	// symbol or a Coinbase product id. Trade ids are per series, so the cursor
	// store is keyed by it.
	CursorKey string
	// Price is the trade price and Size the base-asset quantity.
	Price float64
	Size  float64
	// Buy reports whether the taker was the buyer.
	Buy bool
	// TsMillis is the exchange trade time in Unix milliseconds.
	TsMillis int64
}

// TradeSink receives parsed trades from a long-lived stream.
type TradeSink func(Trade)

// TradeStreamer is a long-lived trade subscription. Run reconnects with backoff
// until the context is cancelled and must never block on one connection.
type TradeStreamer interface {
	Name() string
	Run(ctx context.Context, symbols []string, sink TradeSink) error
}

// tradeBucket accumulates the trades of one symbol and one second.
type tradeBucket struct {
	symbol     string
	source     string
	second     int64
	price      float64
	volume     float64
	buyVolume  float64
	count      int64
	lastMillis int64
	prints     printCollector
}

type bucketKey struct {
	symbol string
	second int64
}

// TradeBatcher folds streamed trades into at most one tick per symbol per
// second.
//
// The pipeline's dedupe key includes the second, so two ticks for the same
// symbol in one second would make it drop the second one and lose volume.
// Bucketing by second keeps an interval's volume intact while still publishing
// promptly; Close only emits buckets whose second has passed, so late trades of
// the current second still land in it.
type TradeBatcher struct {
	mu          sync.Mutex
	buckets     map[bucketKey]*tradeBucket
	minNotional float64
}

// NewTradeBatcher builds an empty batcher with large-print collection off.
func NewTradeBatcher() *TradeBatcher {
	return NewTradeBatcherWithThreshold(0)
}

// NewTradeBatcherWithThreshold builds a batcher that forwards individual trades
// at or above minNotional as large-print markers. A threshold of zero disables
// collection.
func NewTradeBatcherWithThreshold(minNotional float64) *TradeBatcher {
	return &TradeBatcher{
		buckets:     map[bucketKey]*tradeBucket{},
		minNotional: minNotional,
	}
}

// Add records one trade. Trades without a usable price, size, symbol, or
// timestamp are ignored rather than corrupting a candle.
func (b *TradeBatcher) Add(trade Trade) {
	if trade.Symbol == "" || trade.Source == "" || trade.Price <= 0 || trade.Size < 0 || trade.TsMillis <= 0 {
		return
	}
	second := trade.TsMillis / 1000
	key := bucketKey{symbol: trade.Symbol, second: second}

	b.mu.Lock()
	defer b.mu.Unlock()

	bucket := b.buckets[key]
	if bucket == nil {
		bucket = &tradeBucket{
			symbol: trade.Symbol,
			source: trade.Source,
			second: second,
			prints: newPrintCollector(b.minNotional),
		}
		b.buckets[key] = bucket
	}
	// The newest trade supplies the tick price, matching the REST sources.
	bucket.price = trade.Price
	bucket.volume += trade.Size
	if trade.Buy {
		bucket.buyVolume += trade.Size
	}
	bucket.count++
	bucket.prints.add(trade.Price, trade.Size, trade.Buy, trade.TsMillis)
	if trade.TsMillis > bucket.lastMillis {
		bucket.lastMillis = trade.TsMillis
	}
}

// Flush returns ticks for every bucket older than the second nowMillis falls
// in, leaving the current second open. nowMillis is the wall clock passed by
// the caller so tests can drive it.
func (b *TradeBatcher) Flush(nowMillis int64) []domain.Tick {
	cutoff := nowMillis / 1000
	return b.collect(func(second int64) bool { return second < cutoff })
}

// Drain returns every open bucket, including the current second. It is used on
// shutdown so the last partial second is not silently dropped.
func (b *TradeBatcher) Drain() []domain.Tick {
	return b.collect(func(int64) bool { return true })
}

func (b *TradeBatcher) collect(ready func(second int64) bool) []domain.Tick {
	b.mu.Lock()
	defer b.mu.Unlock()

	ticks := make([]domain.Tick, 0, len(b.buckets))
	for key, bucket := range b.buckets {
		if !ready(key.second) {
			continue
		}
		delete(b.buckets, key)
		buy := bucket.buyVolume
		if buy > bucket.volume {
			buy = bucket.volume
		}
		ticks = append(ticks, domain.Tick{
			Symbol:      bucket.symbol,
			Price:       bucket.price,
			Volume:      bucket.volume,
			BuyVolume:   buy,
			TradeCount:  bucket.count,
			Source:      bucket.source,
			TsMillis:    bucket.lastMillis,
			LargePrints: bucket.prints.result(),
		})
	}
	// Deterministic output keeps tests and logs readable.
	sort.Slice(ticks, func(i, j int) bool {
		if ticks[i].TsMillis != ticks[j].TsMillis {
			return ticks[i].TsMillis < ticks[j].TsMillis
		}
		return ticks[i].Symbol < ticks[j].Symbol
	})
	return ticks
}
