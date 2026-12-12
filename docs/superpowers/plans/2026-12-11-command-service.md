# command-service Refactor Implementation Plan (B5)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up command-service, lift it from 76% coverage, and leave the Python lint green for the whole repo.

**Architecture:** The domain layer is strong (service 98%, commands 100%); the uncovered weight is transport and infrastructure. `api/routes.py` (46%) bundles the whole LLM provider layer, the chart-analysis routes, and repeated session-lifecycle and error-mapping boilerplate. The plan extracts the LLM client into `infra/llm.py`, moves session ownership into FastAPI dependencies, maps domain errors once at the app level, and tests the remaining route and infrastructure surfaces. The 4 pre-existing ruff errors that keep `make lint-python` red live here and are fixed in this batch.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async (SQLite in tests, PostgreSQL in production), Kafka producer, Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public HTTP route, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- Migrations are not edited: the schema is unchanged.
- One commit per green batch.
- Coverage must not regress below the area baseline: command-service 76%.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.

## Review Focus

- The LLM request for each provider format is byte-identical after the move: same URL derivation, body keys, headers, error codes (503 for configuration, 502 for a failed request), and content extraction.
- A request's database session is still created per request and closed exactly once afterwards, including on error paths.
- `ValidationError`/`ConflictError`/`NotFoundError` still render 422/409/404 with `{"detail": "<message>"}` on every route.
- The idempotency contract is unchanged: a repeat of `Idempotency-Key` returns the original resource id; a missing header is 400.
- Chart analyses stay tenant-scoped and capped at 50 rows, newest first.
- `make lint-python` passes for command-service, query-service, alert-service, and libs/python.

---

### Task 1: Baseline

**Files:** none.

- [ ] **Step 1: Baseline suite**

Run: `make test-command`
Expected: exit 0; 103 passed; `TOTAL ... 76%`.

- [ ] **Step 2: Baseline lint**

Run: `make lint-python`
Expected: FAIL on command-service (4 pre-existing ruff errors). Record them:

```bash
docker compose -f docker-compose.tests.yml run --rm --entrypoint sh lint-python -c '
pip install -q ruff
cd /app/services/command-service && pip install -q /app/libs/python ".[dev]" 2>/dev/null
ruff check .'
```

### Task 2: Extract the LLM client into `infra/llm.py`

**Files:**
- Create: `services/command-service/app/infra/llm.py`
- Modify: `services/command-service/app/api/routes.py` (delete `_call_llm`, import `llm`)
- Test: `services/command-service/tests/test_llm.py` (new)

**Interfaces:**
- Produces:

```python
def analyze(settings, prompt: str) -> str
def _request_spec(settings, prompt: str) -> tuple[str, dict, dict]  # url, body, headers
def _content(api_format: str, result: dict) -> str
def _open(request, timeout: int)  # the urlopen seam
```

- [ ] **Step 1: Write the failing tests**

`test_llm.py` uses a `FakeResponse` context manager returning JSON bytes and monkeypatches `llm._open`:

- `test_openai_request_shape`: default settings → url `https://api.openai.com/v1/chat/completions`, body has `model`, `messages` (system + user), `max_tokens`; `Authorization: Bearer <key>`.
- `test_anthropic_request_shape`: format `anthropic` → `/v1/messages`, `x-api-key` header, `anthropic-version`, `system` key, `max_tokens`.
- `test_google_request_shape`: format `google`, model `models/gemini-pro` → `/v1beta/models/gemini-pro:generateContent`, `x-goog-api-key`, `systemInstruction` + `contents`; a base URL already ending `:generateContent` is used as is.
- `test_openai_responses_request_shape`: format `openai_responses` → `/v1/responses`, `instructions` and `input`; a base URL ending `/responses` is used as is.
- `test_url_appends_v1_when_missing` / `test_url_keeps_v1_when_present` for each format family.
- `test_custom_auth_header_and_scheme_override_the_defaults`.
- `test_extra_headers_are_merged` and `test_invalid_extra_headers_raise_503`.
- `test_unknown_api_format_raises_503` and `test_missing_key_with_auth_required_raises_503`.
- `test_content_extraction_per_format`: google `candidates[0].content.parts`, anthropic text blocks only, openai_responses `output_text` and the `output` fallback, openai `choices[0].message.content`.
- `test_empty_content_raises_502`, `test_transport_error_raises_502`, `test_missing_result_key_raises_502`.

Run: `make test-command` → expected RED (module does not exist).

- [ ] **Step 2: Move the code**

