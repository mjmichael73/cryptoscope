package gateway

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/golang-jwt/jwt/v5"
	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/auth"
	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/config"
)

func TestRequireRealmRole(t *testing.T) {
	protected := RequireRealmRole("admin", testLogger())(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	t.Run("missing claims", func(t *testing.T) {
		req := httptest.NewRequest(http.MethodPost, "/v1/admin/price-history/backfill", nil)
		w := httptest.NewRecorder()
		protected.ServeHTTP(w, req)
		if w.Code != http.StatusUnauthorized {
			t.Fatalf("expected 401, got %d", w.Code)
		}
	})

	t.Run("authenticated without admin role", func(t *testing.T) {
		claims := jwt.MapClaims{"realm_access": map[string]any{"roles": []any{"user"}}}
		req := httptest.NewRequest(http.MethodPost, "/v1/admin/price-history/backfill", nil)
		req = req.WithContext(auth.WithClaims(req.Context(), &claims))
		w := httptest.NewRecorder()
		protected.ServeHTTP(w, req)
		if w.Code != http.StatusForbidden {
			t.Fatalf("expected 403, got %d", w.Code)
		}
	})

	t.Run("admin role", func(t *testing.T) {
		claims := jwt.MapClaims{"realm_access": map[string]any{"roles": []any{"user", "admin"}}}
		req := httptest.NewRequest(http.MethodPost, "/v1/admin/price-history/backfill", nil)
		req = req.WithContext(auth.WithClaims(req.Context(), &claims))
		w := httptest.NewRecorder()
		protected.ServeHTTP(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("expected 200, got %d", w.Code)
		}
	})
}

func TestExtractRealmRoles(t *testing.T) {
	claims := jwt.MapClaims{
		"realm_access": map[string]any{"roles": []any{"admin", "user"}},
	}
	roles := auth.ExtractRealmRoles(&claims)
	if len(roles) != 2 || !auth.HasRealmRole(&claims, "admin") {
		t.Fatalf("expected admin and user roles, got %v", roles)
	}

	empty := jwt.MapClaims{}
	if len(auth.ExtractRealmRoles(&empty)) != 0 {
		t.Fatal("expected no roles without realm_access")
	}
}

func TestBackfillPriceHistoryQueuesAJob(t *testing.T) {
	var forwarded map[string]any
	var gotTenant, gotInternalAuth string
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/v1/admin/price-history/backfill" {
			http.Error(w, `{"error":"unexpected"}`, http.StatusNotFound)
			return
		}
		gotTenant = r.Header.Get("X-Tenant-Id")
		gotInternalAuth = r.Header.Get(InternalAuthHeader)
		if err := json.NewDecoder(r.Body).Decode(&forwarded); err != nil {
			http.Error(w, `{"error":"bad body"}`, http.StatusBadRequest)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_, _ = w.Write([]byte(`{"id":"job-1","status":"pending","symbol":"BTCUSDT"}`))
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:           true,
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         alertBackend.URL,
		InternalAuthToken: "shared-internal-token",
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	body := strings.NewReader(`{"symbol":"btcusdt","interval":"5m","days":2,"to_ms":1700000000000}`)
	req := httptest.NewRequest(http.MethodPost, "/v1/admin/price-history/backfill", body)
	req.Header.Set("X-Tenant-Id", "tenant-9")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusAccepted {
		t.Fatalf("expected 202, got %d: %s", w.Code, w.Body.String())
	}
	if !strings.Contains(w.Body.String(), `"id":"job-1"`) {
		t.Fatalf("expected the job to be returned, got %s", w.Body.String())
	}
	if forwarded["symbol"] != "BTCUSDT" || forwarded["interval"] != "5m" {
		t.Fatalf("unexpected forwarded series: %+v", forwarded)
	}
	if forwarded["days"] != float64(2) || forwarded["to_ms"] != float64(1_700_000_000_000) {
		t.Fatalf("unexpected forwarded range: %+v", forwarded)
	}
	if gotTenant != "tenant-9" || gotInternalAuth != "shared-internal-token" {
		t.Fatalf("alert service received tenant %q token %q", gotTenant, gotInternalAuth)
	}
}

func TestBackfillJobStatusProxiesToAlertService(t *testing.T) {
	seen := make(chan string, 1)
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen <- r.Method + " " + r.URL.Path + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"id":"33333333-3333-3333-3333-333333333333","status":"succeeded"}`))
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   alertBackend.URL,
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodGet,
		"/v1/admin/price-history/backfill/33333333-3333-3333-3333-333333333333", nil)
	req.Header.Set("X-Tenant-Id", "tenant-9")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := <-seen; got != "GET /v1/admin/price-history/backfill/33333333-3333-3333-3333-333333333333 tenant-9" {
		t.Fatalf("alert service received %q", got)
	}
}

func TestListBackfillJobsProxiesToAlertService(t *testing.T) {
	seen := make(chan string, 1)
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen <- r.Method + " " + r.URL.Path + "?" + r.URL.RawQuery + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`[{"id":"job-1","status":"pending"}]`))
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   alertBackend.URL,
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/admin/price-history/backfill?limit=5", nil)
	req.Header.Set("X-Tenant-Id", "tenant-9")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := <-seen; got != "GET /v1/admin/price-history/backfill?limit=5 tenant-9" {
		t.Fatalf("alert service received %q", got)
	}
}

func TestCancelBackfillJobProxiesToAlertService(t *testing.T) {
	seen := make(chan string, 1)
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen <- r.Method + " " + r.URL.Path + " " + r.Header.Get("X-Tenant-Id")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"id":"33333333-3333-3333-3333-333333333333","status":"cancelled"}`))
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   alertBackend.URL,
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodPost,
		"/v1/admin/price-history/backfill/33333333-3333-3333-3333-333333333333/cancel", nil)
	req.Header.Set("X-Tenant-Id", "tenant-9")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	if got := <-seen; got != "POST /v1/admin/price-history/backfill/33333333-3333-3333-3333-333333333333/cancel tenant-9" {
		t.Fatalf("alert service received %q", got)
	}
}

