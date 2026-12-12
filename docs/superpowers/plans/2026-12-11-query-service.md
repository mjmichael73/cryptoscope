# query-service Refactor Implementation Plan (B4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up query-service and lift its unit coverage (79%) by testing the untested surfaces and removing duplicated logic in indicators, routes, and asset search.

**Architecture:** The domain layer is already strong (service 96%, screening 97%, indicators 93%). The uncovered weight is at the edges: `infra/asset_search.py` (20%), `infra/clickhouse_repo.py` (41% unit; integration tests cover the SQL separately), `api/grpc_server.py` (38%), `app/main.py` (66%), and `api/routes.py` (80%). The plan makes the HTTP calls injectable, tests the repository against a fake pool, exercises the gRPC servicer and the app lifespan, covers the export/asset-search routes, and deduplicates indicator math and the repeated 422 mapping.

**Tech Stack:** Python 3.12, FastAPI, gRPC, ClickHouse 24.3 (integration only), Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public HTTP route, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- `settings.py` keeps its `redis_*` and `cache_ttl_seconds` fields even though nothing reads them today: they are part of the service's env surface and removing them would change it.
- One commit per green batch.
- Coverage must not regress below the area baseline: query-service 79% (unit run).
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.

## Review Focus

- Indicator outputs stay identical after the dedupe: Bollinger bands still equal middle ± 2 × population stddev, and the MACD signal/histogram series are unchanged.
- `ValidationError` still becomes HTTP 422 with `{"detail": "<message>"}` on every REST route, now from one app-level handler.
- Asset search still filters pairs by the tenant's available symbols, caches the market catalog for 15 minutes, and raises `httpx` errors the routes map to 502.
- The ClickHouse SQL, parameter names, and row mapping are unchanged; `make test-query-integration` stays green.
- The gRPC servicer still maps `ValidationError` to `INVALID_ARGUMENT` and keeps the internal-token interceptor.
- Internal auth still guards both surfaces.

---

### Task 1: Baseline

**Files:** none.

- [ ] **Step 1: Unit baseline**

Run: `make test-query`
Expected: exit 0; 102 passed, 4 skipped; `TOTAL ... 79%`.

- [ ] **Step 2: Integration baseline**

Run: `make test-query-integration`
Expected: exit 0 against the real ClickHouse.

Record both outputs in the ledger.

### Task 2: Deduplicate indicator math

**Files:**
- Modify: `services/query-service/app/domain/indicators.py`
- Test: `services/query-service/tests/test_indicators.py`

**Interfaces:**
- Produces: one private `_rolling_stddev(candles, period) -> list[float]` used by both `rolling_volatility` and `_bollinger_deviation`.

- [ ] **Step 1: Write the equivalence test first**

Add to `test_indicators.py`:

```python
def test_bollinger_bands_are_middle_plus_minus_two_volatility():
    candles = make_candles([1.0, 2.0, 4.0, 8.0, 16.0, 32.0])
    middle = indicators.bollinger_middle(candles, 3)
    volatility = indicators.rolling_volatility(candles, 3)
    upper = indicators.bollinger_upper(candles, 3)
    lower = indicators.bollinger_lower(candles, 3)
    assert [p.time_ms for p in upper] == [p.time_ms for p in volatility]
    for m, v, u, lo in zip(middle, volatility, upper, lower):
        assert u.value == pytest.approx(m.value + 2 * v.value)
        assert lo.value == pytest.approx(m.value - 2 * v.value)
```

Run: `make test-query` → expected GREEN on current code (pins the behavior before refactoring).

- [ ] **Step 2: Refactor**

- `rolling_volatility` and `_bollinger_deviation` both call the new `_rolling_stddev`.
- `macd_signal` computes `line_points = macd(candles)` once and reuses it for both the signal values and the timestamps.

- [ ] **Step 3: Run**

Run: `make test-query`
Expected: exit 0; every existing indicator test unchanged and passing.

### Task 3: Asset search dedupe, injectable client, and tests

**Files:**
- Modify: `services/query-service/app/infra/asset_search.py`
- Test: `services/query-service/tests/test_asset_search.py` (new)

**Interfaces:**
- Produces: `_client(timeout: float) -> httpx.AsyncClient` (the single place a client is constructed) and `_coingecko_coins(client, query, api_key) -> list[dict[str, Any]]` (search + raise_for_status + `coins[:20]`), shared by `search_market_pairs` and `search_assets`.

- [ ] **Step 1: Write the failing tests**

In `test_asset_search.py`, monkeypatch `asset_search._client` to return `httpx.AsyncClient(transport=httpx.MockTransport(handler))`, and reset the module cache fixture (`asset_search._market_cache = None`) for each test:

