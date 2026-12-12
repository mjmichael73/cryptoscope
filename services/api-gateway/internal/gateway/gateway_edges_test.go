package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/http/httputil"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"

	"github.com/mojimich2015/cryptoscope/libs/go/ratelimit"
	cryptov1 "github.com/mojimich2015/cryptoscope/proto/cryptoscope/v1"
)

func TestNonil(t *testing.T) {
	if got := nonil([]string(nil)); got == nil || len(got) != 0 {
		t.Fatalf("expected an empty non-nil slice, got %#v", got)
	}
	if got := nonil([]string{"a"}); len(got) != 1 || got[0] != "a" {
		t.Fatalf("unexpected slice: %v", got)
	}
}

func TestCandleAndIndicatorResponses(t *testing.T) {
	candles := candleResponses([]*cryptov1.Candle{{
		OpenTime: 1, Open: 2, High: 3, Low: 4, Close: 5, Volume: 6, BuyVolume: 7,
	}})
	if len(candles) != 1 || candles[0].OpenTimeMs != 1 || candles[0].BuyVolume != 7 {
		t.Fatalf("unexpected candles: %v", candles)
	}

	points := indicatorResponses([]*cryptov1.IndicatorPoint{{Time: 8, Value: 9}})
	if len(points) != 1 || points[0].TimeMs != 8 || points[0].Value != 9 {
		t.Fatalf("unexpected points: %v", points)
	}
}

func TestListSymbols(t *testing.T) {
	gw := &Gateway{query: &fakeQueryService{}, logger: newSlog(&strings.Builder{})}
	w := httptest.NewRecorder()

	gw.listSymbols(w, httptest.NewRequest(http.MethodGet, "/v1/symbols", nil))

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var body struct {
		Symbols []string `json:"symbols"`
	}
	if err := json.NewDecoder(w.Body).Decode(&body); err != nil {
		t.Fatal(err)
	}
	if body.Symbols == nil {
		t.Fatal("expected an empty array, not null")
	}
}

func TestListSymbolsMapsQueryErrors(t *testing.T) {
	gw := &Gateway{
		query:  &fakeQueryService{err: errors.New("down")},
		logger: newSlog(&strings.Builder{}),
	}
	w := httptest.NewRecorder()

	gw.listSymbols(w, httptest.NewRequest(http.MethodGet, "/v1/symbols", nil))

	if w.Code != http.StatusInternalServerError {
		t.Fatalf("expected 500, got %d", w.Code)
	}
}

func TestGetIndicatorValidation(t *testing.T) {
	gw := newTestGateway()
	for name, target := range map[string]string{
		"missing symbol": "/v1/indicators?type=sma",
		"missing type":   "/v1/indicators?symbol=BTCUSDT",
	} {
		w := httptest.NewRecorder()
		gw.getIndicator(w, httptest.NewRequest(http.MethodGet, target, nil))
		if w.Code != http.StatusBadRequest {
			t.Fatalf("%s: expected 400, got %d", name, w.Code)
		}
	}

	gw.query = &fakeQueryService{}
	w := httptest.NewRecorder()
	gw.getIndicator(w, httptest.NewRequest(http.MethodGet, "/v1/indicators?symbol=BTCUSDT&type=sma", nil))
	if w.Code != http.StatusOK {
		t.Fatalf("expected the default interval to be accepted, got %d", w.Code)
	}
}

func TestBackfillErrorMessage(t *testing.T) {
	tests := []struct {
		body string
		want string
	}{
		{`{"detail":"bad range"}`, "bad range"},
		{`{"error":"rejected"}`, "rejected"},
		{`{"detail":"","error":"rejected"}`, "rejected"},
		{`{}`, "alert service rejected the backfill"},
		{`not-json`, "alert service rejected the backfill"},
	}
	for _, tc := range tests {
		if got := backfillErrorMessage([]byte(tc.body)); got != tc.want {
			t.Errorf("backfillErrorMessage(%q) = %q, want %q", tc.body, got, tc.want)
		}
	}
}

func TestProxyToAlertHealthRewritesThePathAndAuth(t *testing.T) {
	var gotPath, gotAuth string
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotPath = r.URL.Path
		gotAuth = r.Header.Get(InternalAuthHeader)
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()
	target, err := url.Parse(backend.URL)
	if err != nil {
		t.Fatal(err)
	}
	gw := &Gateway{
		alert:        httputil.NewSingleHostReverseProxy(target),
		internalAuth: "token",
		logger:       newSlog(&strings.Builder{}),
	}
	req := httptest.NewRequest(http.MethodGet, "/v1/alert/healthz", nil)
	req.Header.Set(InternalAuthHeader, "spoofed")

	gw.proxyToAlertHealth(httptest.NewRecorder(), req)

	if gotPath != "/healthz" {
		t.Fatalf("expected /healthz, got %q", gotPath)
	}
	if gotAuth != "token" {
		t.Fatalf("expected the gateway token, got %q", gotAuth)
	}
}