Move `_call_llm` verbatim into `infra/llm.py` as `analyze`, splitting only the mechanical pieces: `_request_spec` (per-provider url/body/headers), `_content` (per-provider extraction), and `_open`. Keep every status code, message, and body key identical. `routes.py` imports `from app.infra import llm` and calls `asyncio.to_thread(llm.analyze, settings, prompt)`.

- [ ] **Step 3: Run**

Run: `make test-command`
Expected: exit 0; every existing test unchanged and passing; `infra/llm.py` near 100%.

### Task 3: Session and service dependencies

**Files:**
- Modify: `services/command-service/app/api/routes.py`
- Test: `services/command-service/tests/test_routes_watchlists.py` (helpers only)

**Interfaces:**
- Produces:

```python
async def get_service(request: Request) -> AsyncIterator[CommandService]
async def get_session(request: Request) -> AsyncIterator[AsyncSession]
```

- [ ] **Step 1: Migrate the test app first**

Update `test_routes_watchlists.py`'s app builder if it constructs a bare `FastAPI`; it must use the real `create_app` so dependencies and handlers are present. Run `make test-command` → expected GREEN (behavior unchanged so far).

- [ ] **Step 2: Implement the dependencies**

`get_service` opens one session from `request.app.state.session_factory`, yields `CommandService(SqlAlchemyWriteRepository(session), request.app.state.publisher)`, and closes the session in `finally`. `get_session` does the same for the chart-analysis routes. Replace `_service(request)` and the eight `finally: await request.state.session.close()` blocks with `Depends(get_service)` / `Depends(get_session)`.

- [ ] **Step 3: Run**

Run: `make test-command`
Expected: exit 0; no route behavior change.

### Task 4: One error mapping

**Files:**
- Modify: `services/command-service/app/main.py`
- Modify: `services/command-service/app/api/routes.py`

- [ ] **Step 1: Pin the bodies in the route tests**

Extend the route tests to assert `{"detail": ...}` for a 422 (empty watchlist name), a 409 (duplicate idempotency replay is 200/201 - use a conflicting case the service raises), and a 404 (unknown watchlist id). Expected: GREEN today.

- [ ] **Step 2: Implement**

Register exception handlers in `create_app` for `ValidationError` → 422, `ConflictError` → 409, `NotFoundError` → 404, each `JSONResponse({"detail": str(exc)})`. Delete the matching try/except blocks in `routes.py` and their now-unused imports. Keep route-specific 502/503 handling.

- [ ] **Step 3: Run**

Run: `make test-command`
Expected: exit 0; identical bodies.

### Task 5: Route tests

**Files:**
- Test: `services/command-service/tests/test_routes_alerts.py` (new)
- Test: `services/command-service/tests/test_routes_chart_analyses.py` (new)
- Test: `services/command-service/tests/test_routes_watchlists.py`

**Interfaces:**
- Consumes: `create_app(Settings())`, the SQLite session factory helper already used by the watchlist tests, `FakePublisher`.

- [ ] **Step 1: Alert routes**

- `test_alert_templates_are_listed`: GET `/v1/alert-templates` → 200, non-empty, every entry has `id`, `comparator`, `interval`.
- `test_create_alert_rule_returns_201_and_publishes`: POST with a flat rule + `Idempotency-Key` → 201, an id, and one published `alert_rule.created` event.
- `test_create_alert_rule_is_idempotent`: the same key twice → the same id, one row.
- `test_create_alert_rule_rejects_invalid_params`: bad comparator/interval → 422.
- `test_create_alert_rule_requires_idempotency_key`: no header → 400.
- `test_delete_alert_rule_returns_204` and `test_delete_unknown_alert_rule_returns_404`.
- `test_alert_rule_routes_require_tenant`: no tenant header → 401.

- [ ] **Step 2: Chart-analysis routes**

Monkeypatch `app.infra.llm.analyze` to return a fixed string.

- `test_create_chart_analysis_persists_and_returns_201`: a 5-candle body → 201, the response echoes the LLM text, one row in SQLite for the tenant.
- `test_create_chart_analysis_rejects_short_candle_lists`: 4 candles → 422.
- `test_create_chart_analysis_maps_llm_configuration_errors`: `analyze` raises `HTTPException(503)` → 503.
- `test_list_chart_analyses_filters_by_tenant_and_chart`: two tenants, two chart ids → only the matching newest-first rows, capped at 50.
- `test_list_chart_analyses_requires_all_filters`: missing `symbol` → 422.

- [ ] **Step 3: Watchlist leftovers**

- `test_get_watchlist_returns_it` and `test_get_unknown_watchlist_returns_404`.
- `test_update_watchlist_returns_the_new_values`, `test_update_unknown_watchlist_returns_404`, `test_update_watchlist_rejects_an_empty_name` (422).
- `test_delete_watchlist_returns_204` and `test_delete_unknown_watchlist_returns_404`.

