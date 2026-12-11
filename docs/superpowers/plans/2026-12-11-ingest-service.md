# ingest-service Refactor Implementation Plan (B2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up and test ingest-service without changing its behavior, and move the market-symbol registry out of `main` so it can be tested.

**Architecture:** Extract the cursor bookkeeping the two REST sources copy, the reconnect loop the two WebSocket streams copy, and the symbol registry embedded in `cmd/ingest/main.go`. Simplify the Coinbase product mapping and the config's production check. Keep the source/pipeline/cursor packages' public shapes stable except for the new internal helpers.

**Tech Stack:** Go 1.25, Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public API, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- One commit per green batch.
- Coverage must not regress below the area baseline: ingest-service 73.7%.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.
- The masked `go tool cover` pipeline in `test-ingest` is fixed in this batch (review follow-up).

## Review Focus

- `Binance` and `Coinbase` still seed from the newest page on a fresh series and never re-count trades across a restart.
- A cursor store failure stays a warning on `FetchResult`, never a poll failure.
- The Binance stream still splits large symbol sets across connections and reconnects with backoff.
- A symbol added to the Redis registry set still restarts ingestion with the new set.
- `config.Validate` still rejects insecure production settings with the same messages.

---

### Task 1: Fix the masked cover pipeline in test-ingest

**Files:**
- Modify: `docker-compose.tests.yml` (`test-ingest` entrypoint)

**Interfaces:**
- Consumes: `test-libs-go`'s corrected loop shape from B1.
- Produces: `test-ingest` fails when `go tool cover` fails.

- [ ] **Step 1: Apply the same guard the libs loop uses**

Replace the `test-ingest` entrypoint command with:

```sh
        go test ./... -count=1 -coverprofile=/tmp/coverage.out || exit 1
        go tool cover -func=/tmp/coverage.out > /tmp/cover.txt || exit 1
        tail -n 1 /tmp/cover.txt
```

- [ ] **Step 2: Verify**

Run: `make test-ingest`
Expected: exit 0 and a final `total: (statements) NN.N%` line at or above 73.7%.

### Task 2: One cursor tracker for the REST sources

**Files:**
- Create: `services/ingest-service/internal/source/cursor_tracker.go`
- Test: `services/ingest-service/internal/source/cursor_tracker_test.go`
- Modify: `services/ingest-service/internal/source/binance.go`
- Modify: `services/ingest-service/internal/source/coinbase.go`

**Interfaces:**
- Produces:

```go
type cursorTracker struct { /* source string, cursors map[string]int64, seeded map[string]bool, store cursor.Store */ }
func newCursorTracker(source string, store cursor.Store) *cursorTracker
func (t *cursorTracker) resume(ctx context.Context, key string, result *FetchResult) (value int64, found bool)
func (t *cursorTracker) isSeeded(key string) bool
func (t *cursorTracker) markSeeded(key string, value int64)
func (t *cursorTracker) current(key string) int64
func (t *cursorTracker) advance(ctx context.Context, key string, value int64, result *FetchResult)
func (t *cursorTracker) advanceIfNewer(ctx context.Context, key string, value int64, result *FetchResult) bool
```

- Consumes: `cursor.Store` (`Load`/`Save`) and `FetchResult.Warnings`.

- [ ] **Step 1: Write the failing tests**

In `cursor_tracker_test.go` (package `source`), with a `fakeStore` implementing `cursor.Store` that records saves and can return a configured value or error:
- `TestCursorTrackerResume`: store returns (42, true) → resume returns (42, true) and `isSeeded` is true.
- `TestCursorTrackerResumeWithoutStore`: nil store → (0, false).
- `TestCursorTrackerResumeStoreErrorIsWarning`: store errors → (0, false) and `len(result.Warnings) == 1`.
- `TestCursorTrackerAdvancePersists`: `advance(ctx, "BTC", 7, &result)` → `current("BTC") == 7` and the fake saved 7 with source "binance".
- `TestCursorTrackerAdvanceStoreErrorIsWarning`: failing save → warnings length 1, current still 7.
- `TestCursorTrackerAdvanceIfNewer`: value 5 then 3 → stays 5 with one save; 3 then 5 → moves to 5.

- [ ] **Step 2: Run to verify RED**

Run: `make test-ingest`
Expected: build failure `undefined: newCursorTracker`.

- [ ] **Step 3: Implement the tracker**

Field-for-field the behavior the two sources have today: `resume` returns the stored value and marks the series seeded; a store error is appended to `result.Warnings` and treated as absent; `advance` writes the value and persists it (a save error becomes a warning); `advanceIfNewer` only persists when the value is greater than the current cursor and returns whether it moved.

- [ ] **Step 4: Run to verify GREEN**

Run: `make test-ingest`
Expected: PASS.

- [ ] **Step 5: Migrate both sources**

Replace `Binance.cursors`, `Binance.seeded`, `resumeCursor`, `saveCursor` with a `cursors *cursorTracker` built in `NewBinanceWithCursors(baseURL, store)`; do the same for `Coinbase`. The `Fetch`/`fetchSymbol`/`fetchProduct` control flow stays as it is, reading `b.cursors.current(symbol)`, `b.cursors.isSeeded(symbol)`, and so on. Binance's unconditional advance keeps using `advance`; Coinbase's monotonic update uses `advanceIfNewer`.

