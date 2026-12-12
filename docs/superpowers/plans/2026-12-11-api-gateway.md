# api-gateway Refactor Implementation Plan (B7)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean up api-gateway and lift it from 71.5% coverage by testing the query client, JWKS/JWT handling, config parsing, and the gateway's weakest functions, plus guarding the coverage pipeline.

**Architecture:** `internal/gateway` is the healthy core (80.5%, ~2,400 lines with strong tests). The uncovered weight is at the edges: `internal/client` (10.3%, a thin gRPC wrapper), `cmd/gateway` (0%, process wiring), `internal/auth` (63.8%, the JWKS cache and token validation), and `internal/config` (72.6%, environment parsing and fail-closed validation). The plan tests those seams and leaves `main` as wiring.

**Tech Stack:** Go 1.25, gRPC, Keycloak JWKS (httptest in tests), Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-11-whole-repo-refactor-design.md`

## Global Constraints

- No public HTTP route, protobuf contract, database schema, or environment-variable changes. Behavior stays identical.
- Internals and internal interfaces may change; callers inside the repo may be updated in this same batch.
- One commit per green batch.
- Coverage must not regress below the area baseline: api-gateway 71.5%.
- Claims of success come only from command output, never assumption.
- Every command runs through Docker via `make`.
- The masked `go tool cover` pipeline in `test-gateway` is fixed in this batch.

## Review Focus

- Interval names map exactly as before, including an unknown name falling back to 1m.
- The internal service token is attached as outgoing gRPC metadata only when configured.
- A JWKS key for a known `kid` is served from cache with no network call; an unknown `kid` refreshes once; a failed refresh is an error.
- Token validation still rejects the wrong algorithm, a missing `tenant_id` claim, a wrong issuer/audience, and an expired token.
- The auth middleware keeps its statuses and bodies (401 for missing/malformed/invalid, 403 for a missing tenant claim) and still copies the tenant headers and context.
- Config defaults, env-var names, and validation messages are unchanged; production still fails closed.
- The `test-gateway` coverage pipeline exits non-zero when the tests or the coverage tool fail.

---

### Task 1: Baseline

**Files:** none.

- [ ] **Step 1: Baseline suite**

Run: `make test-gateway`
Expected: exit 0; `total: (statements) 71.5%`; per package: auth 63.8%, client 10.3%, config 72.6%, gateway 80.5%, cmd/gateway 0%.

### Task 2: Guard the test-gateway coverage pipeline

**Files:**
- Modify: `docker-compose.tests.yml` (`test-gateway` entrypoint)

- [ ] **Step 1: Apply the guard**

```sh
        go test ./... -count=1 -coverprofile=/tmp/coverage.out || exit 1
        go tool cover -func=/tmp/coverage.out > /tmp/cover.txt || exit 1
        tail -n 1 /tmp/cover.txt
