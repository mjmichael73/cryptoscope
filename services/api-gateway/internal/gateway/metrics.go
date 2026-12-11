package gateway

import (
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/prometheus/client_golang/prometheus"
)

// unmatchedRoute bounds the route label for requests that never matched a
// registered route, so arbitrary 404 paths cannot create new time series.
const unmatchedRoute = "unmatched"

// httpMetrics instruments the gateway's HTTP surface. Routes are labeled with
// the chi route pattern (for example "/v1/watchlists/*") rather than the raw
// path so the label set stays bounded.
type httpMetrics struct {
	requests *prometheus.CounterVec
	duration *prometheus.HistogramVec
}

func newHTTPMetrics() *httpMetrics {
	return &httpMetrics{
		requests: prometheus.NewCounterVec(prometheus.CounterOpts{
			Namespace: "cryptoscope",
			Subsystem: "gateway",
			Name:      "http_requests_total",
			Help:      "HTTP requests handled by the API gateway, by method, route pattern, and status code.",
		}, []string{"method", "route", "status"}),
		duration: prometheus.NewHistogramVec(prometheus.HistogramOpts{
			Namespace: "cryptoscope",
			Subsystem: "gateway",
			Name:      "http_request_duration_seconds",
			Help:      "HTTP request latency at the API gateway, by method and route pattern.",
			// The buckets include the 150 ms p95 target from
			// docs/operations.md so the SLO threshold is directly readable
			// from the histogram.
			Buckets: []float64{0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.2, 0.25, 0.5, 1, 2.5, 5, 10},
		}, []string{"method", "route"}),
	}
}

// collectors returns the instruments so the service can register them with its
// metrics registry.
func (m *httpMetrics) collectors() []prometheus.Collector {
	return []prometheus.Collector{m.requests, m.duration}
}

// middleware records one request count and one latency observation per
// request. It is registered outermost so a recovered panic is recorded with
// its 500 response rather than as a success.
func (m *httpMetrics) middleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		rw := &responseWriter{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(rw, r)

		route := unmatchedRoute
		if rctx := chi.RouteContext(r.Context()); rctx != nil {
			if pattern := rctx.RoutePattern(); pattern != "" {
				route = pattern
			}
		}
		m.requests.WithLabelValues(r.Method, route, strconv.Itoa(rw.status)).Inc()
		m.duration.WithLabelValues(r.Method, route).Observe(time.Since(start).Seconds())
	})
}

// Metrics returns the gateway's Prometheus collectors so the caller can
// register them with the service's metrics registry.
func (g *Gateway) Metrics() []prometheus.Collector {
	return g.metrics.collectors()
}
