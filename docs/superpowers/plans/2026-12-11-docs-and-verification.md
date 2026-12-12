# Documentation Rewrite and Final Verification Implementation Plan (B9)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rewrite the current-state documentation against the refactored code, slim the roadmap, and run the program's final full verification.

**Architecture:** `docs/` holds three kinds of material. Current-state docs describe how the system works today and must match the code: `README.md`, `architecture.md`, `API.md`, `DEPLOYMENT.md`, `SECURITY.md`, `testing.md`, `operations.md`, `production.md`, `production-topology.md`, `performance.md`, `trade-semantics.md`, `CONTRIBUTING.md`, `TROUBLESHOOTING.md`, and `guides/*.md`. Historical records stay as written: `adr/`, `runbooks/`, `superpowers/`, `perf-reports/`, and `CHANGELOG.md`. `roadmap.md` is a 312-line dated narrative: the history moves to `docs/archive/roadmap-history.md` and is replaced by a short forward-looking roadmap (the spec's remaining work is the source).

**Tech Stack:** Markdown, Docker Compose v2, the full test/lint matrix.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- Documentation only: no code, config, schema, or environment-variable changes. If a doc uncovers a real code mismatch, record it and fix it in a separate tested change, not by editing the doc to match the bug.
- Every claim in a rewritten doc is verified against the code or a command's output - no aspirational documentation.
- ADRs, runbooks, dated superpowers plans/specs, perf reports, and the changelog are records: do not rewrite them.
- One commit per green batch.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.

## Review Focus

- Every service name, route, command, environment variable and diagram in the rewritten docs matches the code.
- The roadmap is forward-looking; the dated narrative is archived unchanged.
- Historical records are byte-identical to their pre-batch versions.
- `make test` and `make lint` are green at the end, and the final coverage numbers are recorded from the command output.

---

### Task 1: Inventory and classify the docs

**Files:** none modified.

- [ ] **Step 1: Read every current-state doc and list what is stale**

For each file in the rewrite list, note the sections that no longer match the code after B0-B8 (service lists, commands, routes, test counts, coverage claims, file paths). Record the classification table in the ledger.

- [ ] **Step 2: Capture the final verification baseline**

Run: `make test` and `make lint`
Expected: both exit 0 (the first time both are fully green). Record the per-area totals.

### Task 2: Rewrite the core docs

**Files:**
- Modify: `README.md`, `docs/architecture.md`, `docs/API.md`

- [ ] **Step 1: README**

Current overview: what Cryptoscope is, the six services and their one-line roles, the data flow, the quick-start commands from the Makefile (`make up`, `make up-all`, `make seed`, `make test`, `make lint`), and pointers to `docs/`. Every command is checked against the Makefile.

- [ ] **Step 2: architecture.md**

The service map, the data flow (ingest → Kafka → stream-processor → ClickHouse/Mongo → query; gateway → command → Postgres → Kafka → alert), the shared libs, the proto contract, tenancy, and the stores. Verify each arrow against the code paths named in `AGENTS.md` and each service's main.

- [ ] **Step 3: API.md**

The REST endpoints grouped by service (query, command, alert, gateway), with method, path, purpose, and the main parameters. Enumerate them from the route decorators (`grep` each service's routes), not from the old doc.

### Task 3: Rewrite the operational docs

**Files:**
- Modify: `docs/DEPLOYMENT.md`, `docs/SECURITY.md`, `docs/operations.md`, `docs/production.md`, `docs/production-topology.md`

- [ ] **Step 1: DEPLOYMENT.md and production docs**

Compose quick start, the test stack, the production entrypoints (`make migrate`, `make k8s-*`, `make swarm-*`), the required secrets/env groups per service (from each service's `settings.py`/`config.go`), and the topology diagrams. Verify every env name and default against the settings files.

- [ ] **Step 2: SECURITY.md**

Authn/authz: Keycloak JWT at the gateway, tenant headers downstream, the shared internal token on REST and gRPC, tenant scoping, secret handling (`SecretBox`, mounted files), and the known gaps recorded in the roadmap. Cross-check against `docs/roadmap.md` history and the code.

- [ ] **Step 3: operations.md and production-topology.md**

Health endpoints, metrics, tracing, backups/restore pointers to the runbooks, the migration lock, and the scaling topology. Keep links to the runbooks rather than duplicating them.

### Task 4: Rewrite the contributor docs

**Files:**
- Modify: `docs/testing.md`, `docs/CONTRIBUTING.md`, `docs/TROUBLESHOOTING.md`, `docs/performance.md`, `docs/trade-semantics.md`, `docs/guides/*.md`

- [ ] **Step 1: testing.md**

The test matrix: which `make test-*` target runs what, which tests need Postgres/ClickHouse/Mongo/Redis from the test stack, coverage tooling, and how to add a test. Verify every target against the Makefile.

- [ ] **Step 2: CONTRIBUTING.md and TROUBLESHOOTING.md**

The workflow from `AGENTS.md`: read the service README and docs, keep changes scoped, run the narrowest target first, the conventions per language, and common failures (docker compose version, missing test services, lint environment).

- [ ] **Step 3: performance.md, trade-semantics.md, guides/**

Re-check each number and claim against the current code or the perf reports; update the commands and file paths; keep the guides' intent but correct stale paths and flags.

### Task 5: Slim the roadmap

**Files:**
- Create: `docs/archive/roadmap-history.md`
- Modify: `docs/roadmap.md`

- [ ] **Step 1: Archive the narrative**

Move the dated sections of `docs/roadmap.md` verbatim into `docs/archive/roadmap-history.md` with a one-line header saying it is the historical record.

- [ ] **Step 2: Write the short roadmap**

The new `docs/roadmap.md` states only what is open and next: the known gaps still visible in the code (alert-service route isolation per `AGENTS.md`, the deferred review minors where they matter, and any spec-remaining work), each with one line of context and a pointer to the history file.

### Task 6: Final verification and commit

- [ ] **Step 1: Full test matrix**

Run: `make test`
Expected: exit 0 across Go, Python, and frontend. Record every area's total.

- [ ] **Step 2: Full lint**

Run: `make lint`
Expected: exit 0 across Go, Python, and frontend.

- [ ] **Step 3: Final report**

Write `docs/superpowers/reports/2026-12-12-final-verification.md` with the per-area test counts and coverage numbers from the command output, and the batch commits (B0-B9).

- [ ] **Step 4: Confirm the historical records are untouched**

Run: `git diff --stat <batch-base> -- docs/adr docs/runbooks docs/perf-reports docs/CHANGELOG.md`
Expected: no output.

- [ ] **Step 5: Commit**

```bash
git add README.md docs
git commit -m "docs: rewrite the current-state docs and archive the roadmap history"
```
