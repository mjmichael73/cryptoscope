package source

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// maxTradePages bounds how many aggregate-trade pages one poll may read. A
// remaining page is not lost: the cursor stops at the last trade read, so the
// next poll continues from there.
const maxTradePages = 5

// binanceTradePageSize is the largest page /api/v3/aggTrades returns.
const binanceTradePageSize = 1000

// Binance reads recent aggregate trades from the public Binance REST API.
//
// Prices are polled through /api/v3/aggTrades rather than /api/v3/ticker/price
// because the ticker carries no interval volume. Each poll folds the trades
// that appeared since the previous poll into one tick, which keeps the
// per-second dedupe key meaningful and lets the aggregator add true interval
// volume instead of a rolling 24-hour figure.
//
// The last aggregate trade id per symbol is kept in memory. A fresh process
// seeds the cursor from the newest trade and starts counting after it, so it
// never re-counts trades that already produced candles; trades that occur while
// the process is down are not backfilled.
type Binance struct {
	baseURL string
	client  *http.Client
	cursors map[string]int64
	seeded  map[string]bool
	store   cursor.Store
	// largePrintNotional is the minimum trade notional in the quote currency
	// that is forwarded as a chart marker. Zero disables collection.
	largePrintNotional float64
}

// NewBinance builds a Binance source with in-memory cursors only.
func NewBinance(baseURL string) *Binance {
	return NewBinanceWithCursors(baseURL, nil)
}

// NewBinanceWithCursors builds a Binance source that resumes from the last
// persisted aggregate-trade id per symbol, so a restart continues where the
// previous process stopped instead of re-seeding from the newest trade. A nil
// store keeps the previous in-memory behavior.
func NewBinanceWithCursors(baseURL string, store cursor.Store) *Binance {
	return &Binance{
		baseURL: baseURL,
		client:  &http.Client{Timeout: 10 * time.Second},
		cursors: map[string]int64{},
		seeded:  map[string]bool{},
		store:   store,
	}
}

// SetLargePrintNotional configures the notional threshold for forwarding
// individual trades as large-print markers.
func (b *Binance) SetLargePrintNotional(notional float64) {
	b.largePrintNotional = notional
}

// Name returns the provider name.
func (b *Binance) Name() string { return "binance" }

type binanceAggTrade struct {
	ID           int64  `json:"a"`
	Price        string `json:"p"`
	Qty          string `json:"q"`
	Time         int64  `json:"T"`
	BuyerIsMaker bool   `json:"m"`
	// Ignore is Binance's "M" flag. It is modelled explicitly because Go's
	// JSON decoder falls back to case-insensitive matching: without this
	// field the later "M" key overwrote BuyerIsMaker, so every Binance trade
	// decoded as a taker sell and buy_volume stayed zero.
	Ignore bool `json:"M"`
}

// Fetch reads new aggregate trades for each requested symbol and folds them
// into one tick per symbol. A symbol with no new trades produces no tick, which
// is a healthy outcome rather than a miss.
func (b *Binance) Fetch(ctx context.Context, symbols []string) (FetchResult, error) {
	result := FetchResult{Ticks: make([]domain.Tick, 0, len(symbols))}
	seen := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		if _, ok := seen[symbol]; ok {
			continue
		}
		seen[symbol] = struct{}{}

		if err := b.fetchSymbol(ctx, symbol, &result); err != nil {
			return FetchResult{}, err
		}
	}
	return result, nil
}

// fetchSymbol reads new trades for one symbol into result: it adds a tick, a
// miss, or neither (no new trades).
func (b *Binance) fetchSymbol(ctx context.Context, symbol string, result *FetchResult) error {
	if !b.seeded[symbol] {
		if !b.resumeCursor(ctx, symbol, result) {
			// A fresh series seeds from the newest trade only; older trades
			// already belong to candles produced before this cursor existed.
			trades, notListed, err := b.fetchPage(ctx, symbol, 0, 1)
			if err != nil {
				return err
			}
			if notListed {
				result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonNotListed})
				return nil
			}
			if len(trades) > 0 {
				b.seeded[symbol] = true
				b.cursors[symbol] = trades[len(trades)-1].ID
				b.saveCursor(ctx, symbol, b.cursors[symbol], result)
			}
			return nil
		}
	}

	next := b.cursors[symbol] + 1
	var all []binanceAggTrade
	for page := 0; page < maxTradePages; page++ {
		trades, notListed, err := b.fetchPage(ctx, symbol, next, binanceTradePageSize)
		if err != nil {
			return err
		}
		if notListed {
			result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonNotListed})
			return nil
		}
		all = append(all, trades...)
		if len(trades) < binanceTradePageSize {
			break
		}
		next = trades[len(trades)-1].ID + 1
	}

	tick, parsed := aggregateBinanceTrades(symbol, all, b.largePrintNotional)
	if len(all) > 0 {
		// Advance past trades that cannot be parsed too, or one bad trade would
		// block the cursor and retry forever.
		b.cursors[symbol] = all[len(all)-1].ID
		b.saveCursor(ctx, symbol, b.cursors[symbol], result)
	}
	if !parsed && len(all) > 0 {
		result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonUnparsablePrice})
		return nil
	}
	if parsed {
		result.Ticks = append(result.Ticks, tick)
	}
	return nil
}