func TestRetryBackfillJobProxiesToAlertService(t *testing.T) {
	seen := make(chan string, 1)
	alertBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen <- r.Method + " " + r.URL.Path
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_, _ = w.Write([]byte(`{"id":"44444444-4444-4444-4444-444444444444","status":"pending"}`))
	}))
	defer alertBackend.Close()

	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   alertBackend.URL,
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodPost,
		"/v1/admin/price-history/backfill/44444444-4444-4444-4444-444444444444/retry", nil)
	req.Header.Set("X-Tenant-Id", "tenant-9")
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusAccepted {
		t.Fatalf("expected 202, got %d: %s", w.Code, w.Body.String())
	}
	if got := <-seen; got != "POST /v1/admin/price-history/backfill/44444444-4444-4444-4444-444444444444/retry" {
		t.Fatalf("alert service received %q", got)
	}
}

func TestBackfillPriceHistoryRejectsInvalidInput(t *testing.T) {
	gw := New(nil, &config.Config{
		DevMode:     true,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   "http://localhost:18003",
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	cases := []struct {
		name string
		body string
	}{
		{"invalid symbol", `{"symbol":"BTC-USDT","interval":"1m"}`},
		{"unsupported interval", `{"symbol":"BTCUSDT","interval":"2h"}`},
		{"range too long", `{"symbol":"BTCUSDT","interval":"1m","days":91}`},
		{"future end", `{"symbol":"BTCUSDT","interval":"1m","to_ms":9999999999999}`},
		{"malformed json", `{`},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			req := httptest.NewRequest(http.MethodPost, "/v1/admin/price-history/backfill", strings.NewReader(tc.body))
			req.Header.Set("X-Tenant-Id", "tenant-9")
			w := httptest.NewRecorder()
			gw.ServeHTTP(w, req)
			if w.Code != http.StatusBadRequest {
				t.Fatalf("expected 400, got %d: %s", w.Code, w.Body.String())
			}
		})
	}
}

func TestAdminBackfillRequiresAuthOutsideDevMode(t *testing.T) {
	gw := New(nil, &config.Config{
		DevMode:     false,
		CommandHTTP: "http://localhost:18002",
		AlertHTTP:   "http://localhost:18003",
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	req := httptest.NewRequest(http.MethodPost, "/v1/admin/price-history/backfill",
		strings.NewReader(`{"symbol":"BTCUSDT","interval":"1m"}`))
	w := httptest.NewRecorder()
	gw.ServeHTTP(w, req)

	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", w.Code)
	}
}
