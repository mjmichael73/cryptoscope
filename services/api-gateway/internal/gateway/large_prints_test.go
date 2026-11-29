package gateway

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/config"
)

func TestLargePrintRouteProxiesToQueryService(t *testing.T) {
	received := make(chan string, 1)
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		received <- r.Method + " " + r.URL.RequestURI() + " " +
			r.Header.Get(InternalAuthHeader) + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"prints":[{"ts_ms":1,"price":50000,"size":2,"buy":true,"notional":100000}]}`))
	}))
	defer backend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		QueryHTTP:         backend.URL,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
		InternalAuthToken: "shared-token",
	}, newSlog(&strings.Builder{}), nil, nil)

	req := httptest.NewRequest(
		http.MethodGet,
		"/v1/large-prints?symbol=BTCUSDT&min_notional=100000",
		nil,
	)
	req.Header.Set("X-Tenant-Id", "tenant-test")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	if !strings.Contains(w.Body.String(), `"notional":100000`) {
		t.Fatalf("expected the query-service body to pass through, got %s", w.Body.String())
	}

	want := "GET /v1/large-prints?symbol=BTCUSDT&min_notional=100000 shared-token tenant-test"
	if got := <-received; got != want {
		t.Fatalf("query service received %q, want %q", got, want)
	}
}