func TestAddInternalAuthDropsSpoofedHeaderWhenUnset(t *testing.T) {
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set(InternalAuthHeader, "spoofed")
	gw := &Gateway{}

	gw.addInternalAuth(req)

	if got := req.Header.Get(InternalAuthHeader); got != "" {
		t.Fatalf("expected the header to be dropped, got %q", got)
	}
}

type fakeMarketSymbols struct {
	symbols []string
	added   []string
	addErr  error
	listErr error
}

func (f *fakeMarketSymbols) Add(ctx context.Context, symbol string) (bool, error) {
	if f.addErr != nil {
		return false, f.addErr
	}
	f.added = append(f.added, symbol)
	return true, nil
}

func (f *fakeMarketSymbols) List(ctx context.Context) ([]string, error) {
	if f.listErr != nil {
		return nil, f.listErr
	}
	return f.symbols, nil
}

func TestListMarketSymbols(t *testing.T) {
	gw := &Gateway{
		marketSymbols: &fakeMarketSymbols{symbols: []string{"BTCUSDT"}},
		logger:        newSlog(&strings.Builder{}),
	}
	w := httptest.NewRecorder()

	gw.listMarketSymbols(w, httptest.NewRequest(http.MethodGet, "/v1/market-symbols", nil))

	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "BTCUSDT") {
		t.Fatalf("unexpected response: %d %s", w.Code, w.Body.String())
	}
}

func TestListMarketSymbolsUnavailable(t *testing.T) {
	for name, gw := range map[string]*Gateway{
		"no registry": {logger: newSlog(&strings.Builder{})},
		"store error": {
			marketSymbols: &fakeMarketSymbols{listErr: errors.New("down")},
			logger:        newSlog(&strings.Builder{}),
		},
	} {
		w := httptest.NewRecorder()
		gw.listMarketSymbols(w, httptest.NewRequest(http.MethodGet, "/v1/market-symbols", nil))
		if w.Code != http.StatusServiceUnavailable {
			t.Fatalf("%s: expected 503, got %d", name, w.Code)
		}
	}
}

func TestAddMarketSymbol(t *testing.T) {
	store := &fakeMarketSymbols{}
	gw := &Gateway{marketSymbols: store, logger: newSlog(&strings.Builder{})}
	post := func(body string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		gw.addMarketSymbol(
			w,
			httptest.NewRequest(http.MethodPost, "/v1/market-symbols", strings.NewReader(body)),
		)
		return w
	}

	if w := post(`not-json`); w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid json, got %d", w.Code)
	}
	if w := post(`{"symbol":"a"}`); w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for a short symbol, got %d", w.Code)
	}
	if w := post(`{"symbol":"btcusdt"}`); w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	if len(store.added) != 1 || store.added[0] != "BTCUSDT" {
		t.Fatalf("expected the normalized symbol to be added, got %v", store.added)
	}

	store.addErr = errors.New("down")
	if w := post(`{"symbol":"ethusdt"}`); w.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 on a store error, got %d", w.Code)
	}

	gw.marketSymbols = nil
	if w := post(`{"symbol":"ethusdt"}`); w.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 without a registry, got %d", w.Code)
	}
}

func TestCreateStreamToken(t *testing.T) {
	gw := newTestGateway()
	cases := []struct {
		name       string
		target     string
		tenant     string
		wantStatus int
	}{
		{"missing tenant", "/v1/stream/token?symbols=BTCUSDT", "", http.StatusUnauthorized},
		{"missing symbols", "/v1/stream/token", "tenant-1", http.StatusBadRequest},
		{"bad symbol", "/v1/stream/token?symbols=bt", "tenant-1", http.StatusBadRequest},
		{"bad interval", "/v1/stream/token?symbols=BTCUSDT&interval=7m", "tenant-1", http.StatusBadRequest},
		{"issued", "/v1/stream/token?symbols=BTCUSDT", "tenant-1", http.StatusOK},
	}
	for _, tc := range cases {
		req := httptest.NewRequest(http.MethodPost, tc.target, nil)
		if tc.tenant != "" {
			req.Header.Set("X-Tenant-Id", tc.tenant)
		}
		w := httptest.NewRecorder()
		gw.createStreamToken(w, req)
		if w.Code != tc.wantStatus {
			t.Errorf("%s: expected %d, got %d (%s)", tc.name, tc.wantStatus, w.Code, w.Body.String())
		}
	}
}

