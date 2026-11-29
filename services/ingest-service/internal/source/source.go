// Package source contains the public market data clients.
//
// Each source knows how to reach one public API and map its response into the
// common domain.Tick. The APIs used here need no key and no authentication.
package source

import (
	"context"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// Miss reasons explain why a requested symbol produced no tick. They are
// stable labels on the coverage metric, so keep them short.
const (
	// ReasonNotListed means the provider answered successfully but had no
	// price for the symbol.
	ReasonNotListed = "not_listed"
	// ReasonUnparsablePrice means the provider returned a price that could not
	// be parsed as a number.
	ReasonUnparsablePrice = "unparsable_price"
	// ReasonUnsupportedSymbol means the configured symbol cannot be mapped to
	// a product this source trades.
	ReasonUnsupportedSymbol = "unsupported_symbol"
	// ReasonRequestFailed means the per-symbol request itself failed.
	ReasonRequestFailed = "request_failed"
)

// SymbolMiss records a requested symbol that produced no tick and why.
type SymbolMiss struct {
	Symbol string
	Reason string
}

// SymbolGap records trades a provider could not return in one poll because a
// burst exceeded the page size. The tick still reports what it saw; the gap is
// logged so an operator can tell an under-counted bar from a quiet market.
type SymbolGap struct {
	Symbol       string
	MissedTrades int64
}

// FetchResult is the outcome of one provider poll. A source may return fewer
// ticks than requested when a symbol is missing, unparsable, or unsupported;
// Misses makes that partial coverage explicit instead of indistinguishable
// from a healthy empty batch.
type FetchResult struct {
	Ticks  []domain.Tick
	Misses []SymbolMiss
	// TradeGaps records symbols whose trade burst was larger than one page.
	TradeGaps []SymbolGap
	// Warnings records non-fatal problems such as a cursor that could not be
	// persisted. The poll still produced its ticks; the scheduler logs each
	// warning so a broken cursor store does not go unnoticed.
	Warnings []string
}

// MissingSymbols returns the symbols that produced no tick.
func (r FetchResult) MissingSymbols() []string {
	if len(r.Misses) == 0 {
		return nil
	}
	out := make([]string, 0, len(r.Misses))
	for _, miss := range r.Misses {
		out = append(out, miss.Symbol)
	}
	return out
}

// Source fetches the latest ticks for a set of symbols from one provider.
type Source interface {
	// Name identifies the provider, for example "binance".
	Name() string
	// Fetch returns the latest tick for each requested symbol and reports the
	// symbols it could not price. A whole-provider failure is returned as an
	// error; per-symbol failures are reported in the result instead.
	Fetch(ctx context.Context, symbols []string) (FetchResult, error)
}