- `test_search_assets_keeps_only_supported_pairs`: CoinGecko returns BTC/ETH; available symbols `["BTCUSDT", "ETHBTC", "SOLUSDT"]` → BTC coin with pairs `["BTCUSDT"]`, ETH with `["ETHBTC"]`, SOL dropped.
- `test_search_assets_skips_coins_without_a_pair`: a coin whose ticker has no available symbol is omitted.
- `test_search_assets_trims_and_upper_cases_available_symbols`: duplicates and whitespace in `available_symbols` are normalized.
- `test_search_assets_sends_the_api_key_header`: with `api_key="k"` the request carries `x-cg-demo-api-key: k`; without it the header is absent.
- `test_search_market_pairs_groups_exchanges`: Binance and Coinbase catalogs both list `BTCUSDT` → one pair with `["Binance", "Coinbase"]`.
- `test_market_catalog_filters_status`: Binance non-TRADING symbols and Coinbase `trading_disabled` / non-USD products are excluded.
- `test_market_catalog_is_cached`: two calls within the TTL hit the HTTP handlers once (count requests).
- `test_market_catalog_refreshes_after_ttl`: monkeypatch `time.monotonic` forward past 900 s → both providers called again.
- `test_market_catalog_survives_one_provider_failure`: Binance 500 + Coinbase OK → Coinbase markets returned.
- `test_market_catalog_raises_when_both_providers_fail`: both 500 → `httpx.HTTPError`.
- `test_search_market_pairs_propagates_coingecko_http_errors`: a 429 from the coin search propagates (the route maps it to 502).

Run: `make test-query` → expected RED (the `_client`/`_coingecko_coins` seam does not exist yet).

- [ ] **Step 2: Implement the seam**

Replace both inline `httpx.AsyncClient(...)` constructions and both coin-search blocks with `_client` and `_coingecko_coins`; keep the timeouts (12 s market pairs, 8 s assets), behavior, and responses identical.

- [ ] **Step 3: Run**

Run: `make test-query`
Expected: exit 0; `app/infra/asset_search.py` coverage rises from 20% to near 100%.

### Task 4: ClickHouse repository and pool tests

**Files:**
- Test: `services/query-service/tests/test_clickhouse_repo.py` (new)

**Interfaces:**
- Consumes: `ClickHousePool(config, size)`, `ClickHousePool.query`, `ClickHousePool.close`, `ClickHouseReadRepository` methods.

- [ ] **Step 1: Write the repository tests with a fake pool**

A `FakePool` records `(query, params)` and returns canned rows:

- `test_candles_maps_rows`: a row tuple → `Candle` with every field, and the params contain tenant/symbol/interval/range.
- `test_screener_candles_groups_by_symbol`: interleaved rows for two symbols → two series in order.
- `test_large_prints_maps_rows`: row → `LargePrint`, including `buy` as bool.
- `test_symbols_maps_rows`: distinct symbols in order.
- `test_search_symbols_escapes_like_wildcards`: query `a%b_c\d` → `pattern == "%a\\%b\\_c\\\\d%"` in the params; summaries map `intervals` sorted.
- `test_search_symbols_passes_limit`: the limit reaches the params.

- [ ] **Step 2: Write the pool tests with a fake client**

Monkeypatch `clickhouse_connect.get_client` to return fake clients whose `query` returns an object with `result_rows`:

- `test_pool_round_robins_clients`: two concurrent-safe sequential queries use two different clients (size=2).
- `test_pool_runs_queries_in_threads`: `asyncio.to_thread` target is exercised; assert `result_rows` is returned.
- `test_pool_close_closes_every_client`: `close()` calls each fake client's `close` once.
- `test_pool_serializes_queries_on_one_client`: with size=1, two overlapping queries never run on the same client at once (fake client records concurrency).

- [ ] **Step 3: Run**

Run: `make test-query`
Expected: exit 0; `app/infra/clickhouse_repo.py` rises from 41% to near 100%.

### Task 5: gRPC servicer tests

**Files:**
- Test: `services/query-service/tests/test_grpc_server.py` (new)

**Interfaces:**
- Consumes: `QueryServicer(QueryService(FakeReadRepository(...)))`, `_interval_name`.

- [ ] **Step 1: Write the tests**

A fake context records `abort(code, message)` and raises like grpc does:

- `test_get_candles_maps_candles`: request with tenant/symbol/interval 1M → response candles keep OHLCV and buy volume.
- `test_get_candles_aborts_on_validation_error`: unknown interval → `INVALID_ARGUMENT` with the message.
- `test_get_indicator_maps_points`: SMA points come back with time/value.
- `test_get_indicator_aborts_on_unknown_type`: `type="nope"` → `INVALID_ARGUMENT`.
- `test_list_symbols_returns_symbols`.
- `test_search_symbols_maps_summaries` and `test_search_symbols_aborts_on_bad_limit`.
- `test_interval_name_defaults_to_1m`.

- [ ] **Step 2: Run**

Run: `make test-query`
Expected: exit 0; `app/api/grpc_server.py` rises from 38% to near 100%.

