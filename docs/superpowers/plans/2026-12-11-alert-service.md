# alert-service Refactor Implementation Plan (B6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up alert-service, lift it from 82% coverage, and leave `make lint-python` green for the whole repo (the 10 alert-service ruff errors are the last ones).

**Architecture:** The domain logic is in good shape (backtest 97%, evaluation 96%, notifications 93%). The uncovered weight is persistence and wiring: `infra/notification_store.py` (25%, 535 lines of async store functions), `app/main.py` (35%, a 140-line lifespan plus `_build_dispatcher`), `infra/backtest_worker.py` (69%), `infra/notification_worker.py` (70%), `infra/history_store.py` (75%), `infra/backfill.py` (78%), `infra/notify.py` (80%). The plan tests the store modules against the Postgres already in the test stack, makes the lifespan and dispatcher testable, and covers the worker loops. `domain/errors.py` is dead (nothing imports it) and is deleted.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async (PostgreSQL), Kafka, httpx, Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public HTTP route, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- Migrations are not edited: the schema is unchanged.
- One commit per green batch.
- Coverage must not regress below the area baseline: alert-service 82%.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.

## Review Focus

- The outbox stays transactional with the trigger: one row per routed enabled channel, or one NULL-channel row for a rule without routes.
- Delivery claiming never hands the same row to two workers (skip-locked update) and a claimed row is retried after its timeout.
- Digest recording is once per tenant/channel/date (a duplicate returns False, not an error).
- Channel secrets are encrypted at rest and never appear in a serialized response.
- The alert engine's close history is restored on restart, and a failed restore leaves the service running warm.
- The worker loops cancel cleanly and close the HTTP client they own.
- Every ruff and mypy check in `make lint-python` passes for all three services and libs/python.

---

### Task 1: Baseline

**Files:** none.

- [ ] **Step 1: Baseline suite**

Run: `make test-alert`
Expected: exit 0; 304 passed; `TOTAL ... 82%`.

- [ ] **Step 2: Record the lint debt**

Run the scoped lint and save the output:

```bash
docker compose -f docker-compose.tests.yml run --rm --entrypoint sh lint-python -c '
pip install -q ruff
cd /app/services/alert-service && pip install -q /app/libs/python ".[dev]" 2>/dev/null
ruff check .'
```

Expected: 10 errors - `BLE001` ×3 (`infra/notification_worker.py:151,188,301`), `I001` (`api/routes.py:1`), `ISC004` (`domain/evaluation.py:215`), `RUF100` ×4 (unused `noqa: E402`), `UP037` (`settings.py:71`).

### Task 2: Notification store tests

**Files:**
- Test: `services/alert-service/tests/test_notification_store.py` (new; reuse the Postgres session factory helper from `test_history_store.py`)

**Interfaces:**
- Consumes every function in `app/infra/notification_store.py` and the models in `app/infra/db.py`.

- [ ] **Step 1: Channel CRUD**

- `test_create_channel_stores_an_encrypted_secret`: a telegram channel with a secret → the row's `secret` is not the plaintext and `box.decrypt` returns it.
- `test_create_channel_rejects_blank_names` and `test_create_channel_requires_a_secret_when_the_kind_needs_one` → `NotificationConfigError`.
- `test_create_channel_rejects_a_duplicate_name` → the second insert raises `NotificationConfigError`.
- `test_list_and_get_channels_are_tenant_scoped`: two tenants → only the caller's channels, ordered by name.
- `test_update_channel_changes_fields_and_secret`: name/enabled/config/secret, `clear_secret=True` sets it to None, and another tenant's id returns None.
- `test_delete_channel_reports_whether_a_row_was_removed`.

- [ ] **Step 2: Routing and settings**

- `test_set_rule_channels_replaces_routes_and_dedupes`.
- `test_set_rule_channels_returns_none_for_another_tenants_rule`.
- `test_set_rule_channels_rejects_unknown_channels`.
- `test_channels_for_rule_skips_disabled_channels`.
- `test_get_settings_returns_defaults_until_saved`.
- `test_save_settings_creates_then_updates`.