```

- [ ] **Step 2: Verify**

Run: `make test-gateway`
Expected: exit 0 and a final `total: (statements) NN.N%` line at or above 71.5%.

### Task 3: Query client tests

**Files:**
- Test: `services/api-gateway/internal/client/query_test.go` (extend the existing file)

**Interfaces:**
- Consumes: `intervalFromString`, `QueryClient`, `NewQueryClient`, `(*QueryClient).withAuth`, `GetCandles`, `GetIndicator`, `ListSymbols`, `SearchSymbols`, `Close`.

- [ ] **Step 1: Write the tests**

- `TestIntervalFromString`: `1m/5m/1h/1d` map to their enums; `"7m"` falls back to `INTERVAL_1M`.
- A fake implementing `cryptov1.QueryServiceClient` (all four methods) records requests and returns canned responses or errors:
  - each method maps its arguments into the request (tenant, symbol, interval enum, range/type/period/query/limit) and returns the response slice;
  - each method wraps an RPC error with its prefix (`get candles:`, `get indicator:`, `list symbols:`, `search symbols:`).
- `TestWithAuthAddsTheTokenOnlyWhenSet`: outgoing metadata contains `x-internal-auth` for a non-empty token and nothing for an empty one.
- `TestNewQueryClientDialsAndCloses`: start a real `cryptov1.RegisterQueryServiceServer` on `net.Listen("tcp", "127.0.0.1:0")`, build via `NewQueryClient(addr, "token")`, call `ListSymbols`, and `Close` without error.

- [ ] **Step 2: Run**

Run: `make test-gateway`
Expected: exit 0; `internal/client` rises from 10.3%.

### Task 4: JWKS and JWT tests

**Files:**
- Test: `services/api-gateway/internal/auth/jwt_test.go` (extend the existing file)

**Interfaces:**
- Consumes: `CachingKeyStore`, `NewKeyStore`, `Refresh`, `KeyFunc`, `Validate`, `decodeRSAPublicKey`, `AuthMiddleware`, `ExtractTenantID`, `ExtractTenantSlug`, `ExtractRealmRoles`, `HasRealmRole`.

- [ ] **Step 1: Write the tests**

Generate one RSA key in a helper and serve its JWK (kid `test-key`) from an `httptest` server.

- `TestRefreshStoresUsableKeys`: Refresh → KeyFunc resolves the kid without another network call (count server hits).
- `TestKeyFuncRefreshesForAnUnknownKid`: unknown kid → one refresh, then found.
- `TestKeyFuncFailsWhenRefreshFails`: server returns 500 → error mentioning `key refresh failed`.
- `TestRefreshRejectsUnusableJWKS`: empty keys, non-RSA kty, bad `n`/`e`, and non-OK status each error.
- `TestDecodeRSAPublicKeyPadsShortExponents`: a 1-byte and an 8-byte exponent.
- `TestValidateAcceptsAValidToken` and rejects: HS256, expired, wrong issuer, wrong audience, missing `tenant_id`.
- `TestAuthMiddleware`: missing header 401, `Basic x` 401, invalid token 401, valid token without tenant 403, and success sets `X-Tenant-Id`/`X-Tenant-Slug` plus `tenant.FromContext`.
- `TestExtractHelpersHandleNilAndWrongTypes`: both extractors, realm roles (missing, wrong type, non-string entries), `HasRealmRole`.

- [ ] **Step 2: Run**

Run: `make test-gateway`
Expected: exit 0; `internal/auth` rises from 63.8%.

### Task 5: Config tests

**Files:**
- Test: `services/api-gateway/internal/config/config_test.go` (extend the existing file)

- [ ] **Step 1: Write the tests**

- `TestLoadReadsEveryVariable`: `t.Setenv` each variable (including `REDIS_PASSWORD_FILE` pointing at a temp file, `CORS_ALLOWED_ORIGINS`, secrets via `_FILE`) and assert every field.
- `TestLoadKeepsDefaults` with the environment cleared.
- `TestLoadSecretFiles`: file contents are trimmed; an unreadable file and an empty file panic.
- `TestParseBoolEnv` table: `true/1/TRUE/false/0/nonsense`.
- `TestParseCORSOrigins`: empty, whitespace, comma list.
- `TestRateLimitRefresh`.
- `TestValidateProductionFailsClosed`: missing Redis password file, missing TLS, empty/wildcard/path-bearing CORS, a short stream token, a short internal token.
- `TestValidateDevModeNeedsADevelopmentLabel`: each development label accepted; `production` and `""` rejected.
- `TestValidateRequiresJWKSWhenDevModeIsOff`: empty values and non-absolute URLs rejected.
- `TestIsDevelopmentEnvironment`.

- [ ] **Step 2: Run**

Run: `make test-gateway`
Expected: exit 0; `internal/config` rises from 72.6%.

### Task 6: Gateway package edges and the environment helper

**Files:**
- Modify: `services/api-gateway/cmd/gateway/main.go` (extract `environment()`)
- Test: `services/api-gateway/cmd/gateway/main_test.go` (new)
- Test: the `internal/gateway` files with the lowest function coverage.

- [ ] **Step 1: Cover the gateway package's weakest functions**

Run `go test ./internal/gateway/ -coverprofile=/tmp/gw.out && go tool cover -func=/tmp/gw.out | sort -k3 -n | head -15`, then write focused tests for the lowest functions (expected candidates: error branches in `admin.go`, `middleware.go`, `security.go`, `stream.go`). Behavior must not change.

- [ ] **Step 2: Extract and test the environment helper**

Move the `CRYPTOSCOPE_ENV`/`APP_ENV`/`ENVIRONMENT` loop from `main` into `environment() string` (identical behavior). Test precedence, trimming, and the empty case with `t.Setenv`. `main`'s process wiring stays uncovered by design (recorded in the coverage table).

- [ ] **Step 3: Run**

Run: `make test-gateway`
Expected: exit 0; `internal/gateway` rises above 80.5%, `cmd/gateway` above 0%.

### Task 7: Verify and commit

- [ ] **Step 1: Suite**

Run: `make test-gateway`
Expected: exit 0; `total:` at or above 71.5% (record the actual number).

- [ ] **Step 2: Lint**

Run: `make lint-go`
Expected: exit 0.

- [ ] **Step 3: Record coverage**

Append a `## Coverage after B7 (recorded <date>)` table with the per-package numbers next to the 71.5% baseline.

- [ ] **Step 4: Commit**

```bash
git add services/api-gateway docker-compose.tests.yml docs/superpowers/plans/2026-12-11-api-gateway.md
git commit -m "refactor(gateway): test the query client, JWKS handling, and config"
```

## Coverage after B7 (recorded 2026-12-12)

| Package | Before | After |
| --- | --- | --- |
| cmd/gateway | 0% | 6.6% (`environment()` covered; process wiring stays uncovered by design) |
| internal/auth | 63.8% | 95.3% |
| internal/client | 10.3% | 96.6% |
| internal/config | 72.6% | 96.8% |
| internal/gateway | 80.5% | 90.9% |
| **total** | **71.5%** | **87.1%** |

Noted, not changed: `Config.RateLimitRefresh` divides 60 by the per-minute rate in integers, so the default 120 yields a 0s refresh; the test characterizes it (`internal/config/config_test.go`).
