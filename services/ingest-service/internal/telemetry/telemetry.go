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
	// Per-symbol snapshot gauges mirror the persistent coverage store so the
	// current state of every configured series is visible in Prometheus
	// without joining Redis: last poll time and 1 = covered, 0 = missing.
	symbolLastPoll *prometheus.GaugeVec
	symbolCovered  *prometheus.GaugeVec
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
		symbolLastPoll: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Namespace: "cryptoscope",
			Subsystem: "ingest",
			Name:      "symbol_last_poll_timestamp_seconds",
			Help:      "Unix time of the last poll that reported on this symbol, covered or missing.",
		}, []string{"source", "symbol"}),
		symbolCovered: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Namespace: "cryptoscope",
			Subsystem: "ingest",
			Name:      "symbol_covered",
			Help:      "1 when the last poll produced a tick for this symbol, 0 when it was missing.",
		}, []string{"source", "symbol"}),
		now: time.Now,
	}
	reg.MustRegister(r.fetchTotal, r.ticksFetched, r.missingSymbols, r.lastSuccess, r.symbolLastPoll, r.symbolCovered)
	return r
}

// RecordFetch records the outcome of one provider poll. requested is the
// number of configured symbols, fetched lists the symbols that produced a
// tick, and missing lists the symbols that did not. A nil err means the
// provider request itself succeeded, even when it returned partial data.
func (r *Recorder) RecordFetch(source string, requested int, fetched, missing []string, err error) {
	outcome := classify(requested, len(fetched), missing, err)
	r.fetchTotal.WithLabelValues(source, outcome).Inc()
	r.ticksFetched.WithLabelValues(source).Add(float64(len(fetched)))
	now := r.now()
	for _, symbol := range fetched {
		r.markSymbol(source, symbol, true, now)
	}
	for _, symbol := range missing {
		r.missingSymbols.WithLabelValues(source, symbol).Inc()
		r.markSymbol(source, symbol, false, now)
	}
	if err == nil && len(fetched) > 0 {
		r.lastSuccess.WithLabelValues(source).Set(float64(now.Unix()))
	}
}

// RecordStreamTick records one tick published from a WebSocket trade stream.
// Streams have no polls or misses, so coverage there is freshness only: the
// symbol's last-publish time advances and it reads as covered until it stops.
func (r *Recorder) RecordStreamTick(source, symbol string) {
	r.markSymbol(source, symbol, true, r.now())
	r.lastSuccess.WithLabelValues(source).Set(float64(r.now().Unix()))
}

func (r *Recorder) markSymbol(source, symbol string, covered bool, now time.Time) {
	r.symbolLastPoll.WithLabelValues(source, symbol).Set(float64(now.Unix()))
	value := 0.0
	if covered {
		value = 1.0
	}
	r.symbolCovered.WithLabelValues(source, symbol).Set(value)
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
