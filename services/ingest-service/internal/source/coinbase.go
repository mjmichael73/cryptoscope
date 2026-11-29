package source

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// coinbaseTradePageSize is the largest page /products/{id}/trades returns.
const coinbaseTradePageSize = 1000

// Coinbase reads recent trades from the public Coinbase Exchange API.
//
// Coinbase trades USD pairs and uses a product id like BTC-USD, while our
// configured symbols are USDT pairs (BTCUSDT). We translate the requested
// symbol into the product id, but the tick keeps the quote it was actually
// priced in: a BTC-USD quote is published as BTCUSD so it never aggregates into
// the BTCUSDT candle series.
//
// Volume comes from trades, not from the ticker's rolling 24-hour volume: the
// aggregator adds each tick's volume to the current candle, so a rolling figure
// would inflate the bar. The highest trade id seen per product is kept in
// memory; a fresh process seeds it from the newest page and starts counting
// after it.
type Coinbase struct {
	baseURL string
	client  *http.Client
	cursors map[string]int64
	seeded  map[string]bool
	store   cursor.Store
	// largePrintNotional is the minimum trade notional in the quote currency
	// that is forwarded as a chart marker. Zero disables collection.
	largePrintNotional float64
}

// NewCoinbase builds a Coinbase source with in-memory cursors only.
func NewCoinbase(baseURL string) *Coinbase {
	return NewCoinbaseWithCursors(baseURL, nil)
}

// NewCoinbaseWithCursors builds a Coinbase source that resumes from the last
// persisted trade id per product. The store is keyed by Coinbase product id
// (for example BTC-USD), because trade ids are per product. A nil store keeps
// the previous in-memory behavior.
func NewCoinbaseWithCursors(baseURL string, store cursor.Store) *Coinbase {
	return &Coinbase{
		baseURL: baseURL,
		client:  &http.Client{Timeout: 10 * time.Second},
		cursors: map[string]int64{},
		seeded:  map[string]bool{},
		store:   store,
	}
}

// SetLargePrintNotional configures the notional threshold for forwarding
// individual trades as large-print markers.
func (c *Coinbase) SetLargePrintNotional(notional float64) {
	c.largePrintNotional = notional
}

// Name returns the provider name.
func (c *Coinbase) Name() string { return "coinbase" }

type coinbaseTrade struct {
	TradeID int64  `json:"trade_id"`
	Price   string `json:"price"`
	Size    string `json:"size"`
	Side    string `json:"side"`
	Time    string `json:"time"`
}

// Fetch queries recent trades for each requested symbol one product at a time.
// The returned tick is labelled with the product's own symbol (BTCUSD for
// BTC-USD), not the requested USDT symbol.
//
// A single failed product must not fail the whole batch, so per-symbol
// failures are returned as misses rather than dropped silently.
func (c *Coinbase) Fetch(ctx context.Context, symbols []string) (FetchResult, error) {
	result := FetchResult{Ticks: make([]domain.Tick, 0, len(symbols))}
	seen := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		if _, ok := seen[symbol]; ok {
			continue
		}
		seen[symbol] = struct{}{}

		product := toProduct(symbol)
		if product == "" {
			result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonUnsupportedSymbol})
			continue
		}
		tick, miss, gaps, ok, err := c.fetchProduct(ctx, product, &result)
		if err != nil {
			// A single failed product should not fail the whole batch.
			result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonRequestFailed})
			continue
		}
		if miss != nil {
			result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: *miss})
			continue
		}
		if gaps > 0 {
			result.TradeGaps = append(result.TradeGaps, SymbolGap{Symbol: symbol, MissedTrades: gaps})
		}
		if ok {
			result.Ticks = append(result.Ticks, tick)
		}
	}
	return result, nil
}