- [ ] **Step 6: Run the whole service suite**

Run: `make test-ingest`
Expected: exit 0; all existing `binance_test.go`, `coinbase_test.go`, `cursor_test.go` tests still pass; coverage at or above baseline.

### Task 3: One reconnect loop for the WebSocket streams

**Files:**
- Modify: `services/ingest-service/internal/source/ws.go`
- Modify: `services/ingest-service/internal/source/binance_ws.go`
- Modify: `services/ingest-service/internal/source/coinbase_ws.go`
- Test: `services/ingest-service/internal/source/ws_test.go`

**Interfaces:**
- Produces:

```go
// runReconnectLoop keeps one connection alive until ctx ends.
func runReconnectLoop(
	ctx context.Context,
	logger *slog.Logger,
	message string,
	attrs []any,
	backoffBase, backoffMax time.Duration,
	consume func(context.Context) error,
	flush func(context.Context),
) error
```

- [ ] **Step 1: Write the failing test**

In `ws_test.go`: `TestRunReconnectLoopRetriesUntilCancelled` starts the loop with a `consume` that returns an error immediately and counts calls, a `flush` that counts calls, `backoffBase` 1ms and `backoffMax` 2ms; cancel the context after the counter reaches 3; assert the loop returned `context.Canceled`, `consume` ran at least 3 times and `flush` at least 3 times.

- [ ] **Step 2: Run to verify RED**

Run: `make test-ingest`
Expected: `undefined: runReconnectLoop`.

- [ ] **Step 3: Implement and migrate**

The body is `binance_ws.go`'s `runChunk` loop generalised: stop when `ctx.Err() != nil`, run `consume`, call `flush`, stop again if the context ended, increment the attempt, sleep `reconnectDelay(attempt, backoffBase, backoffMax)`, and log `message` with `attrs` at Warn. `runChunk` becomes a call with `message: "binance trade stream disconnected, reconnecting"` and `attrs: []any{slog.Int("symbols", len(symbols))}`; Coinbase's loop becomes a call with `"coinbase trade stream disconnected, reconnecting"` and `[]any{slog.Int("products", len(products))}`. Each call keeps its existing error log line for the `err.Error()` attribute.

- [ ] **Step 4: Run the whole service suite**

Run: `make test-ingest`
Expected: exit 0; existing stream tests pass.

### Task 4: Move the symbol registry out of main

**Files:**
- Create: `services/ingest-service/internal/registry/registry.go`
- Test: `services/ingest-service/internal/registry/registry_test.go`
- Modify: `services/ingest-service/cmd/ingest/main.go`

**Interfaces:**
- Produces:

```go
const RegisteredSymbolsKey = "cryptoscope:ingest:registered_symbols"

func Normalize(values []string) []string
func Same(left, right []string) bool

type SetStore interface {
	Add(ctx context.Context, key string, members ...string) error
	Members(ctx context.Context, key string) ([]string, error)
}

type RedisSet struct{ Client *redis.Client }
func (r RedisSet) Add(ctx context.Context, key string, members ...string) error
func (r RedisSet) Members(ctx context.Context, key string) ([]string, error)

type Registry struct{ /* store SetStore, defaults []string */ }
func New(store SetStore, defaults []string) *Registry
func (r *Registry) Seed(ctx context.Context, symbols []string) error
func (r *Registry) Load(ctx context.Context) []string
func (r *Registry) Read(ctx context.Context) ([]string, error)
func (r *Registry) Run(ctx context.Context, logger *slog.Logger, refresh time.Duration, run func(context.Context, []string) error) error
```

- [ ] **Step 1: Write the failing tests**

With a `fakeSet` (map-backed, can fail on demand and can change between reads):
- `TestNormalize`: `[" ethusdt ", "BTCUSDT", "", "btcusdt", "ETHUSDT"]` → `["BTCUSDT", "ETHUSDT"]`.
- `TestSame`: equal slices true, order-insensitive input is not required (both sides are normalized), different lengths false.
- `TestRegistryReadMergesDefaults`: defaults `["BTCUSDT"]`, store has `["ETHUSDT", "btcusdt"]` → `["BTCUSDT", "ETHUSDT"]`.
- `TestRegistryLoadFallsBackOnError`: failing store → normalized defaults.
- `TestRegistrySeedAddsSymbols`: Seed writes each symbol through Add.
- `TestRegistryRunRestartsOnSymbolChange`: `refresh` 5ms, fake store returns `["BTCUSDT"]` then `["BTCUSDT","SOLUSDT"]`; `run` records its symbol argument and returns when its context is cancelled; assert the second call received the updated set and the loop returned `context.Canceled` after cancelling.

- [ ] **Step 2: Run to verify RED**

Run: `make test-ingest`
Expected: build failure in the new test file (`undefined: New` etc.).

- [ ] **Step 3: Implement the registry**

