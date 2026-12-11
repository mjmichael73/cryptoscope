package gateway

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/go-chi/chi/v5"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/testutil"
	dto "github.com/prometheus/client_model/go"
)

func TestHTTPMetricsRecordsMatchedRoute(t *testing.T) {
	gw := newTestGateway()
	registry := prometheus.NewRegistry()
	registry.MustRegister(gw.Metrics()...)

	gw.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/healthz", nil))

	if got := testutil.ToFloat64(gw.metrics.requests.WithLabelValues(http.MethodGet, "/healthz", "200")); got != 1 {
		t.Fatalf("expected one GET /healthz 200 request, got %v", got)
	}

	observer, err := gw.metrics.duration.GetMetricWithLabelValues(http.MethodGet, "/healthz")
	if err != nil {
		t.Fatalf("get duration metric: %v", err)
	}
	histogram := &dto.Metric{}
	if err := observer.(prometheus.Histogram).Write(histogram); err != nil {
		t.Fatalf("write histogram: %v", err)
	}
	if got := histogram.GetHistogram().GetSampleCount(); got != 1 {
		t.Fatalf("expected one latency observation, got %d", got)
	}
}

func TestHTTPMetricsBoundsUnmatchedRoutes(t *testing.T) {
	gw := newTestGateway()
	registry := prometheus.NewRegistry()
	registry.MustRegister(gw.Metrics()...)

	gw.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/does/not/exist", nil))

	if got := testutil.ToFloat64(gw.metrics.requests.WithLabelValues(http.MethodGet, unmatchedRoute, "404")); got != 1 {
		t.Fatalf("expected the unmatched route label for a 404, got %v", got)
	}

	families, err := registry.Gather()
	if err != nil {
		t.Fatalf("gather metrics: %v", err)
	}
	for _, family := range families {
		if family.GetName() != "cryptoscope_gateway_http_requests_total" {
			continue
		}
		for _, metric := range family.GetMetric() {
			for _, label := range metric.GetLabel() {
				if label.GetName() == "route" && label.GetValue() == "/does/not/exist" {
					t.Fatalf("raw request path leaked into the route label")
				}
			}
		}
	}
}

func TestHTTPMetricsUsesRoutePatternForWildcard(t *testing.T) {
	metrics := newHTTPMetrics()
	router := chi.NewRouter()
	router.Use(metrics.middleware)
	router.Get("/v1/watchlists/*", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	})

	router.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/v1/watchlists/abc123", nil))

	if got := testutil.ToFloat64(metrics.requests.WithLabelValues(http.MethodGet, "/v1/watchlists/*", "204")); got != 1 {
		t.Fatalf("expected the route pattern as the label, got %v", got)
	}
}

func TestHTTPMetricsRecordsRecoveredPanicAs500(t *testing.T) {
	metrics := newHTTPMetrics()
	router := chi.NewRouter()
	router.Use(metrics.middleware)
	router.Use(RecoveryMiddleware(testLogger()))
	router.Get("/boom", func(w http.ResponseWriter, r *http.Request) {
		panic("boom")
	})

	router.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/boom", nil))

	if got := testutil.ToFloat64(metrics.requests.WithLabelValues(http.MethodGet, "/boom", "500")); got != 1 {
		t.Fatalf("expected a recovered panic to be recorded as 500, got %v", got)
	}
}