// fetchProduct reads the newest trade page and folds trades newer than the
// cursor into one tick. The first poll only seeds the cursor.
func (c *Coinbase) fetchProduct(
	ctx context.Context, product string, result *FetchResult,
) (domain.Tick, *string, int64, bool, error) {
	trades, err := c.fetchTrades(ctx, product)
	if err != nil {
		return domain.Tick{}, nil, 0, false, err
	}

	var newest int64
	for _, trade := range trades {
		if trade.TradeID > newest {
			newest = trade.TradeID
		}
	}

	current, seeded := c.cursors[product]
	if !seeded {
		if value, ok := c.resumeCursor(ctx, product, result); ok {
			current = value
			seeded = true
		}
	}
	if !seeded {
		// An empty page is not evidence of a complete history: stay unseeded
		// so the next non-empty page seeds the cursor instead of replaying
		// every visible trade from id 0.
		if len(trades) == 0 {
			return domain.Tick{}, nil, 0, false, nil
		}
		// Seed from the newest trade so trades already counted by a previous
		// process are not counted twice.
		c.cursors[product] = newest
		c.seeded[product] = true
		c.saveCursor(ctx, product, newest, result)
		return domain.Tick{}, nil, 0, false, nil
	}

	var (
		price, volume, buy float64
		newestNew          int64
		count, newTrades   int64
		lastTime           time.Time
	)
	prints := newPrintCollector(c.largePrintNotional)
	for _, trade := range trades {
		if trade.TradeID <= current {
			continue
		}
		newTrades++
		size, sizeErr := parseFloat(trade.Size)
		if sizeErr != nil || size < 0 {
			continue
		}
		p, priceErr := parseFloat(trade.Price)
		if priceErr != nil || p <= 0 {
			continue
		}
		// The page is newest first; keep the newest trade's price as the tick.
		if trade.TradeID > newestNew {
			newestNew = trade.TradeID
			price = p
		}
		volume += size
		// Coinbase reports the maker order side, not the taker side: a maker
		// sell means the taker bought. Treating "buy" as a taker buy would
		// invert the taker split and every volume-delta indicator built on it.
		takerBought := strings.EqualFold(trade.Side, "sell")
		if takerBought {
			buy += size
		}
		var tradeMs int64
		if ts, timeErr := time.Parse(time.RFC3339Nano, trade.Time); timeErr == nil {
			tradeMs = ts.UnixMilli()
			if ts.After(lastTime) {
				lastTime = ts
			}
		}
		prints.add(p, size, takerBought, tradeMs)
		count++
	}

	var gap int64
	if len(trades) == coinbaseTradePageSize && newest > 0 {
		oldest := trades[len(trades)-1].TradeID
		if oldest > current+1 {
			// More trades arrived than one page can show; advance past them and
			// report the gap instead of silently under-counting.
			gap = oldest - current - 1
		}
	}
	// Keep the cursor monotonic. A lagging response whose newest id is below
	// the cursor must not move it backwards, or the next poll would re-count
	// trades that were already folded into an earlier tick.
	if newest > c.cursors[product] {
		c.cursors[product] = newest
		c.saveCursor(ctx, product, newest, result)
	}

	if newTrades == 0 {
		return domain.Tick{}, nil, gap, false, nil
	}
	if count == 0 {
		reason := ReasonUnparsablePrice
		return domain.Tick{}, &reason, gap, false, nil
	}
	tick, ok := buildCoinbaseTick(product, price, volume, buy, lastTime, count, true)
	tick.LargePrints = prints.result()
	return tick, nil, gap, ok, nil
}

func buildCoinbaseTick(
	product string, price, volume, buy float64, lastTime time.Time, count int64, ok bool,
) (domain.Tick, bool) {
	if !ok {
		return domain.Tick{}, false
	}
	ts := lastTime.UnixMilli()
	if ts <= 0 {
		ts = time.Now().UnixMilli()
	}
	if buy > volume {
		buy = volume
	}
	return domain.Tick{
		Symbol:     productSymbol(product),
		Price:      price,
		Volume:     volume,
		BuyVolume:  buy,
		TradeCount: count,
		Source:     "coinbase",
		TsMillis:   ts,
	}, true
}

func (c *Coinbase) fetchTrades(ctx context.Context, product string) ([]coinbaseTrade, error) {
	endpoint := fmt.Sprintf(
		"%s/products/%s/trades?limit=%d", c.baseURL, product, coinbaseTradePageSize,
	)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "cryptoscope-ingest")

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("coinbase status %d for %s", resp.StatusCode, product)
	}

	var trades []coinbaseTrade
	if err := json.NewDecoder(resp.Body).Decode(&trades); err != nil {
		return nil, err
	}
	return trades, nil
}

// resumeCursor restores a persisted cursor for one product. It reports whether
// a usable cursor was found; a store failure is a warning and falls back to
// seeding from the newest trade.
func (c *Coinbase) resumeCursor(ctx context.Context, product string, result *FetchResult) (int64, bool) {
	if c.store == nil {
		return 0, false
	}
	value, ok, err := c.store.Load(ctx, c.Name(), product)
	if err != nil {
		result.Warnings = append(result.Warnings, err.Error())
		return 0, false
	}
	if !ok {
		return 0, false
	}
	c.cursors[product] = value
	c.seeded[product] = true
	return value, true
}

// saveCursor persists a counted cursor. A failure is recorded as a warning and
// never fails the poll: the ticks read in this pass are still published.
func (c *Coinbase) saveCursor(ctx context.Context, product string, value int64, result *FetchResult) {
	if c.store == nil || value <= 0 {
		return
	}
	if err := c.store.Save(ctx, c.Name(), product, value); err != nil {
		result.Warnings = append(result.Warnings, err.Error())
	}
}

// productSymbol converts a Coinbase product id into the internal symbol for the
// quote it was priced in: BTC-USD becomes BTCUSD. It deliberately does not
// return the requested USDT symbol.
func productSymbol(product string) string {
	return strings.ReplaceAll(strings.ToUpper(product), "-", "")
}

// toProduct converts an internal symbol like BTCUSDT into a Coinbase product id
// like BTC-USD. Coinbase quotes in USD rather than USDT, so we map the quote.
func toProduct(symbol string) string {
	switch {
	case strings.HasSuffix(symbol, "USDT"):
		base := strings.TrimSuffix(symbol, "USDT")
		return base + "-USD"
	case strings.HasSuffix(symbol, "USD"):
		base := strings.TrimSuffix(symbol, "USD")
		return base + "-USD"
	default:
		return ""
	}
}