- [ ] **Step 3: Outbox, claims and digests**

- `test_enqueue_for_trigger_writes_one_row_per_routed_channel`: two routed channels → 2 rows, returns 2.
- `test_enqueue_for_trigger_falls_back_to_one_legacy_row`: no routes → 1 row with a NULL channel id.
- `test_claim_next_delivery_claims_the_oldest_due_row`: claimed row is `sending` with a 5-minute lease; a second claim gets the next row, not the leased one.
- `test_claim_next_delivery_ignores_future_rows`.
- `test_finish_delivery_records_sent_at_and_attempts`.
- `test_record_attempt_and_list_deliveries_and_attempts_are_tenant_scoped`.
- `test_digest_flow`: `digest_targets` → `hold_for_digest` → `digest_triggers` (empty ids return []) → `record_digest` twice (second returns False) → `list_digests`.

- [ ] **Step 4: Run**

Run: `make test-alert`
Expected: exit 0; `app/infra/notification_store.py` rises from 25% to 90% or more.

### Task 3: Lifespan and dispatcher

**Files:**
- Modify: `services/alert-service/app/main.py` (only if the lifespan needs seams)
- Test: `services/alert-service/tests/test_main.py` (new)

- [ ] **Step 1: Dispatcher tests**

- `test_build_dispatcher_adds_each_configured_channel`: settings with SMTP (comma-separated recipients), Slack, Telegram and webhook auth → one channel of each kind, and the SMTP channel has the trimmed recipient list.
- `test_build_dispatcher_is_empty_without_configuration`.

- [ ] **Step 2: Lifespan test**

Monkeypatch the module's builders (`build_engine`, `build_session_factory`, `JsonConsumer`, `JsonProducer`, `_build_dispatcher`, `load_recent`, the four worker classes, `setup_tracing`) with fakes and enter `app.router.lifespan_context(create_app(Settings()))`:

- `test_lifespan_wires_state_and_starts_workers`: `session_factory`, `price_history`, `backfill_worker`, `backtest_worker`, `notification_worker` are set; consumer and producer started; four tasks created.
- `test_lifespan_survives_a_history_restore_failure`: `load_recent` raises → the app still starts with an empty history.
- `test_lifespan_cancels_tasks_and_closes_resources`: after exit, every task is cancelled, the consumer and producer stopped, the engine disposed.

If monkeypatching is blocked by inline construction, extract the construction into small module-level factory helpers first (behavior unchanged) so the test can patch them.

- [ ] **Step 3: Run**

Run: `make test-alert`
Expected: exit 0; `app/main.py` rises from 35%.

### Task 4: Worker loops

**Files:**
- Test: `services/alert-service/tests/test_backtest_worker.py` (new)
- Test: extend `test_notification_worker.py`, `test_backfill.py`, `test_history_store.py`, `test_backtest_store_integration.py`

- [ ] **Step 1: Backtest worker**

With a fake `httpx.AsyncClient` (a stub returning canned candle JSON), a SQLite-backed run table, and a recording logger:

- `test_process_once_returns_false_without_a_run`.
- `test_process_once_executes_a_claimed_run_and_marks_it_succeeded`: a flat rule → `mark_succeeded` recorded with bars/trigger_count.
- `test_execute_fetches_both_legs_for_a_spread_rule` and `test_execute_fetches_every_expression_symbol`.
- `test_execute_marks_the_run_failed_when_the_fetch_raises`: `mark_failed` with the error text.
- `test_execute_logs_when_marking_failed_also_fails`.
- `test_reconcile_stale_logs_instead_of_raising`.
- `test_run_loop_closes_the_client_it_owns`: `run` runs one iteration then is cancelled; the client's `aclose` was awaited; an injected client is not closed.

- [ ] **Step 2: Remaining worker gaps**

