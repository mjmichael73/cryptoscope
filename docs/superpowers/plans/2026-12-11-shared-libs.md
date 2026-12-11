# Shared Libs Refactor Implementation Plan (B1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up and test the shared Go and Python libraries without changing any exported behavior, and close the libs/go gaps found in the B0 survey.

**Architecture:** Behavior-preserving refactor of `libs/go` (one module, packages config, healthcheck, idempotency, kafka, logging, metrics, ratelimit, tenant, tracing) and `libs/python/cryptoscope_shared`. Duplicated secret-file logic moves into `config`, Redis-backed packages gain real tests against a Redis service in the test stack, `healthcheck` finally runs in the libs loop, and Python indicator math gets one implementation.

**Tech Stack:** Go 1.25, Python 3.12, Redis 7 (test-only service), Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public API, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- One commit per green batch.
- Coverage must not regress below the area baseline in any batch.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make` or `docker compose -f docker-compose.tests.yml`.
- Baseline (B0): libs/go per module config 87.5% · idempotency 4.0% · kafka 63.0% · logging 100% · metrics 55.6% · ratelimit 16.7% · tenant 100% · tracing 85.7% (healthcheck was never run) · libs/python 92%.

## Review Focus

- A libs/go module with no tests must fail the loop instead of exiting 0 without a total line.
- `GetenvSecret` keeps panicking (not returning) on a missing production secret file, and its message stays the same.
- `kafka.LoadClientConfig` keeps returning errors (not panicking) for missing production Kafka secrets.
- Redis-backed tests skip cleanly when `REDIS_ADDR` is unset, so plain `go test` in a module still works.
- `rsi()` and `rsi_series()` cannot disagree after the dedup.

---

### Task 1: Test harness honesty

**Files:**
- Modify: `docker-compose.tests.yml` (`test-libs-go` entrypoint, `test-libs-python` entrypoint)
- Modify: `Dockerfile.test.python` (ENV block)

**Interfaces:**
- Consumes: the B0 coverage commands.
- Produces: the `test-libs-go` loop runs every module including `healthcheck`, fails when `go tool cover` fails, and Python coverage data lands in `/tmp` instead of the bind-mounted source tree.

- [ ] **Step 1: Make the libs loop run healthcheck and fail on cover errors**

In `docker-compose.tests.yml`, replace the `test-libs-go` loop body with:

```sh
        for mod in config healthcheck idempotency kafka logging metrics ratelimit tenant tracing; do
          echo "==> testing libs/go/$$mod"
          cd /app/libs/go/$$mod || exit 1
          go test ./... -count=1 -coverprofile=/tmp/coverage.out || exit 1
          go tool cover -func=/tmp/coverage.out > /tmp/cover.txt && tail -n 1 /tmp/cover.txt || exit 1
        done
```

- [ ] **Step 2: Move Python coverage data out of the source tree**

In `Dockerfile.test.python`, extend the existing ENV block with `COVERAGE_FILE=/tmp/.coverage`.
In the `test-libs-python` entrypoint, start the final line with the same variable: `COVERAGE_FILE=/tmp/.coverage exec python -m pytest ...` is invalid shell; instead add `export COVERAGE_FILE=/tmp/.coverage` before `exec python -m pytest -v --cov=cryptoscope_shared --cov-report=term-missing`.

- [ ] **Step 3: Verify the Go loop**

Run: `make test-libs-go`
Expected: exit 0; `==> testing libs/go/healthcheck` appears with its own `total: (statements) NN.N%` line.

- [ ] **Step 4: Verify a masked cover failure now fails**

Run: `docker compose -f docker-compose.tests.yml run --rm --entrypoint sh test-libs-go -c 'go tool cover -func=/dev/null > /tmp/cover.txt && tail -n 1 /tmp/cover.txt || exit 1'`
Expected: non-zero exit (before the fix, the `tail` pipeline would have exited 0).

- [ ] **Step 5: Verify Python coverage data location**

Run: `make test-query` then `ls -l services/query-service/.coverage`
Expected: exit 0; the `.coverage` file's mtime is unchanged (new runs write `/tmp/.coverage` inside the container).

### Task 2: One secret-file reader for the Go libs

**Files:**
- Modify: `libs/go/config/config.go`
- Test: `libs/go/config/config_test.go`
- Modify: `libs/go/kafka/kafka.go`
- Test: `libs/go/kafka/kafka_test.go`

**Interfaces:**
- Produces: `func IsProduction() bool` and `func ReadSecret(key string) (value string, found bool, err error)` in package `config`.
- Consumes: `config.GetenvSecret(key, fallback string) string`, `kafka.LoadClientConfig() (ClientConfig, error)`.

- [ ] **Step 1: Write the failing config tests**

Add to `libs/go/config/config_test.go`:

```go
func TestIsProduction(t *testing.T) {
	t.Setenv("CRYPTOSCOPE_ENV", " production ")
	if !IsProduction() {
		t.Fatal("expected trimmed, case-insensitive production detection")
	}
	t.Setenv("CRYPTOSCOPE_ENV", "staging")
	if IsProduction() {
		t.Fatal("staging must not count as production")
	}
}

