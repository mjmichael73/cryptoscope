# Coverage Tooling Implementation Plan (B0)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Go, Python, and frontend coverage reporting to the Docker test stack and record the baseline for every area.

**Architecture:** Coverage is measured where the suites already run: the `docker-compose.tests.yml` entrypoints gain coverage flags, Python dev extras gain `pytest-cov`, and the frontend gains `@vitest/coverage-v8`. No test command, service, or source file changes behavior; `make test`, `make test-go`, `make test-python`, `make test-frontend` and the per-service targets keep working and now print a coverage summary.

**Tech Stack:** Go 1.25 (`go test -coverprofile`, `go tool cover`), Python 3.12 (`pytest-cov`), Node 22 / Vitest 5 (`@vitest/coverage-v8`), Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public API, protobuf contract, database schema, or environment-variable changes.
- Internals and internal interfaces may change; behavior stays identical.
- One commit per green batch.
- Coverage must not regress below the area baseline in any batch.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make` or `docker compose -f docker-compose.tests.yml`.
- The full `make test` and `make lint` must pass at the end of the batch.

## Review Focus

- Running a single service target (`make test-gateway`) still works and prints coverage.
- query-service's `addopts = -m 'not integration'` still deselects integration tests when coverage flags are appended.
- The Python libs run measures `cryptoscope_shared` only, not generated proto stubs.
- Frontend `npm ci` stays in sync after adding the coverage package, so the container run does not fail on a lockfile mismatch.
- Go packages without test files still produce a valid profile and a total line.

---

### Task 1: Go coverage reporting

**Files:**
- Modify: `docker-compose.tests.yml` (services `test-ingest`, `test-processor`, `test-gateway`, `test-libs-go`)

**Interfaces:**
- Consumes: the existing Go service entrypoints (`go test ./... -count=1`).
- Produces: every Go test run ends with a `total: (statements) NN.N%` line. Later batches read this number as the area baseline.

- [ ] **Step 1: Change the three Go service entrypoints**

In `docker-compose.tests.yml`, replace `entrypoint: ["go", "test", "./...", "-count=1"]` in `test-ingest`, `test-processor` and `test-gateway` with:

```yaml
    entrypoint:
      - sh
      - -c
      - |
        go test ./... -count=1 -coverprofile=/tmp/coverage.out && go tool cover -func=/tmp/coverage.out | tail -n 1
```

- [ ] **Step 2: Change the libs/go loop**

In the `test-libs-go` entrypoint, replace the loop body's `cd /app/libs/go/$$mod && go test ./... -count=1 || exit 1` with:

```sh
cd /app/libs/go/$$mod && go test ./... -count=1 -coverprofile=/tmp/coverage.out && go tool cover -func=/tmp/coverage.out | tail -n 1 || exit 1
```

- [ ] **Step 3: Run the full Go suite**

Run: `make test-go`
Expected: exit 0; each service prints its package results and one final line of the form `total: (statements) NN.N%`.

- [ ] **Step 4: Run one single-service target**

Run: `make test-gateway`
Expected: exit 0 and a final `total: (statements) NN.N%` line, proving the per-service targets still work.

### Task 2: Python coverage reporting

**Files:**
- Modify: `services/alert-service/pyproject.toml` (dev extras)
- Modify: `services/command-service/pyproject.toml` (dev extras)
- Modify: `services/query-service/pyproject.toml` (dev extras)
- Modify: `Dockerfile.test.python` (default CMD)
- Modify: `docker-compose.tests.yml` (service `test-libs-python`)

**Interfaces:**
- Consumes: the existing `pytest` entrypoints and `[project.optional-dependencies].dev` lists.
- Produces: every Python test run ends with a `TOTAL` coverage row. The query-service integration run keeps its existing `-o addopts=` entrypoint and stays coverage-free.

- [ ] **Step 1: Note the current query-service test count**

Run: `make test-query`
Expected: exit 0. Record the collected/deselected counts printed by pytest; they must match after the change.

- [ ] **Step 2: Add `pytest-cov` to the three dev extras**

In each of `services/alert-service/pyproject.toml`, `services/command-service/pyproject.toml`, `services/query-service/pyproject.toml`, add one line to the `dev` list:

```toml
    "pytest-cov>=5.0",
