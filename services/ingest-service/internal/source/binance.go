package source

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// Binance reads spot prices from the public Binance REST API.
type Binance struct {
	baseURL string
	client  *http.Client
}

// NewBinance builds a Binance source pointing at the given base URL.
func NewBinance(baseURL string) *Binance {
	return &Binance{
		baseURL: baseURL,
		client:  &http.Client{Timeout: 10 * time.Second},
	}
}

// Name returns the provider name.
func (b *Binance) Name() string { return "binance" }

type binanceTicker struct {
	Symbol string `json:"symbol"`
	Price  string `json:"price"`
}

// Fetch pulls the current price for each symbol. Binance uses symbols like
// BTCUSDT with no separator, which matches our internal symbol format.
//
// A successful response can still be missing requested symbols, so the result
// reports those misses instead of returning a silently short batch.
func (b *Binance) Fetch(ctx context.Context, symbols []string) (FetchResult, error) {
	endpoint := b.baseURL + "/api/v3/ticker/price"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return FetchResult{}, err
	}

	resp, err := b.client.Do(req)
	if err != nil {
		return FetchResult{}, fmt.Errorf("binance fetch: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return FetchResult{}, fmt.Errorf("binance returned status %d", resp.StatusCode)
	}

	var tickers []binanceTicker
	if err := json.NewDecoder(resp.Body).Decode(&tickers); err != nil {
		return FetchResult{}, fmt.Errorf("binance decode: %w", err)
	}

	wanted := make(map[string]struct{}, len(symbols))
	for _, s := range symbols {
		wanted[s] = struct{}{}
	}

	now := time.Now().UnixMilli()
	prices := make(map[string]float64, len(symbols))
	unparsable := make(map[string]struct{})
	for _, t := range tickers {
		if _, ok := wanted[t.Symbol]; !ok {
			continue
		}
		price, perr := parseFloat(t.Price)
		if perr != nil {
			unparsable[t.Symbol] = struct{}{}
			continue
		}
		prices[t.Symbol] = price
	}

	result := FetchResult{Ticks: make([]domain.Tick, 0, len(prices))}
	seen := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		if _, ok := seen[symbol]; ok {
			continue
		}
		seen[symbol] = struct{}{}

		if price, ok := prices[symbol]; ok {
			result.Ticks = append(result.Ticks, domain.Tick{
				Symbol:   symbol,
				Price:    price,
				Source:   b.Name(),
				TsMillis: now,
			})
			continue
		}
		if _, ok := unparsable[symbol]; ok {
			result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonUnparsablePrice})
			continue
		}
		result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonNotListed})
	}
	return result, nil
}