// --- Redis-backed pieces ------------------------------------------------------

func redisClient(t *testing.T) *redis.Client {
	t.Helper()
	addr := os.Getenv("REDIS_ADDR")
	if addr == "" {
		t.Skip("REDIS_ADDR is not set; run through make test-gateway")
	}
	client := redis.NewClient(&redis.Options{Addr: addr})
	t.Cleanup(func() { _ = client.Close() })
	return client
}

func TestRedisMarketSymbolStore(t *testing.T) {
	client := redisClient(t)
	ctx := context.Background()
	_ = client.Del(ctx, registeredMarketSymbolsKey).Err()
	t.Cleanup(func() { _ = client.Del(context.Background(), registeredMarketSymbolsKey).Err() })
	store := NewRedisMarketSymbolStore(client)

	added, err := store.Add(ctx, "BTCUSDT")
	if err != nil || !added {
		t.Fatalf("expected the first add to report added (%v, %v)", added, err)
	}
	added, err = store.Add(ctx, "BTCUSDT")
	if err != nil || added {
		t.Fatalf("expected the duplicate to report not added (%v, %v)", added, err)
	}
	if _, err := client.SAdd(ctx, registeredMarketSymbolsKey, " ethusdt ").Result(); err != nil {
		t.Fatal(err)
	}

	symbols, err := store.List(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if len(symbols) != 2 || symbols[0] != "BTCUSDT" || symbols[1] != "ETHUSDT" {
		t.Fatalf("expected normalized sorted symbols, got %v", symbols)
	}
}

func TestRateLimitMiddlewareAllowsThenRejects(t *testing.T) {
	client := redisClient(t)
	limiter := ratelimit.New(client, 1, 1)
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	middleware := RateLimitMiddleware(limiter, newSlog(&strings.Builder{}))
	key := fmt.Sprintf("rl-%d", time.Now().UnixNano())
	serve := func() int {
		req := httptest.NewRequest(http.MethodGet, "/v1/candles", nil)
		req.Header.Set("X-Tenant-Id", key)
		w := httptest.NewRecorder()
		middleware(next).ServeHTTP(w, req)
		return w.Code
	}

	if code := serve(); code != http.StatusOK {
		t.Fatalf("expected the first request to pass, got %d", code)
	}
	if code := serve(); code != http.StatusTooManyRequests {
		t.Fatalf("expected the second request to be limited, got %d", code)
	}
}

func TestRateLimitMiddlewareFailsOpenOnRedisErrors(t *testing.T) {
	client := redisClient(t)
	_ = client.Close()
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	middleware := RateLimitMiddleware(ratelimit.New(client, 1, 1), newSlog(&strings.Builder{}))
	w := httptest.NewRecorder()

	middleware(next).ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/v1/candles", nil))

	if w.Code != http.StatusOK {
		t.Fatalf("expected a redis error to fail open, got %d", w.Code)
	}
}

func TestSSEConnectionLimiterEnforcesTheConcurrentCap(t *testing.T) {
	limiter := NewSSEConnectionLimiter(1, nil, newSlog(&strings.Builder{}))
	ctx := context.Background()

	if !limiter.acquire(ctx, "key") {
		t.Fatal("the first connection should be allowed")
	}
	if limiter.acquire(ctx, "key") {
		t.Fatal("a second concurrent connection should be rejected")
	}
	limiter.release("key")
	if !limiter.acquire(ctx, "key") {
		t.Fatal("the released slot should be reusable")
	}
}

func TestSSEConnectionLimiterHonorsTheRateLimit(t *testing.T) {
	client := redisClient(t)
	limiter := NewSSEConnectionLimiter(
		10, ratelimit.New(client, 1, 1), newSlog(&strings.Builder{}),
	)
	key := fmt.Sprintf("sse-%d", time.Now().UnixNano())

	if !limiter.acquire(context.Background(), key) {
		t.Fatal("the first connection should be allowed")
	}
	if limiter.acquire(context.Background(), key) {
		t.Fatal("the second connection should be rate limited")
	}
}

func TestSSEConnectionLimiterFailsOpenOnRedisErrors(t *testing.T) {
	client := redisClient(t)
	_ = client.Close()
	limiter := NewSSEConnectionLimiter(
		10, ratelimit.New(client, 1, 1), newSlog(&strings.Builder{}),
	)

	if !limiter.acquire(context.Background(), "key") {
		t.Fatal("a redis error should fail open")
	}
}
