package source

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// Coinbase reads prices from the public Coinbase Exchange API.
//
// Coinbase trades USD pairs and uses a product id like BTC-USD, while our
// configured symbols are USDT pairs (BTCUSDT). We translate the requested
// symbol into the product id, but the tick keeps the quote it was actually
// priced in: a BTC-USD quote is published as BTCUSD so it never aggregates
// into the BTCUSDT candle series. Those are different quotes and mixing them
// silently corrupts open/high/low/close.
type Coinbase struct {
	baseURL string
	client  *http.Client
}

// NewCoinbase builds a Coinbase source pointing at the given base URL.
func NewCoinbase(baseURL string) *Coinbase {
	return &Coinbase{
		baseURL: baseURL,
		client:  &http.Client{Timeout: 10 * time.Second},
	}
}

// Name returns the provider name.
func (c *Coinbase) Name() string { return "coinbase" }

type coinbaseTicker struct {
	Price  string `json:"price"`
	Volume string `json:"volume"`
}

// Fetch queries the ticker endpoint for each symbol one product at a time.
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
		tick, err := c.fetchOne(ctx, product)
		if err != nil {
			// A single failed product should not fail the whole batch.
			result.Misses = append(result.Misses, SymbolMiss{Symbol: symbol, Reason: ReasonRequestFailed})
			continue
		}
		result.Ticks = append(result.Ticks, tick)
	}
	return result, nil
}

func (c *Coinbase) fetchOne(ctx context.Context, product string) (domain.Tick, error) {
	endpoint := fmt.Sprintf("%s/products/%s/ticker", c.baseURL, product)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return domain.Tick{}, err
	}
	req.Header.Set("User-Agent", "cryptoscope-ingest")

	resp, err := c.client.Do(req)
	if err != nil {
		return domain.Tick{}, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return domain.Tick{}, fmt.Errorf("coinbase status %d for %s", resp.StatusCode, product)
	}

	var ticker coinbaseTicker
	if err := json.NewDecoder(resp.Body).Decode(&ticker); err != nil {
		return domain.Tick{}, err
	}
	price, err := parseFloat(ticker.Price)
	if err != nil {
		return domain.Tick{}, err
	}
	volume, _ := parseFloat(ticker.Volume)

	return domain.Tick{
		Symbol:   productSymbol(product),
		Price:    price,
		Volume:   volume,
		Source:   "coinbase",
		TsMillis: time.Now().UnixMilli(),
	}, nil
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