func TestReadSecret(t *testing.T) {
	t.Setenv("TEST_SECRET_FILE", "")
	if _, found, err := ReadSecret("TEST_SECRET"); found || err != nil {
		t.Fatalf("unset file should report not found without error, got found=%v err=%v", found, err)
	}

	path := filepath.Join(t.TempDir(), "secret")
	if err := os.WriteFile(path, []byte("hunter2\r\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("TEST_SECRET_FILE", path)
	value, found, err := ReadSecret("TEST_SECRET")
	if err != nil || !found || value != "hunter2" {
		t.Fatalf("expected trimmed file value, got %q found=%v err=%v", value, found, err)
	}

	if err := os.WriteFile(path, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := ReadSecret("TEST_SECRET"); err == nil {
		t.Fatal("an empty secret file must be an error")
	}
}

func TestGetenvSecretPanicsWithoutFileInProduction(t *testing.T) {
	t.Setenv("CRYPTOSCOPE_ENV", "production")
	t.Setenv("TEST_SECRET_FILE", "")
	defer func() {
		if recover() == nil {
			t.Fatal("expected GetenvSecret to panic when production has no secret file")
		}
	}()
	GetenvSecret("TEST_SECRET", "")
}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `docker compose -f docker-compose.tests.yml run --rm --entrypoint sh test-libs-go -c 'cd /app/libs/go/config && go test ./... -run "TestIsProduction|TestReadSecret"'`
Expected: FAIL with `undefined: IsProduction` / `undefined: ReadSecret`.

- [ ] **Step 3: Implement `IsProduction` and `ReadSecret`, and refactor `GetenvSecret`**

In `libs/go/config/config.go`: `IsProduction` returns `strings.EqualFold(strings.TrimSpace(os.Getenv("CRYPTOSCOPE_ENV")), "production")`. `ReadSecret` reads `<key>_FILE`, returning `("", false, nil)` when unset, the file's content with trailing `\r\n` trimmed when set, and an error when the file cannot be read or is empty. `GetenvSecret` becomes: call `ReadSecret`; panic on error; panic with `"%s_FILE is required in production"` when production and not found; return the file value when found; otherwise `Getenv(key, fallback)`.

- [ ] **Step 4: Run the config tests to verify they pass**

Run: `docker compose -f docker-compose.tests.yml run --rm --entrypoint sh test-libs-go -c 'cd /app/libs/go/config && go test ./...'`
Expected: PASS.

- [ ] **Step 5: Write the failing kafka tests**

Add to `libs/go/kafka/kafka_test.go`:

```go
func TestLoadClientConfigRequiresSecretFilesInProduction(t *testing.T) {
	t.Setenv("CRYPTOSCOPE_ENV", "production")
	t.Setenv("KAFKA_SASL_USERNAME_FILE", "")
	t.Setenv("KAFKA_SASL_PASSWORD_FILE", "")
	t.Setenv("KAFKA_SECURITY_PROTOCOL", "SASL_SSL")
	_, err := LoadClientConfig()
	if err == nil || !strings.Contains(err.Error(), "KAFKA_SASL_USERNAME_FILE is required in production") {
		t.Fatalf("expected a production secret-file error, got %v", err)
	}
}

func TestLoadClientConfigReadsSecretFiles(t *testing.T) {
	dir := t.TempDir()
	userFile, passFile := filepath.Join(dir, "user"), filepath.Join(dir, "pass")
	if err := os.WriteFile(userFile, []byte("svc\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(passFile, []byte("pw\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("CRYPTOSCOPE_ENV", "local")
	t.Setenv("KAFKA_SECURITY_PROTOCOL", "SASL_SSL")
	t.Setenv("KAFKA_SASL_USERNAME_FILE", userFile)
	t.Setenv("KAFKA_SASL_PASSWORD_FILE", passFile)
	cfg, err := LoadClientConfig()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Username != "svc" || cfg.Password != "pw" {
		t.Fatalf("expected file-backed credentials, got %q/%q", cfg.Username, cfg.Password)
	}
}
```

- [ ] **Step 6: Run the kafka tests to verify they fail**

Run: `docker compose -f docker-compose.tests.yml run --rm --entrypoint sh test-libs-go -c 'cd /app/libs/go/kafka && go test ./...'`
Expected: the production test fails because `kafkaSecret` falls through to the env var and returns `""` without the `_FILE is required` error only if the current logic differs; if both tests already pass, record that the behavior is pinned and continue to Step 7 as a pure refactor.

- [ ] **Step 7: Implement the kafka dedup**

Replace the body of `kafkaSecret` with a call to `config.ReadSecret(name)`, keeping its existing error messages (`"%s_FILE is required in production"`, wrapping read errors as `"read Kafka secret file for %s: %w"`), and replace the local production detection in `LoadClientConfig` with `config.IsProduction()`. `kafka` imports `github.com/mojimich2015/cryptoscope/libs/go/config`.

- [ ] **Step 8: Run the whole libs suite**

Run: `make test-libs-go`
Expected: exit 0; config's total is at least its 87.5% baseline, kafka at least 63.0%.

### Task 3: tracing scheme handling

**Files:**
- Modify: `libs/go/tracing/tracing.go`
- Test: `libs/go/tracing/tracing_test.go`

**Interfaces:**
- Produces: `stripScheme(endpoint string) string` keeps its signature and behavior.

- [ ] **Step 1: Write the characterization test**

```go
func TestStripScheme(t *testing.T) {
	cases := map[string]string{
		"http://collector:4317":  "collector:4317",
		"https://collector:4317": "collector:4317",
		"collector:4317":         "collector:4317",
	}
	for in, want := range cases {
		if got := stripScheme(in); got != want {
			t.Fatalf("stripScheme(%q) = %q, want %q", in, got, want)
		}
	}
}
```

- [ ] **Step 2: Run it**

Run: `docker compose -f docker-compose.tests.yml run --rm --entrypoint sh test-libs-go -c 'cd /app/libs/go/tracing && go test ./... -run TestStripScheme'`
Expected: PASS (characterization of existing behavior).

- [ ] **Step 3: Refactor**

Replace the hand-rolled prefix loop with two `strings.TrimPrefix` calls (`http://` then `https://`; the order makes `https://` strip correctly).

- [ ] **Step 4: Re-run**

Run: same command.
Expected: PASS. Then `make test-libs-go` exit 0; tracing at least 85.7%.

### Task 4: Redis-backed tests for idempotency and ratelimit

**Files:**
- Modify: `docker-compose.tests.yml` (new `redis` service; `test-libs-go` environment and dependency)
- Test: `libs/go/idempotency/idempotency_test.go`
- Test: `libs/go/ratelimit/ratelimit_test.go`

**Interfaces:**
- Produces: `REDIS_ADDR` in the `test-libs-go` environment; tests skip when it is unset.

- [ ] **Step 1: Add Redis to the test stack**

In `docker-compose.tests.yml`:

```yaml
  redis:
    image: redis:7-alpine
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 2s
      timeout: 2s
      retries: 20
```

and on `test-libs-go`:

```yaml
    environment:
      REDIS_ADDR: redis:6379
    depends_on:
      redis:
        condition: service_healthy
```

- [ ] **Step 2: Write the idempotency tests**

```go
func newTestStore(t *testing.T) (*Store, context.Context) {
	t.Helper()
	addr := os.Getenv("REDIS_ADDR")
	if addr == "" {
		t.Skip("REDIS_ADDR is not set; run through make test-libs-go")
	}
	client := redis.NewClient(&redis.Options{Addr: addr})
	t.Cleanup(func() { _ = client.Close() })
	return NewStore(client, "test:idem:"+t.Name(), time.Minute), context.Background()
}
```

Tests, each asserting real store behavior:
- `TestClaimIsExclusive` — first `Claim` returns a token and ok=true; a second `Claim` returns ok=false.
- `TestConfirmedKeyStaysClaimed` — `Claim`, `Confirm`, then `Claim` returns ok=false.
- `TestReleaseAllowsReclaim` — `Claim`, `Release`, then `Claim` returns ok=true with a different token.
- `TestStaleTokenCannotRelease` — claim A, release A, claim B, release A again, then `Claim` must still be refused; release B afterwards.
- `TestRememberAndRecall` — `Recall` misses first; `Remember("cmd", "{\"id\":\"1\"}")`; `Recall` returns the value and true.

- [ ] **Step 3: Run the idempotency tests and verify RED→GREEN**

Run: `docker compose -f docker-compose.tests.yml run --rm test-libs-go sh -c 'cd /app/libs/go/idempotency && go test ./... -v -run "TestClaimIsExclusive|TestConfirmedKeyStaysClaimed|TestReleaseAllowsReclaim|TestStaleTokenCannotRelease|TestRememberAndRecall"'`
Expected: PASS against the existing implementation (it is characterization of real Redis semantics); coverage for the module rises well above the 4.0% baseline. If any test fails, the implementation and the test disagree about documented semantics: fix the test only if it contradicts the doc comment, otherwise treat it as a real bug and use systematic-debugging.

- [ ] **Step 4: Write the ratelimit tests**

```go
func newTestLimiter(t *testing.T, perMinute, burst int) (*Limiter, *redis.Client, context.Context) {
	t.Helper()
	addr := os.Getenv("REDIS_ADDR")
	if addr == "" {
		t.Skip("REDIS_ADDR is not set; run through make test-libs-go")
	}
	client := redis.NewClient(&redis.Options{Addr: addr})
	t.Cleanup(func() { _ = client.Close() })
	return New(client, perMinute, burst), client, context.Background()
}
```

Tests:
- `TestAllowConsumesBurst` — burst 3: three allows, fourth denied.
- `TestRefillAfterElapsedTime` — perMinute 6000, burst 1: allow, deny, then `client.HSet(ctx, "ratelimit:"+key, "ts", time.Now().UnixMilli()-1000)` to simulate one elapsed second, allow again.
- `TestSeparateKeysHaveSeparateBuckets` — exhausting key A leaves key B allowed.
- `TestAllowReturnsRedisErrors` — a client dialing `127.0.0.1:1` with a 50ms dial timeout and `MaxRetries: -1` returns an error from `Allow`.

- [ ] **Step 5: Run the ratelimit tests**

Run: `docker compose -f docker-compose.tests.yml run --rm test-libs-go sh -c 'cd /app/libs/go/ratelimit && go test ./... -v'`
Expected: PASS; coverage rises well above the 16.7% baseline.

- [ ] **Step 6: Run the whole libs suite**

Run: `make test-libs-go`
Expected: exit 0 with all totals at or above baseline.

### Task 5: metrics server tests

**Files:**
- Test: `libs/go/metrics/metrics_test.go`

**Interfaces:**
- Consumes: `NewServer(addr string) *Server`, `(*Server).Start() error`, `(*Server).Close() error`, `Server.Registry`.

- [ ] **Step 1: Write the tests**

```go
func TestNewServerRegistersCollectors(t *testing.T) {
	s := NewServer("127.0.0.1:0")
	families, err := s.Registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	if len(families) == 0 {
		t.Fatal("expected at least the Go and process collectors")
	}
}

func TestMetricsHandlerServesPrometheusText(t *testing.T) {
	s := NewServer(":0")
	server := httptest.NewServer(s.http.Handler)
	defer server.Close()
	resp, err := http.Get(server.URL + "/metrics")
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusOK || !strings.Contains(string(body), "go_goroutines") {
		t.Fatalf("expected a Prometheus payload, got %d", resp.StatusCode)
	}
}

func TestStartServesAndCloseStops(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := listener.Addr().String()
	_ = listener.Close()
	s := NewServer(addr)
	done := make(chan error, 1)
	go func() { done <- s.Start() }()
	var resp *http.Response
	for i := 0; i < 50; i++ {
		if resp, err = http.Get("http://" + addr + "/metrics"); err == nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err != nil {
		t.Fatalf("metrics server never became reachable: %v", err)
	}
	_ = resp.Body.Close()
	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	if err := <-done; err != nil {
		t.Fatalf("Start should return nil after Close, got %v", err)
	}
}
```

- [ ] **Step 2: Run them**

Run: `docker compose -f docker-compose.tests.yml run --rm --entrypoint sh test-libs-go -c 'cd /app/libs/go/metrics && go test ./... -v'`
Expected: PASS; metrics coverage rises above the 55.6% baseline.

### Task 6: Python libs cleanup

**Files:**
- Modify: `libs/python/cryptoscope_shared/indicators.py`
- Modify: `libs/python/cryptoscope_shared/__init__.py`
- Modify: `libs/python/cryptoscope_shared/settings.py`
- Test: `libs/python/tests/test_indicators.py`

**Interfaces:**
- Produces: `rsi(prices: list[float], period: int = 14) -> float | None` keeps its signature and results; `rsi_series` is the only implementation of the Wilder loop.

- [ ] **Step 1: Write the parity test**

```python
def test_rsi_matches_last_value_of_rsi_series() -> None:
    prices = [1.0, 2.0, 1.5, 3.0, 2.5, 4.0, 3.5, 5.0, 4.5, 6.0, 5.5, 7.0, 6.5, 8.0, 7.5, 9.0]
    assert rsi(prices) == rsi_series(prices)[-1]
```

- [ ] **Step 2: Run it**

Run: `docker compose -f docker-compose.tests.yml run --rm test-libs-python sh -c 'python -m pytest tests/test_indicators.py -v'`
Expected: PASS (characterization of the current two implementations agreeing).

- [ ] **Step 3: Deduplicate**

Rewrite `rsi` as `series = rsi_series(prices, period); return series[-1] if series else None`, and delete its private loop.

- [ ] **Step 4: Delete the unused version constant**

Remove `__version__` from `libs/python/cryptoscope_shared/__init__.py` (nothing imports it; it disagreed with the pyproject version).

- [ ] **Step 5: Split the settings initializer**

In `settings.py`, extract two private methods from `__init__` without changing behavior: `_apply_secret_files(self, values: dict[str, Any], production: bool) -> None` (the `<ALIAS>_FILE` loop and production-required set) and `_validate_transport(self, production: bool) -> None` (Kafka protocol/SASL checks and internal token length). `__init__` becomes: compute `production`, apply secret files, call `super().__init__`, validate.

- [ ] **Step 6: Run the Python libs suite**

Run: `make test-libs-python`
Expected: exit 0; total at least the 92% baseline.

### Task 7: Python Kafka and event tests

**Files:**
- Test: `libs/python/tests/test_kafka.py`
- Test: `libs/python/tests/test_events.py`

**Interfaces:**
- Consumes: `JsonProducer(brokers, **client_options)`, `JsonConsumer(brokers, topic, group, **client_options)`, `DomainEvent(...)`.

- [ ] **Step 1: Write the producer test**

```python
class _FakeProducer:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.sent = []
        self.stopped = False

    async def start(self):
        pass

    async def send_and_wait(self, topic, key, value):
        self.sent.append((topic, key, value))

    async def stop(self):
        self.stopped = True


@pytest.mark.asyncio
async def test_producer_start_publish_stop(monkeypatch) -> None:
    holder = {}

    def factory(**kwargs):
        holder["producer"] = _FakeProducer(**kwargs)
        return holder["producer"]

    monkeypatch.setattr(kafka, "AIOKafkaProducer", factory)
    producer = JsonProducer(["broker:9092"])
    await producer.start()
    fake = holder["producer"]
    assert fake.kwargs["enable_idempotence"] is True
    assert fake.kwargs["acks"] == "all"

    await producer.publish("market.ticks.raw", "BTCUSDT", {"price": 1.5})
    topic, key, value = fake.sent[0]
    assert topic == "market.ticks.raw"
    assert key == b"BTCUSDT"
    assert json.loads(value) == {"price": 1.5}

    await producer.stop()
    assert fake.stopped
```

- [ ] **Step 2: Write the consumer test**

```python
class _FakeMessage:
    key = b"BTCUSDT"
    value = b'{"price": 1.5}'


class _FakeConsumer:
    def __init__(self, messages):
        self._messages = list(messages)
        self.commits = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        return self._messages.pop(0)

    async def commit(self):
        self.commits += 1


@pytest.mark.asyncio
async def test_consumer_messages_yield_then_commit() -> None:
    consumer = JsonConsumer(["broker:9092"], "domain.events", "group")
    fake = _FakeConsumer([_FakeMessage(), _FakeMessage()])
    consumer._consumer = fake

    received = [message async for message in consumer.messages()]

    assert received == [("BTCUSDT", {"price": 1.5}), ("BTCUSDT", {"price": 1.5})]
    assert fake.commits == 2
```

- [ ] **Step 3: Write the event tests**

```python
def test_domain_event_sets_timestamp_by_default() -> None:
    event = DomainEvent(event_type="candle_updated", tenant_id="t1", data={"symbol": "BTCUSDT"})
    assert event.timestamp > 0


def test_domain_event_keeps_explicit_timestamp() -> None:
    event = DomainEvent(event_type="x", tenant_id="t1", data={}, timestamp=123)
    assert event.timestamp == 123


def test_domain_event_message_shape() -> None:
    event = DomainEvent(event_type="x", tenant_id="t1", data={"a": 1}, aggregate_id="agg", timestamp=5)
    assert event.to_message() == {
        "event_type": "x",
        "aggregate_id": "agg",
        "tenant_id": "t1",
        "data": {"a": 1},
        "timestamp": 5,
    }
```

- [ ] **Step 4: Run them**

Run: `docker compose -f docker-compose.tests.yml run --rm test-libs-python sh -c 'python -m pytest tests/test_kafka.py tests/test_events.py -v'`
Expected: PASS; `cryptoscope_shared/kafka.py` coverage rises above its 59% line.

### Task 8: Proto housekeeping

**Files:**
- Possibly modify: `proto/**`, `libs/python/cryptoscope_proto/**` (regenerated output only)

**Interfaces:**
- Consumes: `make proto`.
- Produces: confirmation that committed generated bindings match the `.proto` sources.

- [ ] **Step 1: Regenerate**

Run: `make proto`
Expected: exit 0.

- [ ] **Step 2: Check for drift**

Run: `git status --short`
Expected: no changes under `proto/` or `libs/python/cryptoscope_proto/`.
If there are changes: read the diff, confirm it is generated-code drift only (no `.proto` edit, no contract change), then run `make test-go` and `make test-python` before keeping the regenerated files in the batch commit. If the diff suggests a contract change, stop and surface it.

### Task 9: Verify and commit

**Files:**
- Modify: this plan document (coverage section below)

- [ ] **Step 1: Run the full suite**

Run: `make test`
Expected: exit 0 for Go, Python and frontend; every libs/go module total at or above its baseline, libs/python at or above 92%.

- [ ] **Step 2: Run the linters**

Run: `make lint`
Expected: exit 0 (gofmt/vet, ruff/mypy, tsc).

- [ ] **Step 3: Record the coverage**

Append a `## Coverage after B1 (recorded <date>)` table to this plan with the per-module libs/go totals and the libs/python total, next to the B0 baseline.

- [ ] **Step 4: Commit**

```bash
git add libs/go libs/python docker-compose.tests.yml Dockerfile.test.python docs/superpowers/plans/2026-12-11-shared-libs.md
git commit -m "refactor(libs): dedupe shared helpers and raise libs coverage"
```

## Coverage after B1 (recorded 2026-12-11)

| Area | Before | After |
| --- | --- | --- |
| libs/go/config | 87.5% | 92.3% |
| libs/go/healthcheck | not run | 91.7% |
| libs/go/idempotency | 4.0% | 84.0% |
| libs/go/kafka | 63.0% | 77.9% |
| libs/go/logging | 100% | 100% |
| libs/go/metrics | 55.6% | 88.9% |
| libs/go/ratelimit | 16.7% | 100% |
| libs/go/tenant | 100% | 100% |
| libs/go/tracing | 85.7% | 91.7% |
| libs/python | 92% | 95% |

Notes: `make lint` still fails on 4 pre-existing ruff errors in command-service (`app/api/routes.py`, `app/api/schemas.py`, `app/migrate.py`); that area is cleaned in its own batch. Go, libs, and frontend lint pass.
