package pipeline

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/coverage"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
)

// FetcherMetrics records what each provider poll returned. It is satisfied by
// *telemetry.Recorder and may be nil when metrics are not wired.
type FetcherMetrics interface {
	RecordFetch(source string, requested int, fetched, missing []string, err error)
}

// Scheduler polls each source on a fixed interval and feeds the results into
// the pipeline. It is the top level loop of the service.
type Scheduler struct {
	sources  []source.Source
	symbols  []string
	interval time.Duration
	pipeline *Pipeline
	metrics  FetcherMetrics
	logger   *slog.Logger
	// coverage persists the last outcome per (source, symbol) so the current
	// coverage state survives a restart. Optional: nil disables persistence.
	coverage coverage.Store
	now      func() time.Time
}

// NewScheduler builds a Scheduler. metrics may be nil.
func NewScheduler(sources []source.Source, symbols []string, interval time.Duration, pipeline *Pipeline, metrics FetcherMetrics, logger *slog.Logger) *Scheduler {
	return &Scheduler{
		sources:  sources,
		symbols:  symbols,
		interval: interval,
		pipeline: pipeline,
		metrics:  metrics,
		logger:   logger,
		now:      time.Now,
	}
}

// SetCoverageStore enables persistent per-symbol coverage snapshots. A store
// failure is logged and never fails the poll that produced the outcome.
func (s *Scheduler) SetCoverageStore(store coverage.Store) {
	s.coverage = store
}

// Run polls until the context is cancelled. Each tick of the timer polls every
// source; a failing source is logged and skipped rather than stopping the loop.
func (s *Scheduler) Run(ctx context.Context) error {
	ticker := time.NewTicker(s.interval)
	defer ticker.Stop()

	s.pollOnce(ctx)
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-ticker.C:
			s.pollOnce(ctx)
		}
	}
}

func (s *Scheduler) pollOnce(ctx context.Context) {
	requested := len(s.symbols)
	for _, src := range s.sources {
		result, err := src.Fetch(ctx, s.symbols)
		if err != nil {
			s.logger.Warn("source fetch failed",
				slog.String("source", src.Name()),
				slog.Int("requested", requested),
				slog.String("error", err.Error()),
			)
			// A whole-source failure misses every requested symbol; both the
			// metrics snapshot and the persistent store should say so.
			s.recordFetch(src.Name(), requested, nil, s.symbols, err)
			s.recordCoverage(ctx, src.Name(), nil, nil, err)
			continue
		}

		fetched := fetchedSymbols(s.symbols, result.MissingSymbols())
		s.recordFetch(src.Name(), requested, fetched, result.MissingSymbols(), nil)
		s.recordCoverage(ctx, src.Name(), fetched, result.Misses, nil)
		s.logCoverage(src.Name(), requested, result)
		s.logTradeGaps(src.Name(), result)
		s.logWarnings(src.Name(), result)

		if _, err := s.pipeline.Process(ctx, result.Ticks); err != nil {
			s.logger.Error("pipeline process failed",
				slog.String("source", src.Name()),
				slog.String("error", err.Error()),
			)
		}
	}
}

// logCoverage makes a short or empty batch distinguishable from a healthy one.
// A poll that returns fewer ticks than configured is warned about with the
// symbols and reasons, so an operator can see which series went dark.
func (s *Scheduler) logCoverage(sourceName string, requested int, result source.FetchResult) {
	switch {
	case len(result.Ticks) == 0:
		s.logger.Warn("source returned no ticks",
			slog.String("source", sourceName),
			slog.Int("requested", requested),
			slog.Any("misses", describeMisses(result.Misses)),
		)
	case len(result.Misses) > 0:
		s.logger.Warn("source returned partial coverage",
			slog.String("source", sourceName),
			slog.Int("requested", requested),
			slog.Int("fetched", len(result.Ticks)),
			slog.Any("misses", describeMisses(result.Misses)),
		)
	}
}

// logTradeGaps warns when a trade burst exceeded the provider's page, because
// the resulting candle under-counts volume for that interval.
func (s *Scheduler) logTradeGaps(sourceName string, result source.FetchResult) {
	for _, gap := range result.TradeGaps {
		s.logger.Warn("trade burst exceeded one page, volume under-counted",
			slog.String("source", sourceName),
			slog.String("symbol", gap.Symbol),
			slog.Int64("missed_trades", gap.MissedTrades),
		)
	}
}

// logWarnings surfaces non-fatal problems such as a cursor that could not be
// persisted. The poll still published its ticks, so this is a warning rather
// than a failure, but a broken cursor store must not be silent.
func (s *Scheduler) logWarnings(sourceName string, result source.FetchResult) {
	for _, warning := range result.Warnings {
		s.logger.Warn("ingest poll warning",
			slog.String("source", sourceName),
			slog.String("warning", warning),
		)
	}
}

func (s *Scheduler) recordFetch(sourceName string, requested int, fetched, missing []string, err error) {
	if s.metrics == nil {
		return
	}
	s.metrics.RecordFetch(sourceName, requested, fetched, missing, err)
}

// recordCoverage persists the poll outcome per requested symbol. Fetched
// symbols are covered; missed symbols carry their reason, and a whole-source
// error marks every requested symbol missing with request_failed.
func (s *Scheduler) recordCoverage(ctx context.Context, sourceName string, fetched []string, misses []source.SymbolMiss, err error) {
	if s.coverage == nil {
		return
	}
	at := s.now()
	for _, symbol := range fetched {
		s.storeCoverage(ctx, sourceName, symbol, coverage.StatusOK, "", at)
	}
	if err != nil {
		for _, symbol := range s.symbols {
			s.storeCoverage(ctx, sourceName, symbol, coverage.StatusMissing, source.ReasonRequestFailed, at)
		}
		return
	}
	for _, miss := range misses {
		s.storeCoverage(ctx, sourceName, miss.Symbol, coverage.StatusMissing, miss.Reason, at)
	}
}

func (s *Scheduler) storeCoverage(ctx context.Context, sourceName, symbol, status, reason string, at time.Time) {
	if err := s.coverage.Record(ctx, sourceName, symbol, status, reason, at); err != nil {
		s.logger.Warn("coverage snapshot write failed",
			slog.String("source", sourceName),
			slog.String("symbol", symbol),
			slog.String("error", err.Error()),
		)
	}
}

// fetchedSymbols returns the requested symbols a poll did not report missing.
// It is keyed on the requested names (not tick symbols) so a Coinbase tick
// priced as BTCUSD still marks the requested BTCUSDT coverage as covered.
func fetchedSymbols(requested, missing []string) []string {
	missed := make(map[string]struct{}, len(missing))
	for _, symbol := range missing {
		missed[symbol] = struct{}{}
	}
	fetched := make([]string, 0, len(requested))
	for _, symbol := range requested {
		if _, ok := missed[symbol]; !ok {
			fetched = append(fetched, symbol)
		}
	}
	return fetched
}

func describeMisses(misses []source.SymbolMiss) []string {
	if len(misses) == 0 {
		return nil
	}
	out := make([]string, 0, len(misses))
	for _, miss := range misses {
		out = append(out, fmt.Sprintf("%s(%s)", miss.Symbol, miss.Reason))
	}
	return out
}
