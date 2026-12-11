# Whole-repo refactor, test-coverage raise, and docs rewrite

Date: December 11, 2026
Status: approved design (brainstormed with the user)

## Context

Cryptoscope is a ~455-file, ~50k-line monorepo: six backend services (Go: ingest-service, stream-processor, api-gateway; Python: query-service, command-service, alert-service), a React/TypeScript frontend, protobuf contracts, deploy manifests, and 39 markdown docs. Every service and the frontend already has tests, but there is no coverage measurement anywhere, several files mix multiple responsibilities (alert-service `app/api/routes.py` at 799 lines, api-gateway `internal/gateway/gateway.go` at 610, frontend `AlertRules.tsx` at 831 and `MarketData.tsx` at 604, alert-service `notification_store.py` at 535), and the docs have accumulated long dated narratives that no longer describe the current state cleanly.

The user asked for a whole-repo refactor that keeps functionality, more tests and higher coverage, and rewritten docs.

## Goals

1. Clean and concise internal structure across every area of the repository without losing functionality.
2. Higher test coverage, measured, with no area left worse than its baseline.
3. Current-state documentation rewritten from the code; roadmap slimmed while its history is preserved.

## Non-goals

- No public API, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- No new product features.
- No rewriting of historical records (ADRs, runbooks, superpowers plans/specs, perf report JSON) except to annotate stale ones.

## Decisions (from the user)

| Question | Decision |
| --- | --- |
| Scope priority | Whole repo, breadth-first |
| Change boundary | Internals and internal interfaces may change; public surface stays identical |
| Docs | Current-state docs rewritten + roadmap slimmed (history archived) |
| Delivery | Incremental batches, one commit per green batch |

## Program structure

Nine batches, executed in dependency order, each ending in a commit:

| Batch | Area | Exit criteria |
| --- | --- | --- |
| B0 | Test tooling | Coverage reporting works for Go, Python, and frontend; baseline recorded |
| B1 | Shared libs | `libs/go` modules, `libs/python/cryptoscope_shared`, proto housekeeping; suites + lint green |
| B2 | ingest-service | `make test-ingest` + lint green; coverage ≥ baseline |
| B3 | stream-processor | `make test-processor` + lint green; coverage ≥ baseline |
| B4 | query-service | `make test-query` (+ integration where touched) + lint green; coverage ≥ baseline |
| B5 | command-service | `make test-command` + lint green; coverage ≥ baseline |
| B6 | alert-service | `make test-alert` + lint green; coverage ≥ baseline |
| B7 | api-gateway | `make test-gateway` + lint green; coverage ≥ baseline |
| B8 | frontend | `make test-frontend` + lint green; coverage ≥ baseline |
| B9 | Docs + final verification | Docs rewritten and verified against code; full `make test` + `make lint` green |

## Per-batch protocol

1. Run the area's suite to confirm a green baseline.
2. Record the coverage snapshot.
3. Fill the biggest test gaps (modules with zero tests, error paths, edge cases).
4. Refactor with tests as the safety net.
5. Re-run the area suite and lint; compare coverage against the snapshot. A regression blocks the commit.
6. Commit with the area, a summary of the change, and the coverage delta.

## What "clean and concise" means

Applied per area:

- Delete dead code and unused exports.
- Collapse duplication: two or more copies of the same logic become one helper.
- Split files that mix responsibilities by responsibility, not by size alone.
- Normalize naming, error handling, and logging within a service.
- Simplify convoluted control flow.
- Keep every change reviewable and scoped to its area.

Public behavior is preserved: HTTP routes, proto contracts, DB schema, env vars and their defaults. Internal interfaces may be renamed or moved when the tests prove the same behavior.

## Testing and coverage

- B0 adds coverage reporting to the test stack: Go `-cover`, `pytest-cov`, `@vitest/coverage-v8`.
- Existing integration suites stay in the loop: query-service against real ClickHouse, alert-service against real PostgreSQL.
- Every batch adds tests for untested modules and for behavior the refactor touches; no batch may finish below its baseline.
- No numeric target is promised up front. Before/after per area and the overall delta are reported at the end.

## Documentation

- Rewritten from code: `README.md`, `docs/architecture.md`, `docs/API.md`, `docs/DEPLOYMENT.md`, `docs/SECURITY.md`, `docs/production.md`, `docs/production-topology.md`, `docs/testing.md`, `docs/CONTRIBUTING.md`, `docs/TROUBLESHOOTING.md`, `docs/operations.md`, `docs/performance.md`, `docs/trade-semantics.md`, and the guides under `docs/guides/`.
- `docs/roadmap.md` becomes a short forward-looking document; its dated update log moves to `docs/archive/roadmap-history.md` unchanged.
- ADRs, runbooks, superpowers plans/specs and perf report JSON remain as historical records, annotated only when stale.
- `docs/CHANGELOG.md` records the refactor.
- Every documented route, env var, command and path is checked against the code before being written down.

## Verification

- Per batch: area-targeted suite first; full `make test` and `make lint` at milestones and at the end of B9.
- Claims of success are only made from command output (per AGENTS.md), never assumed.
- If a refactor would change behavior, stop and surface it as a separate decision instead of doing it silently.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Docker test runs are slow | Area-targeted runs per batch; full suite at milestones |
| Integration tests are flaky | Fix with evidence; never silently skip |
| Refactor breaks behavior covered only by integration tests | Keep integration suites in every relevant batch |
| Docs drift again | Docs are rewritten last, verified against code |
| Scope creep within a batch | Batch stays inside its area; cross-area changes become their own batch |

## Done when

The full test suite and linters pass, every area's coverage is at or above its baseline, the current-state docs match the code, the roadmap history is archived and preserved, and the final report lists the coverage deltas and any open items.
