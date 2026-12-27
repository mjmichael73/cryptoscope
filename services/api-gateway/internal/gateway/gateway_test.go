package gateway

import (
	"crypto/tls"
	"encoding/csv"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"
	cryptov1 "github.com/mojimich2015/cryptoscope/proto/cryptoscope/v1"
	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/config"
)

func TestHealthz(t *testing.T) {
	gw := newTestGateway()
	req := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}

	var body map[string]string
	if err := json.NewDecoder(w.Body).Decode(&body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if body["status"] != "ok" {
		t.Fatalf("expected status ok, got %v", body)
	}
}

func TestRecoveryMiddleware(t *testing.T) {
	var buf strings.Builder
	logger := slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelDebug}))
	rw := &responseWriter{ResponseWriter: httptest.NewRecorder(), status: http.StatusOK}

	handler := RecoveryMiddleware(logger)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		panic("test panic")
	}))

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	handler.ServeHTTP(rw, req)

	if rw.status != http.StatusInternalServerError {
		t.Fatalf("expected 500 after panic, got %d", rw.status)
	}
}

func TestTenantMiddlewareFillsDefault(t *testing.T) {
	var buf strings.Builder
	logger := slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelDebug}))
	handler := TenantMiddleware(logger, true)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	if !strings.Contains(buf.String(), "demo-tenant") {
		t.Fatalf("expected tenant resolution in logs, got: %s", buf.String())
	}
}

func TestTenantMiddlewarePassesExisting(t *testing.T) {
	var buf strings.Builder
	logger := slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelDebug}))
	handler := TenantMiddleware(logger, false)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("X-Tenant-Id", "custom-tenant")
	req.Header.Set("X-Tenant-Slug", "custom")
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	if !strings.Contains(buf.String(), "custom-tenant") {
		t.Fatalf("expected custom tenant in logs, got: %s", buf.String())
	}
}

func TestTenantForwardingMiddlewareSetsHeaders(t *testing.T) {
	handler := TenantForwardingMiddleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Tenant-Id") != "test-id" {
			t.Fatalf("expected X-Tenant-Id header, got %s", r.Header.Get("X-Tenant-Id"))
		}
		if r.Header.Get("X-Tenant-Slug") != "test-slug" {
			t.Fatalf("expected X-Tenant-Slug header, got %s", r.Header.Get("X-Tenant-Slug"))
		}
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("X-Tenant-Id", "test-id")
	req.Header.Set("X-Tenant-Slug", "test-slug")
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
}

func TestLoggingMiddleware(t *testing.T) {
	var buf strings.Builder
	logger := slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelInfo}))
	handler := LoggingMiddleware(logger)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest(http.MethodGet, "/test", nil)
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	if !strings.Contains(buf.String(), "/test") {
		t.Fatalf("expected path in logs, got: %s", buf.String())
	}
}

func TestWriteJSON(t *testing.T) {
	w := httptest.NewRecorder()
	writeJSON(w, http.StatusCreated, map[string]string{"id": "abc"})

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d", w.Code)
	}
	ct := w.Header().Get("Content-Type")
	if !strings.Contains(ct, "application/json") {
		t.Fatalf("expected json content type, got %s", ct)
	}
	var body map[string]string
	if err := json.NewDecoder(w.Body).Decode(&body); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if body["id"] != "abc" {
		t.Fatalf("expected abc, got %s", body["id"])
	}
}

func TestWriteError(t *testing.T) {
	w := httptest.NewRecorder()
	writeError(w, http.StatusBadRequest, "bad input")

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
	var body map[string]string
	if err := json.NewDecoder(w.Body).Decode(&body); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if body["error"] != "bad input" {
		t.Fatalf("expected bad input, got %s", body["error"])
	}
}