```

- [ ] **Step 3: Add coverage flags to the Python test image CMD**

In `Dockerfile.test.python`, replace the final line with:

```dockerfile
CMD ["python", "-m", "pytest", "-v", "--cov=app", "--cov-report=term-missing"]
```

- [ ] **Step 4: Add coverage to the libs/python run**

In `docker-compose.tests.yml`, in `test-libs-python`, replace `pip install -q . pytest pytest-asyncio` with `pip install -q . pytest pytest-asyncio pytest-cov` and `exec python -m pytest -v` with:

```sh
exec python -m pytest -v --cov=cryptoscope_shared --cov-report=term-missing
```

- [ ] **Step 5: Rebuild the Python test images**

Run: `docker compose -f docker-compose.tests.yml build test-command test-query test-alert`
Expected: exit 0 (the dev extras install).

- [ ] **Step 6: Run the full Python suite**

Run: `make test-python`
Expected: exit 0; each service prints a coverage table ending in a `TOTAL` row; the libs table lists only `cryptoscope_shared/...` paths.

- [ ] **Step 7: Confirm query-service deselection is unchanged**

Run: `make test-query`
Expected: exit 0; the same collected/deselected counts as Step 1, plus the coverage table.

### Task 3: Frontend coverage reporting

**Files:**
- Modify: `frontend/package.json` (devDependencies)
- Modify: `frontend/package-lock.json`
- Modify: `frontend/vitest.config.ts`
- Modify: `docker-compose.tests.yml` (service `test-frontend`)

**Interfaces:**
- Consumes: the existing `vitest run` invocation and `npm ci` container flow.
- Produces: every frontend test run ends with an `All files` coverage row.

- [ ] **Step 1: Add the coverage package**

Run on the host, from `frontend/` (Node/npm are required on the host for `make up-all`; this keeps `node_modules` ownership unchanged):

```sh
npm install --save-dev @vitest/coverage-v8@^5.1.0
```

Expected: `package.json` gains `@vitest/coverage-v8` in `devDependencies` and `package-lock.json` is updated.

- [ ] **Step 2: Configure the provider**

In `frontend/vitest.config.ts`, extend the `test` block:

```ts
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    coverage: {
      provider: 'v8',
      reporter: ['text', 'text-summary'],
    },
  },
```

- [ ] **Step 3: Enable coverage in the container run**

In `docker-compose.tests.yml`, in `test-frontend`, replace `npm ci && npx vitest run` with `npm ci && npx vitest run --coverage`.

- [ ] **Step 4: Run the frontend suite**

Run: `make test-frontend`
Expected: exit 0; `npm ci` succeeds (lockfile in sync) and the output ends with a coverage summary containing an `All files` line.

### Task 4: Record the baseline and commit

**Files:**
- Modify: this plan document (baseline section below)

**Interfaces:**
- Consumes: the coverage output from Tasks 1–3.
- Produces: the written baseline every later batch compares against.

- [ ] **Step 1: Run every area**

Run: `make test`
Expected: exit 0 for Go, Python and frontend; capture the `total:` / `TOTAL` / `All files` percentage for each area.

- [ ] **Step 2: Write the numbers into the plan**

Append the table to this document:

```markdown
## Baseline coverage (recorded <date>)

| Area | Coverage |
| --- | --- |
| libs/go | <from total: line> |
| ingest-service | <from total: line> |
| stream-processor | <from total: line> |
| api-gateway | <from total: line> |
| libs/python | <from TOTAL row> |
| command-service | <from TOTAL row> |
| query-service | <from TOTAL row> |
| alert-service | <from TOTAL row> |
| frontend | <from All files row> |
```

- [ ] **Step 3: Commit**

```bash
git add docker-compose.tests.yml Dockerfile.test.python frontend/package.json frontend/package-lock.json frontend/vitest.config.ts services/alert-service/pyproject.toml services/command-service/pyproject.toml services/query-service/pyproject.toml docs/superpowers/plans/2026-12-11-coverage-tooling.md
git commit -m "test(coverage): add coverage reporting and record baseline"
```

## Baseline coverage (recorded 2026-12-11)

| Area | Coverage |
| --- | --- |
| libs/go | config 87.5% · idempotency 4.0% · kafka 63.0% · logging 100% · metrics 55.6% · ratelimit 16.7% · tenant 100% · tracing 85.7% |
| ingest-service | 73.5% |
| stream-processor | 44.5% |
| api-gateway | 71.5% |
| libs/python | 92% |
| command-service | 76% |
| query-service | 79% |
| alert-service | 82% |
| frontend | 67.33% statements (70.04% lines) |
