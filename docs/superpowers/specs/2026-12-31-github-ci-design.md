# Professional GitHub CI for cryptoscope — Design

Date: 2026-12-31
Status: Approved (conversation with repo owner)

## Intent

Recon correction (found during execution, 2026-12-31): the repo DOES have
pre-existing GitHub workflows under `.github/workflows/` — `ci.yaml`,
`docker-publish.yaml`, and `staging.yaml` — missed by the initial survey
because a non-hidden glob skipped the `.github` directory. The existing
`ci.yaml` installs Go/Python natively on the runner, runs suites
sequentially, and swallows `golangci-lint`/`mypy` failures with `|| true`;
`staging.yaml` embeds the same native lint/test gate. This design's Dockerized
workflow replaces `ci.yaml` (deleted) and the native gate inside
`staging.yaml` (rewritten to `make lint` / `make test`).
`docker-publish.yaml` is already fully Dockerized and stays as is.

Add a professional, fully Dockerized CI that gives every PR fast,
clearly-attributed red/green feedback per suite and keeps `main` continuously
verified.

**Hard constraint from the owner:** every test/lint/build command must run
inside Docker, routing through the existing `docker-compose.tests.yml` rig.
Nothing installs Go, Python, or Node directly on the runner.


## Goals

- PRs show isolated, parallel pass/fail per suite (Go, Python, frontend).
- `main` stays continuously verified.
- Proto contract drift is caught: regenerated stubs must match what is committed.
- Broken service Dockerfiles fail the PR, not the deploy.

## Non-goals

- No CD/deploy automation, no image publishing, no external services.
- No changes to the Makefile, compose files, or any service code.

## Approaches considered

1. **Native GitHub Actions jobs** (setup-go/setup-python/setup-node with
   `services:` containers) — faster and native caching, but the owner rejected
   it: all commands must be dockerized.
2. **Wrap the existing Docker rig** (chosen) — parallel jobs, each one a
   `make` target that runs through `docker-compose.tests.yml`. Single source of
   truth with local dev.

## Design

One workflow file: `.github/workflows/ci.yml` on `ubuntu-latest` (Docker +
Compose v2 preinstalled).

- **Triggers:** `push` to `main`, all `pull_request`s; `paths-ignore` for
  markdown/docs; `concurrency` cancels superseded runs per ref.
- **Lint jobs (parallel):** `make lint-go`, `make lint-python`,
  `make lint-frontend`.
- **Test jobs (parallel, existing one-off make targets):** `test-ingest`,
  `test-processor`, `test-gateway`, `test-libs-go`, `test-command`, `test-query`,
  `test-query-integration` (real ClickHouse via compose `depends_on`),
  `test-alert`, `test-libs-python`, `test-frontend`.
- **`proto-check`:** `make proto`, then fail if
  `git diff --exit-code -- proto libs` is dirty.
- **`build-frontend`:** `docker build -f frontend/Dockerfile frontend/`.
- **Backend image builds:** matrix job building all 6 service Dockerfiles
  (`ingest-service`, `stream-processor`, `api-gateway`, `command-service`,
  `query-service`, `alert-service`) so broken Dockerfiles fail the PR.
- **`ci` meta-job:** needs all other jobs; the single required check for
  branch protection.
- Per-job `timeout-minutes` to bound hung runs.

Owner-approved calls:
1. Backend image builds included (costs a few extra CI minutes, catches broken
   Dockerfiles early).
2. Go module cache via GitHub Actions cache: a composite action under
   `.github/actions/go-mod-cache/` that saves/restores the `go-mod-cache`
   Docker volume as a tarball, keyed on `go.work.sum`. Without it, 5 Go jobs
   re-download every module on every PR.

## Validation

- `act`-style dry run is not available; validation is careful YAML review,
   an actionlint pass if available, and confirming each make target referenced
   exists in the Makefile / docker-compose.tests.yml.