func TestGetCandlesReturnsBadRequestWhenSymbolMissing(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/candles", gw.getCandles)

	req := httptest.NewRequest(http.MethodGet, "/v1/candles", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestGetCandlesDefaultsInterval(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(RecoveryMiddleware(gw.logger))
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/candles", gw.getCandles)

	req := httptest.NewRequest(http.MethodGet, "/v1/candles?symbol=BTCUSDT", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	// nil query client will cause 500, not 400 (means validation passed)
	if w.Code == http.StatusBadRequest {
		t.Fatal("expected validation to pass with symbol provided")
	}
}

func TestGetIndicatorReturnsBadRequestWhenSymbolMissing(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/indicators", gw.getIndicator)

	req := httptest.NewRequest(http.MethodGet, "/v1/indicators", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestGetIndicatorReturnsBadRequestWhenTypeMissing(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/indicators", gw.getIndicator)

	req := httptest.NewRequest(http.MethodGet, "/v1/indicators?symbol=BTCUSDT", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestListSymbolsReturns500WithNilClient(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(RecoveryMiddleware(gw.logger))
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/symbols", gw.listSymbols)

	req := httptest.NewRequest(http.MethodGet, "/v1/symbols", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	// nil client -> 500 internal error
	if w.Code != http.StatusInternalServerError {
		t.Fatalf("expected 500 with nil client, got %d", w.Code)
	}
}

func TestSearchSymbolsReturnsBadRequestWhenLimitInvalid(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(RecoveryMiddleware(gw.logger))
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/symbols/search", gw.searchSymbols)

	req := httptest.NewRequest(http.MethodGet, "/v1/symbols/search?limit=0", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid limit, got %d", w.Code)
	}
}

func TestSearchSymbolsReturnsBadRequestWhenQueryTooLong(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(RecoveryMiddleware(gw.logger))
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/symbols/search", gw.searchSymbols)

	long := strings.Repeat("A", 101)
	req := httptest.NewRequest(http.MethodGet, "/v1/symbols/search?q="+long, nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for overlong query, got %d", w.Code)
	}
}

func TestSearchSymbolsDefaultsLimit(t *testing.T) {
	gw := newTestGateway()
	mux := chi.NewRouter()
	mux.Use(RecoveryMiddleware(gw.logger))
	mux.Use(TenantMiddleware(gw.logger, false))
	mux.Get("/v1/symbols/search", gw.searchSymbols)

	req := httptest.NewRequest(http.MethodGet, "/v1/symbols/search", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	// nil client will cause 500, not 400 (means validation passed)
	if w.Code == http.StatusBadRequest {
		t.Fatal("expected validation to pass with no params")
	}
}

func TestNewRedisClient(t *testing.T) {
	client := NewRedisClient("localhost:6379", "", 0, false)
	if client == nil {
		t.Fatal("expected non-nil redis client")
	}
	if client.Options().TLSConfig != nil {
		t.Fatal("expected local Redis client to omit TLS by default")
	}
	defer client.Close()

	tlsClient := NewRedisClient("redis.example:6379", "secret", 2, true)
	defer tlsClient.Close()
	if tlsClient.Options().Password != "secret" || tlsClient.Options().DB != 2 {
		t.Fatal("expected Redis AUTH credentials and database to be configured")
	}
	if tlsClient.Options().TLSConfig == nil || tlsClient.Options().TLSConfig.MinVersion != tls.VersionTLS12 {
		t.Fatal("expected TLS 1.2 or newer for production Redis client")
	}
}

func newSlog(buf *strings.Builder) *slog.Logger {
	return slog.New(slog.NewTextHandler(buf, &slog.HandlerOptions{Level: slog.LevelDebug}))
}

func newExportTestGateway(query QueryService) *Gateway {
	cfg := &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   "http://localhost:18003",
	}
	return New(query, cfg, testLogger(), nil, nil)
}

func TestExportCandlesCSVDeliversCSVDownload(t *testing.T) {
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{
		"tenant-1": {{OpenTime: 1_700_000_000_000, Open: 100, High: 110, Low: 90, Close: 105, Volume: 1.5, BuyVolume: 0.75}},
	}}
	gw := newExportTestGateway(fake)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/export?symbol=BTCUSDT&interval=1m&format=csv", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Header().Get("Content-Type"); got != "text/csv; charset=utf-8" {
		t.Fatalf("unexpected content type %q", got)
	}
	if got := w.Header().Get("Content-Disposition"); got != `attachment; filename="BTCUSDT_1m_candles.csv"` {
		t.Fatalf("unexpected content disposition %q", got)
	}

	rows, err := csv.NewReader(strings.NewReader(w.Body.String())).ReadAll()
	if err != nil {
		t.Fatalf("parse csv: %v", err)
	}
	if len(rows) != 2 {
		t.Fatalf("expected header plus one row, got %d rows: %v", len(rows), rows)
	}
	if got := strings.Join(rows[0], ","); got != "open_time_ms,open_time,open,high,low,close,volume,buy_volume" {
		t.Fatalf("unexpected csv header %q", got)
	}
	if got := strings.Join(rows[1], ","); got != "1700000000000,2023-11-14T22:13:20.000Z,100,110,90,105,1.5,0.75" {
		t.Fatalf("unexpected csv row %q", got)
	}

	calls := fake.recordedCalls()
	if len(calls) != 1 || calls[0].tenant != "tenant-1" || calls[0].symbol != "BTCUSDT" || calls[0].interval != "1m" {
		t.Fatalf("expected one tenant-scoped candle query, got %+v", calls)
	}
}

func TestExportCandlesJSONDeliversJSONDownload(t *testing.T) {
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{
		"tenant-1": {{OpenTime: 1_700_000_000_000, Open: 42, High: 43, Low: 41, Close: 42.5, Volume: 7, BuyVolume: 3}},
	}}
	gw := newExportTestGateway(fake)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/export?symbol=ETHUSDT&interval=1h&format=json", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Header().Get("Content-Type"); got != "application/json" {
		t.Fatalf("unexpected content type %q", got)
	}
	if got := w.Header().Get("Content-Disposition"); got != `attachment; filename="ETHUSDT_1h_candles.json"` {
		t.Fatalf("unexpected content disposition %q", got)
	}

	var payload []map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &payload); err != nil {
		t.Fatalf("decode json: %v", err)
	}
	if len(payload) != 1 {
		t.Fatalf("expected one candle, got %d", len(payload))
	}
	if payload[0]["open_time_ms"] != float64(1_700_000_000_000) {
		t.Fatalf("unexpected open_time_ms %v", payload[0]["open_time_ms"])
	}
	if payload[0]["close"] != 42.5 {
		t.Fatalf("unexpected close %v", payload[0]["close"])
	}
	if payload[0]["buy_volume"] != float64(3) {
		t.Fatalf("unexpected buy_volume %v", payload[0]["buy_volume"])
	}
	openTime, ok := payload[0]["open_time"].(string)
	if !ok || !strings.Contains(openTime, "T") || !strings.HasSuffix(openTime, "Z") {
		t.Fatalf("expected an ISO-8601 UTC open_time, got %v", payload[0]["open_time"])
	}
}

func TestExportCandlesEmptyResultKeepsHeaderAndEmptyArray(t *testing.T) {
	gw := newExportTestGateway(&fakeQueryService{})
	defer gw.streamHub.Stop()

	csvReq := httptest.NewRequest(http.MethodGet, "/v1/candles/export?symbol=BTCUSDT", nil)
	csvReq.Header.Set("X-Tenant-Id", "tenant-1")
	csvW := httptest.NewRecorder()
	gw.ServeHTTP(csvW, csvReq)

	if csvW.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", csvW.Code)
	}
	if got := csvW.Header().Get("Content-Type"); got != "text/csv; charset=utf-8" {
		t.Fatalf("expected csv to be the default format, got content type %q", got)
	}
	rows, err := csv.NewReader(strings.NewReader(csvW.Body.String())).ReadAll()
	if err != nil {
		t.Fatalf("parse csv: %v", err)
	}
	if len(rows) != 1 {
		t.Fatalf("expected a header-only csv, got %d rows", len(rows))
	}

	jsonReq := httptest.NewRequest(http.MethodGet, "/v1/candles/export?symbol=BTCUSDT&format=json", nil)
	jsonReq.Header.Set("X-Tenant-Id", "tenant-1")
	jsonW := httptest.NewRecorder()
	gw.ServeHTTP(jsonW, jsonReq)

	if got := strings.TrimSpace(jsonW.Body.String()); got != "[]" {
		t.Fatalf("expected an empty json array, got %q", got)
	}
}

func TestExportCandlesRejectsUnsupportedFormat(t *testing.T) {
	gw := newExportTestGateway(&fakeQueryService{})
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/export?symbol=BTCUSDT&format=xlsx", nil)
	req.Header.Set("X-Tenant-Id", "tenant-1")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d: %s", w.Code, w.Body.String())
	}
}

func newTestGateway() *Gateway {
	var buf strings.Builder
	logger := slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelDebug}))
	cfg := &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   "http://localhost:18003",
	}
	return New(nil, cfg, logger, nil, nil)
}