- [ ] **Step 4: Run**

Run: `make test-command`
Expected: exit 0; `api/routes.py` above 95%.

### Task 6: Infrastructure and wiring tests

**Files:**
- Create: `services/command-service/tests/test_infra.py`
- Test: `services/command-service/tests/test_migrate.py`, `services/command-service/tests/test_schemas.py`

- [ ] **Step 1: App lifespan**

`test_lifespan_wires_and_cleans_up`: monkeypatch `build_engine`, `build_session_factory`, `JsonProducer`, `KafkaEventPublisher` and `setup_tracing` in `app.main`; enter `app.router.lifespan_context(create_app(Settings()))`; assert `session_factory` and `publisher` are set on the state, the producer started, and after exit the producer stopped and the engine disposed.

- [ ] **Step 2: Infra seams**

- `test_publisher_uses_the_event_type_as_key`: `KafkaEventPublisher(fake_producer, "domain.events").publish(event)` → `fake_producer.published == [("domain.events", "<tenant>:<type>", event.to_message())]`.
- `test_build_engine_and_session_factory`: a `sqlite+aiosqlite://` engine yields an `async_sessionmaker` whose session is an `AsyncSession`; dispose the engine.
- `test_sqlalchemy_dsn_normalizes_libpq_urls`: `postgres://` and `postgresql://` gain `+asyncpg`; an `?sslmode=` suffix is stripped; an already-async DSN passes through.
- `test_require_idempotency_key_rejects_a_missing_header`: dependency called directly with `""` → 400; with a value → returns it.
- Schema validator branches: an explicit invalid interval raises; `symbol_b` with a non-spread comparator raises; `symbol_b` with a spread comparator is accepted.

- [ ] **Step 3: Migration entrypoint**

- `test_sync_dsn_swaps_the_driver`: monkeypatch `Settings` so `postgres_dsn` is an asyncpg URL → `postgresql+psycopg://`.
- `test_main_runs_migrations_and_disposes_the_engine`: monkeypatch `create_engine` to a fake engine and `run_migrations` to record its kwargs; `main()` passes `engine.connect` and the alembic upgrade, then disposes.

- [ ] **Step 4: Run**

Run: `make test-command`
Expected: exit 0; `main.py`, `infra/*`, `settings.py`, `deps.py` near 100%.

### Task 7: Fix the lint

**Files:**
- Modify: whichever files `ruff check` reports.

- [ ] **Step 1: Fix every reported issue**

Run the scoped lint from Task 1 Step 2 and fix each error (baseline: 4). Do not add per-file ignores unless the rule is genuinely wrong for the code.

- [ ] **Step 2: Run**

Run: `make lint-python`
Expected: exit 0 for command-service, query-service, alert-service, and libs/python.

### Task 8: Verify and commit

- [ ] **Step 1: Full command-service suite**

Run: `make test-command`
Expected: exit 0; `TOTAL` at or above 76% (record the actual number).

- [ ] **Step 2: Whole Python lint**

Run: `make lint-python`
Expected: exit 0.

- [ ] **Step 3: Record coverage**

Append a `## Coverage after B5 (recorded <date>)` table with the per-module numbers next to the 76% baseline.

- [ ] **Step 4: Commit**

```bash
git add services/command-service docs/superpowers/plans/2026-12-11-command-service.md
git commit -m "refactor(command): extract the LLM client and test the write-side edges"
```

## Coverage after B5 (recorded 2026-12-12)

| Module | Before | After |
| --- | --- | --- |
| app/api/routes.py | 46% | 91% |
| app/api/schemas.py | 96% | 100% |
| app/api/deps.py | 77% | 100% |
| app/infra/llm.py | (in routes) | 99% |
| app/infra/db.py | 67% | 100% |
| app/infra/publisher.py | 60% | 100% |
| app/infra/repository.py | 72% | 89% |
| app/main.py | 66% | 98% |
| app/migrate.py | 68% | 97% |
| app/settings.py | 79% | 100% |
| app/domain/models.py | 89% | 90% |
| **total** | **76%** | **96%** |

153 passed. The remaining route misses are the documented coverage line-attribution artifact around multi-line `return` expressions (the behavior is asserted by the passing response tests).

Deferred to B6: `make lint-python` now reaches alert-service and reports 10 pre-existing ruff errors there (3 BLE001, 1 I001, 1 ISC004, 4 RUF100, 1 UP037). Command-service and query-service are fully green (ruff + mypy).
