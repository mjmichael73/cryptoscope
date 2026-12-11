package gateway

import (
	"context"
	"encoding/json"
	"net/http"
	"sort"
	"strings"

	"github.com/redis/go-redis/v9"
)

const registeredMarketSymbolsKey = "cryptoscope:ingest:registered_symbols"

// MarketSymbolStore is the shared symbol set consumed by ingest-service.
type MarketSymbolStore interface {
	Add(ctx context.Context, symbol string) (bool, error)
	List(ctx context.Context) ([]string, error)
}

type redisMarketSymbolStore struct{ client *redis.Client }

func NewRedisMarketSymbolStore(client *redis.Client) MarketSymbolStore {
	return &redisMarketSymbolStore{client: client}
}

func (s *redisMarketSymbolStore) Add(ctx context.Context, symbol string) (bool, error) {
	count, err := s.client.SAdd(ctx, registeredMarketSymbolsKey, symbol).Result()
	return count > 0, err
}

func (s *redisMarketSymbolStore) List(ctx context.Context) ([]string, error) {
	symbols, err := s.client.SMembers(ctx, registeredMarketSymbolsKey).Result()
	if err != nil {
		return nil, err
	}
	for i := range symbols {
		symbols[i] = strings.ToUpper(strings.TrimSpace(symbols[i]))
	}
	sort.Strings(symbols)
	return symbols, nil
}

func (g *Gateway) listMarketSymbols(w http.ResponseWriter, r *http.Request) {
	if g.marketSymbols == nil {
		writeError(w, http.StatusServiceUnavailable, "market symbol registry is unavailable")
		return
	}
	symbols, err := g.marketSymbols.List(r.Context())
	if err != nil {
		g.logger.Error("list registered market symbols failed", "error", err)
		writeError(w, http.StatusServiceUnavailable, "market symbol registry is unavailable")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"symbols": symbols})
}

func (g *Gateway) addMarketSymbol(w http.ResponseWriter, r *http.Request) {
	if g.marketSymbols == nil {
		writeError(w, http.StatusServiceUnavailable, "market symbol registry is unavailable")
		return
	}
	var body struct {
		Symbol string `json:"symbol"`
	}
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096)).Decode(&body); err != nil {
		writeError(w, http.StatusBadRequest, "invalid market symbol request")
		return
	}
	symbol, ok := normalizeStreamSymbol(body.Symbol)
	if !ok {
		writeError(w, http.StatusBadRequest, "symbol must be 3-24 alphanumeric characters")
		return
	}
	added, err := g.marketSymbols.Add(r.Context(), symbol)
	if err != nil {
		g.logger.Error("register market symbol failed", "symbol", symbol, "error", err)
		writeError(w, http.StatusServiceUnavailable, "market symbol registry is unavailable")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"symbol": symbol, "added": added})
}
