package source

import (
	"context"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
)

// cursorTracker keeps one trade cursor per provider series in memory and
// mirrors it through an optional persistent store. Both REST sources need the
// same bookkeeping: seed from the provider on a fresh series, resume after a
// restart, and never fail a poll because the store is unavailable.
type cursorTracker struct {
	source  string
	cursors map[string]int64
	seeded  map[string]bool
	store   cursor.Store
}

func newCursorTracker(source string, store cursor.Store) *cursorTracker {
	return &cursorTracker{
		source:  source,
		cursors: map[string]int64{},
		seeded:  map[string]bool{},
		store:   store,
	}
}

// resume loads a persisted cursor and marks the series seeded. A store failure
// is a warning, not a poll failure: the caller falls back to seeding.
func (t *cursorTracker) resume(ctx context.Context, key string, result *FetchResult) (int64, bool) {
	if t.store == nil {
		return 0, false
	}
	value, ok, err := t.store.Load(ctx, t.source, key)
	if err != nil {
		result.Warnings = append(result.Warnings, err.Error())
		return 0, false
	}
	if !ok {
		return 0, false
	}
	t.seeded[key] = true
	t.cursors[key] = value
	return value, true
}

// isSeeded reports whether the series has a cursor to count from.
func (t *cursorTracker) isSeeded(key string) bool {
	return t.seeded[key]
}

// markSeeded records value as the series cursor without persisting it, used
// when a fresh series seeds from the provider's newest trade.
func (t *cursorTracker) markSeeded(key string, value int64) {
	t.seeded[key] = true
	t.cursors[key] = value
}

// current returns the in-memory cursor for the series (zero when unset).
func (t *cursorTracker) current(key string) int64 {
	return t.cursors[key]
}

// advance moves the cursor to value and persists it. Non-positive values are
// kept in memory but never stored, matching the sources' existing guard.
func (t *cursorTracker) advance(ctx context.Context, key string, value int64, result *FetchResult) {
	t.cursors[key] = value
	t.persist(ctx, key, value, result)
}

// advanceIfNewer moves the cursor only when value is greater than the current
// one and reports whether it moved. It keeps the cursor monotonic when a
// lagging provider response arrives after a newer one.
func (t *cursorTracker) advanceIfNewer(ctx context.Context, key string, value int64, result *FetchResult) bool {
	if value <= t.cursors[key] {
		return false
	}
	t.cursors[key] = value
	t.persist(ctx, key, value, result)
	return true
}

func (t *cursorTracker) persist(ctx context.Context, key string, value int64, result *FetchResult) {
	if t.store == nil || value <= 0 {
		return
	}
	if err := t.store.Save(ctx, t.source, key, value); err != nil {
		result.Warnings = append(result.Warnings, err.Error())
	}
}