func TestRateLimitMiddlewareFailsOpenWithoutLimiter(t *testing.T) {
	var next http.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})

	req := httptest.NewRequest(http.MethodGet, "/v1/candles", nil)
	w := httptest.NewRecorder()
	RateLimitMiddleware(nil, newSlog(&strings.Builder{}))(next).ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected fail-open 200 without limiter, got %d", w.Code)
	}
}

func TestAckTriggerRouteProxiesToAlertService(t *testing.T) {
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/v1/triggers/trg-1/ack" {
			http.Error(w, `{"error":"unexpected"}`, http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"id": "trg-1", "acknowledged": true})
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   backend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodPost, "/v1/triggers/trg-1/ack", nil)
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 from ack proxy, got %d: %s", w.Code, w.Body.String())
	}
	var body map[string]any
	if err := json.NewDecoder(w.Body).Decode(&body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if body["acknowledged"] != true {
		t.Fatalf("expected acknowledged true, got %v", body)
	}
}

func TestChartWorkspaceRoutesProxyToCommandService(t *testing.T) {
	requests := make(chan string, 5)
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: backend.URL,
		QueryHTTP:   "http://localhost:18001",
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	cases := []struct {
		method string
		path   string
	}{
		{http.MethodPost, "/v1/chart-workspaces"},
		{http.MethodGet, "/v1/chart-workspaces"},
		{http.MethodGet, "/v1/chart-workspaces/ws-1"},
		{http.MethodPost, "/v1/chart-workspaces/ws-1/duplicate"},
		{http.MethodPut, "/v1/chart-workspaces/ws-1"},
		{http.MethodPatch, "/v1/chart-workspaces/ws-1"},
		{http.MethodDelete, "/v1/chart-workspaces/ws-1"},
	}
	for _, tc := range cases {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("%s %s: expected proxy 200, got %d", tc.method, tc.path, w.Code)
		}
		want := tc.method + " " + tc.path + " tenant-test"
		if got := <-requests; got != want {
			t.Fatalf("command service received %q, want %q", got, want)
		}
	}
}