// resumeCursor restores a persisted cursor for one symbol. It reports whether a
// usable cursor was found; a store failure is a warning and falls back to
// seeding from the provider's newest trade.
func (b *Binance) resumeCursor(ctx context.Context, symbol string, result *FetchResult) bool {
	if b.store == nil {
		return false
	}
	value, ok, err := b.store.Load(ctx, b.Name(), symbol)
	if err != nil {
		result.Warnings = append(result.Warnings, err.Error())
		return false
	}
	if !ok {
		return false
	}
	b.seeded[symbol] = true
	b.cursors[symbol] = value
	return true
}

// saveCursor persists a counted cursor. A failure is recorded as a warning and
// never fails the poll: the ticks read in this pass are still published.
func (b *Binance) saveCursor(ctx context.Context, symbol string, value int64, result *FetchResult) {
	if b.store == nil || value <= 0 {
		return
	}
	if err := b.store.Save(ctx, b.Name(), symbol, value); err != nil {
		result.Warnings = append(result.Warnings, err.Error())
	}
}

// fetchPage reads one aggregate-trade page. fromID of 0 omits the cursor, which
// asks Binance for the newest trades in the requested page size.
func (b *Binance) fetchPage(
	ctx context.Context, symbol string, fromID int64, limit int,
) ([]binanceAggTrade, bool, error) {
	params := url.Values{}
	params.Set("symbol", symbol)
	params.Set("limit", strconv.Itoa(limit))
	if fromID > 0 {
		params.Set("fromId", strconv.FormatInt(fromID, 10))
	}
	endpoint := b.baseURL + "/api/v3/aggTrades?" + params.Encode()

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, false, err
	}
	resp, err := b.client.Do(req)
	if err != nil {
		return nil, false, fmt.Errorf("binance fetch: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusBadRequest {
		// Binance answers an unknown symbol with 400 and an error body.
		return nil, true, nil
	}
	if resp.StatusCode != http.StatusOK {
		return nil, false, fmt.Errorf("binance returned status %d", resp.StatusCode)
	}

	var trades []binanceAggTrade
	if err := json.NewDecoder(resp.Body).Decode(&trades); err != nil {
		return nil, false, fmt.Errorf("binance decode: %w", err)
	}
	return trades, false, nil
}

// aggregateBinanceTrades folds a set of aggregate trades into one tick. Taker
// buy volume is the quantity of trades where the buyer was not the maker, so
// the remaining volume is taker sell volume.
func aggregateBinanceTrades(
	symbol string, trades []binanceAggTrade, minNotional float64,
) (domain.Tick, bool) {
	var (
		price, volume, buyVolume float64
		lastTs                   int64
		count                    int64
	)
	prints := newPrintCollector(minNotional)
	for _, trade := range trades {
		qty, err := parseFloat(trade.Qty)
		if err != nil || qty < 0 {
			continue
		}
		p, err := parseFloat(trade.Price)
		if err != nil || p <= 0 {
			continue
		}
		price = p
		volume += qty
		takerBought := !trade.BuyerIsMaker
		if takerBought {
			buyVolume += qty
		}
		if trade.Time > 0 {
			lastTs = trade.Time
		}
		prints.add(p, qty, takerBought, trade.Time)
		count++
	}
	if count == 0 {
		return domain.Tick{}, false
	}
	if lastTs == 0 {
		lastTs = time.Now().UnixMilli()
	}
	if buyVolume > volume {
		buyVolume = volume
	}
	return domain.Tick{
		Symbol:      symbol,
		Price:       price,
		Volume:      volume,
		BuyVolume:   buyVolume,
		TradeCount:  count,
		Source:      "binance",
		TsMillis:    lastTs,
		LargePrints: prints.result(),
	}, true
}
