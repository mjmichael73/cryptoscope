// Package telemetry exposes the ingest service's Prometheus metrics.
//
// The metrics here make partial and empty provider polls visible. Without them
// a poll where every requested symbol failed looks the same as a healthy poll
// that simply had nothing new.
package telemetry

import (
	"time"

	"github.com/prometheus/client_golang/prometheus"
)

// Outcomes recorded in the fetch_total metric.
const (
	// OutcomeSuccess means every requested symbol produced a tick.
	OutcomeSuccess = "success"
	// OutcomePartial means the provider answered but some symbols were missing.
	OutcomePartial = "partial"
	// OutcomeEmpty means the provider answered successfully with no ticks.
	OutcomeEmpty = "empty"
	// OutcomeError means the provider request itself failed.
	OutcomeError = "error"
)

// Recorder owns the ingest-service collectors and records poll outcomes.
type Recorder struct {
	fetchTotal     *prometheus.CounterVec
	ticksFetched   *prometheus.CounterVec
	missingSymbols *prometheus.CounterVec
	lastSuccess    *prometheus.GaugeVec
	now            func() time.Time
}

// New builds a Recorder and registers its collectors on reg.
func New(reg prometheus.Registerer) *Recorder {
	r := &Recorder{
		fetchTotal: prometheus.NewCounterVec(prometheus.CounterOpts{
			Namespace: "cryptoscope",
			Subsystem: "ingest",
			Name:      "fetch_total",
			Help:      "Provider polls by source and outcome (success, partial, empty, error).",
		}, []string{"source", "outcome"}),
		ticksFetched: prometheus.NewCounterVec(prometheus.CounterOpts{
			Namespace: "cryptoscope",
			Subsystem: "ingest",
			Name:      "ticks_fetched_total",
			Help:      "Ticks returned by each provider.",
		}, []string{"source"}),
		missingSymbols: prometheus.NewCounterVec(prometheus.CounterOpts{
			Namespace: "cryptoscope",
			Subsystem: "ingest",
			Name:      "missing_symbols_total",
			Help:      "Requested symbols a provider did not price, by source and symbol.",
		}, []string{"source", "symbol"}),
		lastSuccess: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Namespace: "cryptoscope",
			Subsystem: "ingest",
			Name:      "last_success_timestamp_seconds",
			Help:      "Unix time of the last poll that returned at least one tick.",
		}, []string{"source"}),
		now: time.Now,
	}
	reg.MustRegister(r.fetchTotal, r.ticksFetched, r.missingSymbols, r.lastSuccess)
	return r
}

// RecordFetch records the outcome of one provider poll. requested is the
// number of configured symbols, fetched is the number of ticks returned, and
// missing lists the symbols that produced no tick. A nil err means the
// provider request itself succeeded, even when it returned partial data.
func (r *Recorder) RecordFetch(source string, requested, fetched int, missing []string, err error) {
	outcome := classify(requested, fetched, missing, err)
	r.fetchTotal.WithLabelValues(source, outcome).Inc()
	r.ticksFetched.WithLabelValues(source).Add(float64(fetched))
	for _, symbol := range missing {
		r.missingSymbols.WithLabelValues(source, symbol).Inc()
	}
	if err == nil && fetched > 0 {
		r.lastSuccess.WithLabelValues(source).Set(float64(r.now().Unix()))
	}
}

func classify(requested, fetched int, missing []string, err error) string {
	switch {
	case err != nil:
		return OutcomeError
	case fetched == 0:
		return OutcomeEmpty
	case fetched < requested || len(missing) > 0:
		return OutcomePartial
	default:
		return OutcomeSuccess
	}
}
