# stream-processor Refactor Implementation Plan (B3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up stream-processor and lift it off the program's lowest coverage (44.5%) by testing the store adapters against real services and the consumer loop through interfaces.

**Architecture:** The ETL and aggregator packages are already well tested and clean; the untested weight is `internal/store` (ClickHouse and Mongo adapters, 0%) and `cmd/processor/main.go` (the consumer loop, 0%). The plan makes the loop injectable, tests the adapters against ClickHouse and MongoDB services in the test stack, and replaces the nine-parameter `etl.New` with an options struct.

**Tech Stack:** Go 1.25, ClickHouse 24.3, MongoDB 7, Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public API, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- One commit per green batch.
- Coverage must not regress below the area baseline: stream-processor 44.5%.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.
- The masked `go tool cover` pipeline in `test-processor` is fixed in this batch.

## Review Focus

- A tick whose candle write fails is redelivered, and the aggregator is restored so the rollover tick is not folded into the next bar.
- The processor commits a Kafka offset only after the handler succeeded.
- ClickHouse writes stay idempotent for a repeated candle (ReplacingMergeTree key) and a repeated large print.
- The archived document keeps the tick's fields and its large prints.
- Intervals outside `IntervalMs` are still ignored by the aggregator.

---

### Task 1: Guard the test-processor coverage pipeline

**Files:**
- Modify: `docker-compose.tests.yml` (`test-processor` entrypoint)

- [ ] **Step 1: Apply the same guard used by test-ingest**

Replace the `test-processor` entrypoint command with:

```sh
        go test ./... -count=1 -coverprofile=/tmp/coverage.out || exit 1
        go tool cover -func=/tmp/coverage.out > /tmp/cover.txt || exit 1
        tail -n 1 /tmp/cover.txt
```

- [ ] **Step 2: Verify**

Run: `make test-processor`
Expected: exit 0 and a final `total: (statements) NN.N%` line at or above 44.5%.

### Task 2: Make the consumer loop testable

**Files:**
- Modify: `services/stream-processor/cmd/processor/main.go`
- Test: `services/stream-processor/cmd/processor/main_test.go`

**Interfaces:**
- Produces:

```go
type messageConsumer interface {
	Fetch(ctx context.Context) (kafka.Message, error)
	Commit(ctx context.Context, msg kafka.Message) error
}

type messageHandler interface {
	Handle(ctx context.Context, msg domain.Message) error
}

func run(ctx context.Context, consumer messageConsumer, proc messageHandler, logger *slog.Logger) error
```

- [ ] **Step 1: Write the failing tests**

With fakes in `main_test.go`:
- `TestRunCommitsOnlyHandledMessages`: two queued messages, the first handler call errors and the second succeeds, then `Fetch` returns an error. The fake consumer's committed list must contain only the second message, and `run` returns the fetch error.
- `TestRunReturnsFetchError`: no messages, `Fetch` returns `context.Canceled` → `run` returns it.
- `TestRunKeepsGoingAfterCommitFailure`: one message handled, `Commit` errors, next `Fetch` errors → the message was attempted once and `run` returns the fetch error (not the commit error).

- [ ] **Step 2: Run to verify RED**

Run: `make test-processor`
Expected: build failure (the fakes do not satisfy `*kafka.Consumer` / `*etl.Processor`).

- [ ] **Step 3: Implement the interfaces**

Change `run`'s signature and keep its body identical; `main` passes the real `consumer` and `proc`.

- [ ] **Step 4: Run to verify GREEN**

Run: `make test-processor`
Expected: PASS.

### Task 3: An options struct for the ETL processor

**Files:**
- Modify: `services/stream-processor/internal/etl/etl.go`
- Modify: `services/stream-processor/cmd/processor/main.go`
- Test: `services/stream-processor/internal/etl/etl_test.go` (helpers only)

**Interfaces:**
- Produces:

```go
type Options struct {
	Aggregator  *aggregate.Aggregator
	Archive     store.RawArchive
	Candles     store.CandleStore
	Prints      store.LargePrintStore
	Publisher   store.EventPublisher
	DeadLetters store.DeadLetterPublisher
	EventsTopic string
	TenantID    string
	Logger      *slog.Logger
}

func New(opts Options) *Processor
```