### Task 6: App factory and lifespan tests

**Files:**
- Test: `services/query-service/tests/test_main.py` (new)

**Interfaces:**
- Consumes: `create_app(settings)`, `app.main.lifespan`.

- [ ] **Step 1: Write the tests**

- `test_healthz_is_open`: `GET /healthz` → 200 `{"status": "ok"}` even with a token configured (middleware exempts it, as today).
- `test_lifespan_wires_the_service_and_shuts_down`: monkeypatch `app.main.ClickHousePool` and `app.main.serve_grpc` with fakes; enter `app.router.lifespan_context(create_app(Settings(...)))`; assert `app.state.query_service` is a `QueryService`, the fake gRPC server was stopped with grace, and the fake pool was closed.
- `test_lifespan_closes_resources_when_the_grpc_server_fails_to_start`: `serve_grpc` raises → the pool is still closed (or the exception propagates after cleanup, matching today's order).

- [ ] **Step 2: Run**

Run: `make test-query`
Expected: exit 0; `app/main.py` rises from 66% to near 100%.

### Task 7: Route coverage and the 422 dedupe

**Files:**
- Modify: `services/query-service/app/api/routes.py`
- Modify: `services/query-service/app/main.py` (register the handler)
- Test: `services/query-service/tests/test_export.py`, `services/query-service/tests/test_routes_errors.py` (new)

- [ ] **Step 1: Cover the export and asset-search routes**

- `test_export_csv` and `test_export_json`: both formats, `Content-Disposition`, header row, ISO timestamp, and buy volume (export was at 80%; lines 209-210 were the JSON branch).
- `test_assets_search_route`: monkeypatch `app.api.routes.search_assets` → coins serialized into `AssetSearchOut`.
- `test_market_pairs_route`: monkeypatch `app.api.routes.search_market_pairs` → coins serialized.
- `test_assets_search_maps_http_errors_to_502`: the provider raises `httpx.HTTPError` → 502 with the existing detail.
- `test_market_pairs_maps_http_errors_to_502`.

- [ ] **Step 2: Write the failing 422-shape test**

```python
async def test_validation_errors_render_the_same_422_body():
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    resp = await _get(app, "/v1/candles", params={"symbol": "BTCUSDT", "interval": "7m"})
    assert resp.status_code == 422
    assert resp.json() == {"detail": "unsupported interval: 7m"}
```

(Use the exact message the service raises.) Expected: RED only after the handler is registered? No: this passes today via the per-route try/except; it pins the contract for the refactor.

- [ ] **Step 3: Refactor**

- Register one `@app.exception_handler(ValidationError)` in `create_app` returning `JSONResponse(status_code=422, content={"detail": str(exc)})`.
- Remove the seven `except ValidationError` blocks from `routes.py` (keep the `httpx` handling on the asset routes) and the now-unused imports.
- Add shared `Annotated` query aliases (`IntervalParam`, `FromMs`, `ToMs`, `PeriodParam`) and use them in every route that repeats those parameters.

- [ ] **Step 4: Run**

Run: `make test-query`
Expected: exit 0; identical 422 bodies; `app/api/routes.py` rises from 80%.

### Task 8: Verify and commit

- [ ] **Step 1: Unit suite**

Run: `make test-query`
Expected: exit 0; `TOTAL` at or above 79% (record the actual number).

- [ ] **Step 2: Integration suite**

Run: `make test-query-integration`
Expected: exit 0.

- [ ] **Step 3: Lint and types**

Run the query-service leg of the Python lint (the shared `make lint-python` still trips on command-service's pre-existing ruff errors, deferred to B5):

```bash
docker compose -f docker-compose.tests.yml run --rm --entrypoint sh lint-python -c '
pip install -q ruff mypy
cd /app/services/query-service
pip install -q /app/libs/python ".[dev]" 2>/dev/null
ruff check . && mypy app'
```

Expected: exit 0.

- [ ] **Step 4: Record coverage**

Append a `## Coverage after B4 (recorded <date>)` table with the per-module numbers and the total next to the 79% baseline.

- [ ] **Step 5: Commit**

```bash
git add services/query-service docs/superpowers/plans/2026-12-11-query-service.md
git commit -m "refactor(query): dedupe indicator math and test the query service edges"
```

## Coverage after B4 (recorded 2026-12-12)

| Module | Before | After |
| --- | --- | --- |
| app/api/grpc_server.py | 38% | 100% |
| app/api/routes.py | 80% | 100% |
| app/domain/indicators.py | 93% | 93% (refactored, same behavior) |
| app/infra/asset_search.py | 20% | 95% |
| app/infra/clickhouse_repo.py | 41% | 95% (unit; SQL still covered by the integration run) |
| app/main.py | 66% | 100% |
| **total** | **79%** | **96%** |

Integration suite (`make test-query-integration`): 4 passed, unchanged.