Move `registeredSymbolsKey`, `loadRegisteredSymbols`, `readRegisteredSymbols`, `normalizeSymbols`, `sameSymbols` and the restart loop from `main.go` verbatim in behavior, with `refresh` as a parameter (main passes `5 * time.Second`) and the Redis client wrapped by `RedisSet`.

- [ ] **Step 4: Rewire main**

`main.go` keeps `cfg`, wiring, and the two `runWithRegisteredSymbols` call sites, now `registry.New(registry.RedisSet{Client: redisClient}, cfg.Symbols)` plus `.Seed(ctx, cfg.Symbols)` where the `SAdd` loop was, and `.Run(ctx, logger, 5*time.Second, func(runCtx, symbols) error {...})`.

- [ ] **Step 5: Run the whole service suite**

Run: `make test-ingest`
Expected: exit 0; `cmd/ingest` is no longer the untested hole (its logic now lives in the tested registry package).

### Task 5: Use the shared production check in config

**Files:**
- Modify: `services/ingest-service/internal/config/config.go`
- Test: `services/ingest-service/internal/config/config_test.go`
- Modify: `services/ingest-service/cmd/ingest/main.go`

**Interfaces:**
- Produces: `func (c Config) Validate() error` (the `environment string` parameter is removed).

- [ ] **Step 1: Update the tests first**

Change every `Validate("production")` / `Validate("staging")` call to `t.Setenv("CRYPTOSCOPE_ENV", ...)` followed by `Validate()`. Keep the exact expected messages.
Run: `make test-ingest` → expected RED (signature mismatch).

- [ ] **Step 2: Implement**

`Validate` starts with `if !shared.IsProduction() { return nil }` and keeps the same three checks and messages. `main.go` calls `cfg.Validate()`.

- [ ] **Step 3: Run**

Run: `make test-ingest`
Expected: exit 0.

### Task 6: Simplify the Coinbase product mapping

**Files:**
- Modify: `services/ingest-service/internal/source/coinbase.go`

- [ ] **Step 1: Pin the current mapping with a table test**

Add to `coinbase_test.go`:

```go
func TestToProduct(t *testing.T) {
	cases := map[string]string{
		"BTCUSDT": "BTC-USD",
		"BTCUSD":  "BTC-USD",
		"ETHBTC":  "",
		"USDT":    "-USD", // degenerate input: unchanged from today's behavior
		"USD":     "-USD",
	}
	for in, want := range cases {
		if got := toProduct(in); got != want {
			t.Fatalf("toProduct(%q) = %q, want %q", in, got, want)
		}
	}
}
```

Run: `make test-ingest`
Expected: PASS (characterization).

- [ ] **Step 2: Collapse the branches, preserving behavior exactly**

```go
func toProduct(symbol string) string {
	base := strings.TrimSuffix(symbol, "USDT")
	if base == symbol {
		if base = strings.TrimSuffix(symbol, "USD"); base == symbol {
			return ""
		}
	}
	return base + "-USD"
}
```

- [ ] **Step 3: Re-run**

Run: `make test-ingest`
Expected: exit 0, identical behavior including the degenerate cases.

### Task 7: Fill the remaining coverage gaps

**Files:**
- Test: whichever package the coverage report shows lowest.

- [ ] **Step 1: Read the per-package coverage**

Run: `make test-ingest`, then read the per-package `coverage:` lines from the log.
Expected: every package listed.

- [ ] **Step 2: Add tests for the weakest package**

For the package with the lowest coverage, add table tests for its exported functions' error paths (for example scheduler logging branches with a nil metrics recorder and a failing coverage store, or `splitSymbols` edge cases). One test per uncovered behavior, real code, no mocks beyond the existing fakes.

- [ ] **Step 3: Re-run**

Run: `make test-ingest`
Expected: exit 0 and the service total strictly above 73.7%.

### Task 8: Verify and commit

- [ ] **Step 1: Full suite**

Run: `make test`
Expected: exit 0; ingest at or above 73.7%, no other area below its baseline.

- [ ] **Step 2: Lint**

Run: `make lint-go`
Expected: exit 0 (gofmt reports nothing, vet passes).

- [ ] **Step 3: Record coverage**

Append a `## Coverage after B2 (recorded <date>)` table with the per-package numbers and the service total next to the 73.7% baseline.

- [ ] **Step 4: Commit**

```bash
git add services/ingest-service docker-compose.tests.yml docs/superpowers/plans/2026-12-11-ingest-service.md
git commit -m "refactor(ingest): dedupe cursor and reconnect plumbing, extract symbol registry"
```

## Coverage after B2 (recorded 2026-12-12)

| Package | Coverage |
| --- | --- |
| cmd/ingest | 0.0% (main only; its logic moved to registry) |
| internal/config | 95.0% |
| internal/coverage | 97.1% |
| internal/cursor | 73.3% |
| internal/domain | 75.0% |
| internal/pipeline | 90.9% |
| internal/registry | 83.3% |
| internal/source | 85.8% |
| internal/telemetry | 100% |
| **service total** | **80.5%** (baseline 73.7%) |