- `notification_worker`: the retry/failure branches at lines 151-160, 188-190, 239-261, 294, 300-303, 315 (digest failure, max-attempts exhaustion, provider exception with attempt recording).
- `backfill`: the missing 110-137 and 201-202 (fetch error path, empty series, store failure).
- `history_store`: `load_recent` and `load_series` (75% → 100%).
- `backtest_store`: `claim_next_run`/`fail_stale_runs`/`mark_*` missing branches.

- [ ] **Step 3: Run**

Run: `make test-alert`
Expected: exit 0; no module below its B6 start value.

### Task 5: Remaining edges and dead code

**Files:**
- Delete: `services/alert-service/app/domain/errors.py`
- Test: `services/alert-service/tests/test_notify.py`, `tests/test_settings.py` (extend as needed)

- [ ] **Step 1: Delete the dead module**

Nothing imports `AlertServiceError`, `RuleNotFoundError` or `EvaluationError`. Delete the file and run the suite; expected GREEN (the 0% module disappears from the report).

- [ ] **Step 2: Fill the small gaps**

- `notify.py` (80%): channel send exception paths (lines 63-72, 123-137, 222-248).
- `secrets.py` (92%): disabled box, malformed ciphertext.
- `consumer.py` (91%): engine error branches 56-61, 94-95, 112, 157-158.
- `settings.py`: `sqlalchemy_dsn` normalization (lines 83-88) and the retention validator's rejection.

- [ ] **Step 3: Run**

Run: `make test-alert`
Expected: exit 0.

### Task 6: Fix the lint

**Files:**
- Modify: `app/infra/notification_worker.py`, `app/api/routes.py`, `app/domain/evaluation.py`, `app/settings.py`, and any file with an unused `noqa`.

- [ ] **Step 1: Fix each reported issue**

Run the scoped lint from Task 1 and fix each error:
- `BLE001` ×3: narrow the exception or log it with the reason.
- `I001`: sort the import block.
- `ISC004`: parenthesize the implicit concatenation.
- `RUF100` ×4: delete the unused `noqa: E402` directives.
- `UP037`: remove the quotes from the `Settings` annotation.

- [ ] **Step 2: Run**

Run: `make lint-python`
Expected: exit 0 for command-service, query-service, alert-service, and libs/python - the first fully green run of the program.

### Task 7: Verify and commit

- [ ] **Step 1: Suite**

Run: `make test-alert`
Expected: exit 0; `TOTAL` at or above 82% (record the actual number).

- [ ] **Step 2: Whole Python lint**

Run: `make lint-python`
Expected: exit 0.

- [ ] **Step 3: Record coverage**

Append a `## Coverage after B6 (recorded <date>)` table with the per-module numbers next to the 82% baseline.

- [ ] **Step 4: Commit**

```bash
git add services/alert-service docs/superpowers/plans/2026-12-11-alert-service.md
git commit -m "refactor(alert): test the notification persistence and worker loops"
```

## Coverage after B6 (recorded 2026-12-12)

| Module | Before | After |
| --- | --- | --- |
| app/main.py | 35% | 99% |
| app/infra/notification_store.py | 25% | 98% |
| app/infra/backtest_worker.py | 69% | 100% |
| app/infra/notification_worker.py | 70% | 97% |
| app/infra/history_store.py | 75% | 100% |
| app/infra/backfill.py | 78% | 100% |
| app/infra/notify.py | 80% | 100% |
| app/infra/backtest_store.py | 83% | 100% |
| app/settings.py | 85% | 100% |
| app/api/routes.py | 91% | 91% (remaining misses are multi-line returns) |
| app/infra/consumer.py | 91% | 98% |
| app/infra/secrets.py | 92% | 100% |
| app/domain/errors.py | 0% | deleted (nothing imported it) |
| **total** | **82%** | **98%** |

383 passed (the 304 baseline plus 79 new tests). `make lint-python` is green for the first time: command-service, query-service, alert-service and libs/python all pass ruff and mypy. `make test-python` (all services plus libs/python) also passes.