- [ ] **Step 1: Migrate the test helpers first**

Update `newProcessor`, `newProcessorWithDeadLetters`, `newProcessorWithPrints`, `newProcessorIntervals` in `etl_test.go` to build `Options`. Run `make test-processor` → expected RED (compile error against the current `New`).

- [ ] **Step 2: Implement**

Replace the nine-parameter `New` with the options struct and update `main.go`'s call with field names.

- [ ] **Step 3: Run**

Run: `make test-processor`
Expected: exit 0; every existing ETL test unchanged and passing.

### Task 4: Store adapters tested against real services

**Files:**
- Modify: `docker-compose.tests.yml` (`test-processor` environment and dependencies; new `mongo` service)
- Test: `services/stream-processor/internal/store/store_integration_test.go`

**Interfaces:**
- Consumes: `NewClickHouseCandles(ctx, addr, database, user, password)`, `(*ClickHouseCandles).SaveCandles`, `(*ClickHouseCandles).SaveLargePrints`, `NewMongoArchive(ctx, uri, database)`, `(*MongoArchive).SaveTick`.
- Produces: tests that skip when `CLICKHOUSE_ADDR` or `MONGO_URI` is unset.

- [ ] **Step 1: Add the services to the test stack**

In `docker-compose.tests.yml`:

```yaml
  mongo:
    image: mongo:7
    healthcheck:
      test: ["CMD", "mongosh", "--quiet", "--eval", "db.adminCommand('ping').ok"]
      interval: 5s
      timeout: 5s
      retries: 20
```

and on `test-processor`:

```yaml
    environment:
      CLICKHOUSE_ADDR: clickhouse-test:9000
      CLICKHOUSE_DB: default
      CLICKHOUSE_USER: cryptoscope
      CLICKHOUSE_PASSWORD: cryptoscope
      MONGO_URI: mongodb://mongo:27017
      MONGO_DB: cryptoscope_processor_test
    depends_on:
      clickhouse-test:
        condition: service_healthy
      mongo:
        condition: service_healthy
```

- [ ] **Step 2: Write the ClickHouse test**

`TestClickHouseCandlesRoundTrip`: skip without `CLICKHOUSE_ADDR`; build the store; a tenant and symbol unique to the run (timestamp suffix); `SaveCandles` one candle; read it back through `store.conn.QueryRow` and assert OHLCV, buy volume, and trade count. Then save the same candle again with a changed close and assert `SELECT close ... FINAL` returns the newer row (idempotent replace). `TestClickHouseLargePrintsRoundTrip`: `SaveLargePrints` two prints and count them back.

- [ ] **Step 3: Write the Mongo test**

`TestMongoArchiveSavesTick`: skip without `MONGO_URI`; build the archive; `SaveTick` a tick with one large print under a unique tenant; count the matching documents in `archive.collection` and assert the stored document's symbol, price, and print size.

- [ ] **Step 4: Run**

Run: `make test-processor`
Expected: exit 0; ClickHouse and Mongo tests pass (not skipped) in the stack; store coverage rises from 0% and the service total rises well above 44.5%.

### Task 5: Verify and commit

- [ ] **Step 1: Full suite**

Run: `make test`
Expected: exit 0; stream-processor at or above 44.5% (record the actual number), no other area below its baseline.

- [ ] **Step 2: Lint**

Run: `make lint-go`
Expected: exit 0.

- [ ] **Step 3: Record coverage**

Append a `## Coverage after B3 (recorded <date>)` table with the per-package numbers and the service total next to the 44.5% baseline.

- [ ] **Step 4: Commit**

```bash
git add services/stream-processor docker-compose.tests.yml docs/superpowers/plans/2026-12-11-stream-processor.md
git commit -m "refactor(processor): make the consumer loop injectable and test the store adapters"
```

## Coverage after B3 (recorded 2026-12-12)

| Package | Coverage |
| --- | --- |
| cmd/processor | 15.9% (run loop covered; main wiring not) |
| internal/aggregate | 83.0% |
| internal/config | 100% |
| internal/etl | 100% |
| internal/store | 75.0% (was 0%; ClickHouse + Mongo round trips) |
| **service total** | **65.1%** (baseline 44.5%) |

Note: the store tests need the ClickHouse and MongoDB services from the test stack; they skip outside it.