func TestAlertTemplatesRouteProxiesToCommandService(t *testing.T) {
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/alert-templates" {
			http.Error(w, `{"error":"unexpected"}`, http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode([]map[string]any{
			{"id": "big-drop-1h", "comparator": "pct_change_below"},
		})
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: backend.URL,
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/alert-templates", nil)
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 from templates proxy, got %d: %s", w.Code, w.Body.String())
	}
	var body []map[string]any
	if err := json.NewDecoder(w.Body).Decode(&body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if len(body) != 1 || body[0]["id"] != "big-drop-1h" {
		t.Fatalf("expected template catalog, got %v", body)
	}
}

func TestNewManagementRoutesProxyToServices(t *testing.T) {
	commandRequests := make(chan string, 5)
	alertRequests := make(chan string, 1)
	commandBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		commandRequests <- r.Method + " " + r.URL.Path + " " + r.Header.Get("X-Tenant-Id")
		w.WriteHeader(http.StatusNoContent)
	}))
	defer commandBackend.Close()
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		alertRequests <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.WriteHeader(http.StatusOK)
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: commandBackend.URL,
		AlertHTTP:   alertBackend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)

	cases := []struct {
		method string
		path   string
	}{
		{http.MethodGet, "/v1/watchlists"},
		{http.MethodGet, "/v1/watchlists/wl-1"},
		{http.MethodPut, "/v1/watchlists/wl-1"},
		{http.MethodDelete, "/v1/watchlists/wl-1"},
		{http.MethodDelete, "/v1/alert-rules/rule-1"},
		{http.MethodPost, "/v1/chart-notes"},
		{http.MethodGet, "/v1/chart-notes"},
		{http.MethodGet, "/v1/chart-notes/note-1"},
		{http.MethodPut, "/v1/chart-notes/note-1"},
		{http.MethodDelete, "/v1/chart-notes/note-1"},
	}
	for _, tc := range cases {
		t.Run(tc.method+" "+tc.path, func(t *testing.T) {
			req := httptest.NewRequest(tc.method, tc.path, nil)
			req.Header.Set("X-Tenant-Id", "tenant-test")
			w := httptest.NewRecorder()
			gw.ServeHTTP(w, req)
			if w.Code != http.StatusNoContent {
				t.Fatalf("expected command proxy 204, got %d", w.Code)
			}
			want := tc.method + " " + tc.path + " tenant-test"
			if got := <-commandRequests; got != want {
				t.Fatalf("command received %q, want %q", got, want)
			}
		})
	}

	req := httptest.NewRequest(http.MethodDelete, "/v1/triggers?acknowledged_only=true", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected alert proxy 200, got %d", w.Code)
	}
	if got, want := <-alertRequests, "DELETE /v1/triggers?acknowledged_only=true tenant-test"; got != want {
		t.Fatalf("alert received %q, want %q", got, want)
	}
}

func TestProxiedRequestsCarryGatewayInternalToken(t *testing.T) {
	received := make(chan string, 3)
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.URL.Path + " " + r.Header.Get(InternalAuthHeader)
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		CommandHTTP:       backend.URL,
		AlertHTTP:         backend.URL,
		InternalAuthToken: "shared-internal-token",
	}, newSlog(&strings.Builder{}), nil, nil)
	defer gw.streamHub.Stop()

	for _, path := range []string{"/v1/watchlists", "/v1/alert-rules", "/healthz/command-service"} {
		req := httptest.NewRequest(http.MethodGet, path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		// A caller must not be able to smuggle its own downstream credentials.
		req.Header.Set(InternalAuthHeader, "attacker-supplied")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("%s: expected 200 from proxy, got %d", path, w.Code)
		}
		if got := <-received; !strings.HasSuffix(got, " shared-internal-token") {
			t.Fatalf("%s: backend received %q, want the gateway token", path, got)
		}
	}
}

func TestStripInternalAuthHeaderDropsClientValue(t *testing.T) {
	handler := StripInternalAuthHeader(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if got := r.Header.Get(InternalAuthHeader); got != "" {
			t.Fatalf("expected the header to be stripped, got %q", got)
		}
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set(InternalAuthHeader, "attacker-supplied")
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
}

func TestNewManagementRoutesRequireAuthOutsideDevMode(t *testing.T) {
	gw := New(nil, &config.Config{
		DevMode:     false,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	for _, target := range []struct{ method, path string }{
		{http.MethodGet, "/v1/watchlists"},
		{http.MethodDelete, "/v1/watchlists/wl-1"},
		{http.MethodDelete, "/v1/alert-rules/rule-1"},
		{http.MethodDelete, "/v1/triggers"},
	} {
		req := httptest.NewRequest(target.method, target.path, nil)
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusUnauthorized {
			t.Errorf("%s %s: expected 401 without auth, got %d", target.method, target.path, w.Code)
		}
	}
}

func TestAlertRunRoutesProxyToAlertService(t *testing.T) {
	received := make(chan string, 3)
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_, _ = w.Write([]byte(`{"id":"run-1","status":"pending"}`))
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   alertBackend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)

	cases := []struct{ method, path string }{
		{http.MethodPost, "/v1/alert-rules/rule-1/backtests"},
		{http.MethodGet, "/v1/backtests?rule_id=rule-1"},
		{http.MethodGet, "/v1/backtests/run-1"},
		{http.MethodPost, "/v1/backtests/run-1/cancel"},
		{http.MethodPost, "/v1/backtests/run-1/retry"},
		{http.MethodPost, "/v1/alert-rules/rule-1/optimizations"},
		{http.MethodGet, "/v1/optimizations?rule_id=rule-1"},
		{http.MethodGet, "/v1/optimizations/run-1"},
		{http.MethodPost, "/v1/optimizations/run-1/cancel"},
		{http.MethodPost, "/v1/optimizations/run-1/retry"},
	}
	for _, tc := range cases {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusAccepted {
			t.Fatalf("%s %s: expected alert proxy 202, got %d: %s", tc.method, tc.path, w.Code, w.Body.String())
		}
		want := tc.method + " " + tc.path + " tenant-test"
		if got := <-received; got != want {
			t.Fatalf("alert service received %q, want %q", got, want)
		}
	}
}

func TestIndicatorsBatchProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"series":{"sma":[]}}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/indicators/batch?symbol=BTCUSDT&interval=1m&types=sma,ema&period=14", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"sma"`) {
		t.Fatalf("expected proxied series, got %s", got)
	}
	want := "GET /v1/indicators/batch?symbol=BTCUSDT&interval=1m&types=sma,ema&period=14 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestScreenerProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"interval":"1h","rows":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/screener?interval=1h&days=7&sigma=2", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"interval":"1h"`) {
		t.Fatalf("expected proxied screener body, got %s", got)
	}
	want := "GET /v1/screener?interval=1h&days=7&sigma=2 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestLiquidationsProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","liquidations":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/liquidations?symbol=BTCUSDT&limit=10", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"symbol":"BTCUSDT"`) {
		t.Fatalf("expected proxied liquidations body, got %s", got)
	}
	want := "GET /v1/liquidations?symbol=BTCUSDT&limit=10 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestLevelsProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","levels":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/levels?symbol=BTCUSDT&interval=1h&lookback=5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"levels":[]`) {
		t.Fatalf("expected proxied levels body, got %s", got)
	}
	want := "GET /v1/levels?symbol=BTCUSDT&interval=1h&lookback=5 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestPriceActionProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","structure":{}}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/price-action?symbol=BTCUSDT&interval=1h&intervals=1h,1d", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"structure":{}`) {
		t.Fatalf("expected proxied price-action body, got %s", got)
	}
	want := "GET /v1/price-action?symbol=BTCUSDT&interval=1h&intervals=1h,1d tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestPriceActionForwardsUpstreamValidationError(t *testing.T) {
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusUnprocessableEntity)
		_, _ = w.Write([]byte(`{"detail":"unsupported interval: 7m"}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/price-action?symbol=BTCUSDT&interval=7m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected upstream 422, got %d", w.Code)
	}
}

func TestAnchoredVwapProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","points":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/anchored-vwap?symbol=BTCUSDT&interval=1h&bands=2", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"points":[]`) {
		t.Fatalf("expected proxied anchored-vwap body, got %s", got)
	}
	want := "GET /v1/anchored-vwap?symbol=BTCUSDT&interval=1h&bands=2 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestRiskProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","drawdowns":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/risk?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"drawdowns":[]`) {
		t.Fatalf("expected proxied risk body, got %s", got)
	}
	want := "GET /v1/risk?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestPatternsProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","patterns":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/patterns?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"patterns":[]`) {
		t.Fatalf("expected proxied patterns body, got %s", got)
	}
	want := "GET /v1/patterns?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestPatternStatsProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","rows":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/pattern-stats?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"rows":[]`) {
		t.Fatalf("expected proxied pattern-stats body, got %s", got)
	}
	want := "GET /v1/pattern-stats?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestMonteCarloProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","steps":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/monte-carlo?symbol=BTCUSDT&interval=1h&horizon=20&paths=100&seed=3", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"steps":[]`) {
		t.Fatalf("expected proxied monte-carlo body, got %s", got)
	}
	want := "GET /v1/monte-carlo?symbol=BTCUSDT&interval=1h&horizon=20&paths=100&seed=3 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestSessionsProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","sessions":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/sessions?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"sessions":[]`) {
		t.Fatalf("expected proxied sessions body, got %s", got)
	}
	want := "GET /v1/sessions?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestFibonacciProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","levels":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/fibonacci?symbol=BTCUSDT&interval=1h&lookback=5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"levels":[]`) {
		t.Fatalf("expected proxied fibonacci body, got %s", got)
	}
	want := "GET /v1/fibonacci?symbol=BTCUSDT&interval=1h&lookback=5 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestSmcProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","fvgs":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/smc?symbol=BTCUSDT&interval=1h&displacement_atr=1.5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"fvgs":[]`) {
		t.Fatalf("expected proxied smc body, got %s", got)
	}
	want := "GET /v1/smc?symbol=BTCUSDT&interval=1h&displacement_atr=1.5 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestHurstProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","hurst":0.6,"points":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/hurst?symbol=BTCUSDT&interval=1h&min_lag=8&max_lag=64", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"hurst":0.6`) {
		t.Fatalf("expected proxied hurst body, got %s", got)
	}
	want := "GET /v1/hurst?symbol=BTCUSDT&interval=1h&min_lag=8&max_lag=64 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestLiquidityProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","grade":"tight","points":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/liquidity?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"grade":"tight"`) {
		t.Fatalf("expected proxied liquidity body, got %s", got)
	}
	want := "GET /v1/liquidity?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestVolatilityConeProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","rows":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/volatility-cone?symbol=BTCUSDT&interval=1h&horizons=5,20", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"rows":[]`) {
		t.Fatalf("expected proxied volatility-cone body, got %s", got)
	}
	want := "GET /v1/volatility-cone?symbol=BTCUSDT&interval=1h&horizons=5,20 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestChartTypesProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","kind":"renko","bars":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/chart-types?symbol=BTCUSDT&interval=1h&kind=renko&brick_pct=0.5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"kind":"renko"`) {
		t.Fatalf("expected proxied chart-types body, got %s", got)
	}
	want := "GET /v1/chart-types?symbol=BTCUSDT&interval=1h&kind=renko&brick_pct=0.5 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestCascadesProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","events":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/cascades?symbol=BTCUSDT&interval=1h&volume_mult=3", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"events":[]`) {
		t.Fatalf("expected proxied cascades body, got %s", got)
	}
	want := "GET /v1/cascades?symbol=BTCUSDT&interval=1h&volume_mult=3 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestBookImbalanceProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","pressure":"buyers"}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/book-imbalance?symbol=BTCUSDT&limit=20", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"pressure":"buyers"`) {
		t.Fatalf("expected proxied book-imbalance body, got %s", got)
	}
	want := "GET /v1/book-imbalance?symbol=BTCUSDT&limit=20 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestLeadLagProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","symbol_b":"ETHUSDT","best_lag":3}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/lead-lag?symbol=BTCUSDT&symbol_b=ETHUSDT&interval=1h&max_lag=5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"best_lag":3`) {
		t.Fatalf("expected proxied lead-lag body, got %s", got)
	}
	want := "GET /v1/lead-lag?symbol=BTCUSDT&symbol_b=ETHUSDT&interval=1h&max_lag=5 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestCointegrationProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","symbol_b":"ETHUSDT","stationary":true}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/cointegration?symbol=BTCUSDT&symbol_b=ETHUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"stationary":true`) {
		t.Fatalf("expected proxied cointegration body, got %s", got)
	}
	want := "GET /v1/cointegration?symbol=BTCUSDT&symbol_b=ETHUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestGarchProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","persistence":0.9,"forecast":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/garch?symbol=BTCUSDT&interval=1h&horizon=5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"persistence":0.9`) {
		t.Fatalf("expected proxied garch body, got %s", got)
	}
	want := "GET /v1/garch?symbol=BTCUSDT&interval=1h&horizon=5 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestVpinProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","mean_vpin":0.5,"toxicity":"toxic"}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/vpin?symbol=BTCUSDT&interval=1h&buckets=20", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"toxicity":"toxic"`) {
		t.Fatalf("expected proxied vpin body, got %s", got)
	}
	want := "GET /v1/vpin?symbol=BTCUSDT&interval=1h&buckets=20 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestKyleLambdaProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","lambda_bps":1.5,"impact_label":"mixed"}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/kyle-lambda?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"impact_label":"mixed"`) {
		t.Fatalf("expected proxied kyle-lambda body, got %s", got)
	}
	want := "GET /v1/kyle-lambda?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestHalfLifeProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","half_life":6.5,"label":"mean_reverting"}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/half-life?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"label":"mean_reverting"`) {
		t.Fatalf("expected proxied half-life body, got %s", got)
	}
	want := "GET /v1/half-life?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestEntropyProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","normalized":0.4,"dominant_pattern":"012"}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/entropy?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"dominant_pattern":"012"`) {
		t.Fatalf("expected proxied entropy body, got %s", got)
	}
	want := "GET /v1/entropy?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestMarkovRegimeProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","current_state":"up","switching_rate":0.1}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/markov-regime?symbol=BTCUSDT&interval=1h", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"current_state":"up"`) {
		t.Fatalf("expected proxied markov-regime body, got %s", got)
	}
	want := "GET /v1/markov-regime?symbol=BTCUSDT&interval=1h tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestKalmanProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","trend":"up","points":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/kalman?symbol=BTCUSDT&interval=1h&responsiveness=2", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"trend":"up"`) {
		t.Fatalf("expected proxied kalman body, got %s", got)
	}
	want := "GET /v1/kalman?symbol=BTCUSDT&interval=1h&responsiveness=2 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestSeasonalityProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","cells":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/seasonality?symbol=BTCUSDT&interval=1h&days=7", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"cells":[]`) {
		t.Fatalf("expected proxied seasonality body, got %s", got)
	}
	want := "GET /v1/seasonality?symbol=BTCUSDT&interval=1h&days=7 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestMtfAlignmentProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","intervals":[],"consensus":{"label":"mixed"}}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/mtf-alignment?symbol=BTCUSDT&intervals=1h,5m&bars=60", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"label":"mixed"`) {
		t.Fatalf("expected proxied alignment body, got %s", got)
	}
	want := "GET /v1/mtf-alignment?symbol=BTCUSDT&intervals=1h,5m&bars=60 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestRegimeProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","current":"trend_up","segments":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/regime?symbol=BTCUSDT&interval=1h&window=20", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"current":"trend_up"`) {
		t.Fatalf("expected proxied regime body, got %s", got)
	}
	want := "GET /v1/regime?symbol=BTCUSDT&interval=1h&window=20 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestDivergenceRadarProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"scanned":2,"bullish":1,"bearish":0,"rows":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/divergences?interval=1h&days=7", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"scanned":2`) {
		t.Fatalf("expected proxied radar body, got %s", got)
	}
	want := "GET /v1/divergences?interval=1h&days=7 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestDataQualityProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"interval":"1m","symbols":1,"rows":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/data-quality?interval=1m&symbol=BTCUSDT", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"symbols":1`) {
		t.Fatalf("expected proxied data-quality body, got %s", got)
	}
	want := "GET /v1/data-quality?interval=1m&symbol=BTCUSDT tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestJournalInsightsProxiesToCommandService(t *testing.T) {
	received := make(chan string, 1)
	commandBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"total":2,"tags":[]}`))
	}))
	defer commandBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         "http://localhost:18001",
		CommandHTTP:       commandBackend.URL,
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/journal-insights", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected command proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"total":2`) {
		t.Fatalf("expected proxied insights body, got %s", got)
	}
	want := "GET /v1/journal-insights tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("command service received %q, want %q", got, want)
	}
}

func TestCorrelationProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbols":[],"pairs":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/correlation?interval=1h&days=7&benchmark=BTCUSDT", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"pairs":[]`) {
		t.Fatalf("expected proxied correlation body, got %s", got)
	}
	want := "GET /v1/correlation?interval=1h&days=7&benchmark=BTCUSDT tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestVolumeProfileProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	queryBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id") + " " + r.Header.Get("X-Internal-Auth")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"symbol":"BTCUSDT","bins":[]}`))
	}))
	defer queryBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         queryBackend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/volume-profile?symbol=BTCUSDT&interval=1h&bins=48", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected query proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := w.Body.String(); !strings.Contains(got, `"symbol":"BTCUSDT"`) {
		t.Fatalf("expected proxied volume-profile body, got %s", got)
	}
	want := "GET /v1/volume-profile?symbol=BTCUSDT&interval=1h&bins=48 tenant-test shared-token"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}

func TestAlertInsightsProxiesToAlertService(t *testing.T) {
	received := make(chan string, 1)
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"total":0,"rules":[]}`))
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   backend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/alert-insights?days=30", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected alert proxy 200, got %d: %s", w.Code, w.Body.String())
	}
	want := "GET /v1/alert-insights?days=30 tenant-test"
	if got := <-received; got != want {
		t.Fatalf("alert service received %q, want %q", got, want)
	}
}

func TestNotificationRoutesProxyToAlertService(t *testing.T) {
	requests := make(chan string, 12)
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   backend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)
	defer gw.streamHub.Stop()

	cases := []struct {
		method string
		path   string
	}{
		{http.MethodGet, "/v1/notification-channels"},
		{http.MethodPost, "/v1/notification-channels"},
		{http.MethodPatch, "/v1/notification-channels/ch-1"},
		{http.MethodDelete, "/v1/notification-channels/ch-1"},
		{http.MethodGet, "/v1/notification-settings"},
		{http.MethodPut, "/v1/notification-settings"},
		{http.MethodPut, "/v1/alert-rules/rule-1/channels"},
		{http.MethodGet, "/v1/notification-deliveries?limit=10"},
		{http.MethodGet, "/v1/notification-attempts"},
		{http.MethodGet, "/v1/notification-digests"},
	}
	for _, tc := range cases {
		t.Run(tc.method+" "+tc.path, func(t *testing.T) {
			req := httptest.NewRequest(tc.method, tc.path, nil)
			req.Header.Set("X-Tenant-Id", "tenant-test")
			w := httptest.NewRecorder()
			gw.ServeHTTP(w, req)

			if w.Code != http.StatusOK {
				t.Fatalf("expected alert proxy 200, got %d", w.Code)
			}
			want := tc.method + " " + tc.path + " tenant-test"
			if got := <-requests; got != want {
				t.Fatalf("alert received %q, want %q", got, want)
			}
		})
	}
}

func TestPortfolioRoutesProxyToCommandService(t *testing.T) {
	cases := []struct {
		method string
		path   string
	}{
		{http.MethodPost, "/v1/portfolios"},
		{http.MethodGet, "/v1/portfolios"},
		{http.MethodGet, "/v1/portfolios/p-1"},
		{http.MethodPut, "/v1/portfolios/p-1"},
		{http.MethodDelete, "/v1/portfolios/p-1"},
		{http.MethodPost, "/v1/portfolios/p-1/positions"},
		{http.MethodGet, "/v1/portfolios/p-1/positions"},
		{http.MethodPut, "/v1/portfolios/p-1/positions/pos-1"},
		{http.MethodPost, "/v1/portfolios/p-1/positions/pos-1/close"},
	}
	requests := make(chan string, len(cases))
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: backend.URL,
		QueryHTTP:   "http://localhost:18001",
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	for _, tc := range cases {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("%s %s: expected proxy 200, got %d", tc.method, tc.path, w.Code)
		}
		want := tc.method + " " + tc.path + " tenant-test"
		if got := <-requests; got != want {
			t.Fatalf("command service received %q, want %q", got, want)
		}
	}
}

func TestPortfolioValuationRouteProxiesToQueryService(t *testing.T) {
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/v1/portfolio-valuation" {
			http.Error(w, `{"error":"unexpected"}`, http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"total_market_value": 240.0})
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		QueryHTTP:   backend.URL,
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodPost, "/v1/portfolio-valuation", strings.NewReader(`{"positions":[]}`))
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 from valuation proxy, got %d: %s", w.Code, w.Body.String())
	}
}

func TestAnomalyRoutesProxyToQueryService(t *testing.T) {
	cases := []string{"/v1/anomalies", "/v1/anomalies/stream"}
	requests := make(chan string, len(cases))
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.Method + " " + r.URL.RequestURI() + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "text/event-stream")
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		QueryHTTP:   backend.URL,
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	for _, path := range cases {
		req := httptest.NewRequest(http.MethodGet, path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("GET %s: expected proxy 200, got %d", path, w.Code)
		}
		want := "GET " + path + " tenant-test"
		if got := <-requests; got != want {
			t.Fatalf("query service received %q, want %q", got, want)
		}
	}
}

func TestDerivativeRouteProxiesToAlertService(t *testing.T) {
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/derivatives" {
			http.Error(w, `{"error":"unexpected"}`, http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode([]map[string]any{
			{"symbol": "BTCUSDT", "funding_rate": 0.0001},
		})
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		QueryHTTP:   "http://localhost:18001",
		AlertHTTP:   backend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/derivatives?symbol=BTCUSDT", nil)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 from derivatives proxy, got %d: %s", w.Code, w.Body.String())
	}
}

func TestPublicShareRouteProxiesWithoutATenant(t *testing.T) {
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/public/shares/tok.sig" {
			http.Error(w, `{"error":"unexpected"}`, http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"title": "Shared view"})
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: backend.URL,
		QueryHTTP:   "http://localhost:18001",
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(http.MethodGet, "/v1/public/shares/tok.sig", nil)
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 from public share proxy, got %d: %s", w.Code, w.Body.String())
	}
}

func TestShareManagementRoutesProxyToCommandService(t *testing.T) {
	cases := []struct {
		method string
		path   string
	}{
		{http.MethodPost, "/v1/shares"},
		{http.MethodGet, "/v1/shares"},
		{http.MethodDelete, "/v1/shares/s-1"},
	}
	requests := make(chan string, len(cases))
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.Method + " " + r.URL.RequestURI()
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: backend.URL,
		QueryHTTP:   "http://localhost:18001",
		AlertHTTP:   "http://localhost:18003",
	}, newSlog(&strings.Builder{}), nil, nil)

	for _, tc := range cases {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("%s %s: expected proxy 200, got %d", tc.method, tc.path, w.Code)
		}
		want := tc.method + " " + tc.path
		if got := <-requests; got != want {
			t.Fatalf("command service received %q, want %q", got, want)
		}
	}
}

func TestMarketDigestRoutesProxyToAlertService(t *testing.T) {
	cases := []struct {
		method string
		path   string
	}{
		{http.MethodGet, "/v1/market-digest-settings"},
		{http.MethodPut, "/v1/market-digest-settings"},
		{http.MethodGet, "/v1/market-digests"},
		{http.MethodGet, "/v1/market-digests/d-1"},
	}
	requests := make(chan string, len(cases))
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.Method + " " + r.URL.RequestURI()
		w.WriteHeader(http.StatusOK)
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		QueryHTTP:   "http://localhost:18001",
		AlertHTTP:   backend.URL,
	}, newSlog(&strings.Builder{}), nil, nil)

	for _, tc := range cases {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-test")
		w := httptest.NewRecorder()
		gw.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("%s %s: expected proxy 200, got %d", tc.method, tc.path, w.Code)
		}
		want := tc.method + " " + tc.path
		if got := <-requests; got != want {
			t.Fatalf("alert service received %q, want %q", got, want)
		}
	}
}
