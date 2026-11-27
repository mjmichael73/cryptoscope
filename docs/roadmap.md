# Roadmap and review findings

Status reviewed on **November 15, 2026** against the checked-in source and deployment configuration. Checkboxes describe repository evidence, not production verification. No test suites or deployments were run for this review.

**Update, November 27, 2026:** alert-service rolling close history is now persisted. Every `candle_updated` event upserts its close into the `price_history` table (migration `0006_price_history`), writes prune each series to `PRICE_HISTORY_MAXLEN`, and startup hydrates the comparator windows from PostgreSQL instead of starting warm. Closes are keyed by tenant as well as symbol and interval, and an administrator with the Keycloak `admin` realm role can queue a backfill from the new Admin page: `POST /v1/admin/price-history/backfill` returns `202` with a persisted job, an alert-service worker fetches a bounded candle range from query-service and records progress in `backfill_jobs`, and the page polls the job list until it succeeds or fails.

**Update, November 27, 2026:** ingest-service now reports source coverage. Each provider poll returns the ticks it priced plus a reasoned miss for every requested symbol it could not price, the scheduler logs empty and partial batches with the missing symbols, and the metrics server exports `cryptoscope_ingest_fetch_total{source,outcome}`, `cryptoscope_ingest_ticks_fetched_total`, `cryptoscope_ingest_missing_symbols_total{source,symbol}`, and `cryptoscope_ingest_last_success_timestamp_seconds`. A batch where every symbol failed is no longer indistinguishable from a healthy empty poll.

**Update, November 27, 2026:** malformed tick payloads are no longer dropped silently. The stream processor copies them to `market.ticks.dlq` with their source topic, partition, offset, key, and parse error, and commits the source offset only after that copy is durable; a failed dead-letter publish leaves the message uncommitted for redelivery.

**Update, November 27, 2026:** Coinbase ticks are now published under the quote they were priced in (`BTCUSD` for the `BTC-USD` product) instead of the requested `BTCUSDT` symbol, so USD and USDT quotes no longer blend into one candle series.

**Update, November 27, 2026:** internal service authentication is implemented. The gateway presents a shared `INTERNAL_AUTH_TOKEN` on every request it proxies to the query (HTTP and gRPC), command, and alert services, and those services reject requests that do not carry it with `401`, so the tenant headers they trust can only arrive through the gateway. The token is required in production (mounted as a secret file, at least 16 characters), the Kubernetes secret and Deployment env wiring carry it, the Compose stack publishes the internal service ports on loopback only, and the existing Kubernetes NetworkPolicies already admit ingress only from the gateway and Prometheus. Details are in the annotated P1 entry below.

**Update, November 27, 2026:** `docs/production-topology.md` now documents the supported production topologies and secret delivery for both Swarm and Kubernetes, written from the checked-in files and a `kubectl kustomize` render of both overlays rather than from the previous prose. Writing it surfaced configuration gaps in the Kubernetes path that were not recorded before, listed under delivery priority 3.

**Update, November 26, 2026:** alert-service tenant enforcement is implemented and covered by route tests, ingestion dedupe now represents successful publication and is covered by a publish-failure retry test, the gateway allows `Idempotency-Key` in CORS preflight with a preflight test, and SSE now uses tenant-bound short-lived stream tokens with per-series fan-out and isolation tests, and gateway candle export serves real CSV and JSON downloads (see the annotated entries below). The staging overlay no longer enables the auth bypass: the gateway accepts `DEV_MODE=true` only in an explicitly development environment, and staging runs with `DEV_MODE=false` and `CRYPTOSCOPE_ENV=staging`, so it requires Keycloak like production. Local setup documentation now points at the existing `.env.example`, which already carries the shared PostgreSQL DSN; the external `shared-services-network` and shared PostgreSQL service remain prerequisites. The remaining findings and priorities are unchanged.

## Current capability

The repository contains application paths for polling Binance/Coinbase, producing Kafka ticks, creating interval candles, querying candle and symbol coverage, managing watchlists and alert rules, evaluating alert triggers, sending optional notifications, and presenting the data through a React SPA. Ingestion classifies every provider poll as success, partial, empty, or error and records the symbols it could not price. Alert evaluation keeps its rolling closes in PostgreSQL and can rebuild one series from historical candles through an admin-only backfill. The gateway supports Keycloak JWT validation, rate limiting, tenant propagation, and a tenant-bound SSE candle stream authorized by short-lived stream tokens. Every gateway-to-service request also carries a shared internal token that the downstream services verify, so their tenant headers are only trusted on that path. The local Compose file relies on external PostgreSQL/network setup and is not a self-contained stack.

Kubernetes and Swarm deployment definitions exist, but their presence does not establish a complete or secure production deployment. Kubernetes base manifests expect external infrastructure/secrets, the staging overlay now runs with gateway authentication enabled, and the Swarm file wires external services and secrets. Resolve the findings below before exposing a multi-tenant deployment.

## Prioritized confirmed bugs

### P1 — Internal services trusted gateway headers without authenticating the gateway (resolved November 27, 2026)

After tenant scoping moved into the services, the gateway-forwarded `X-Tenant-Id` became an authorization input. Nothing in the query, command, or alert service verified that a request actually came from the gateway, so any caller that could reach ports 8001/9001, 8002, or 8003 directly could present an arbitrary tenant identity and read or write that tenant's data. Compose also published those ports on the host and placed every container on one flat network.

**Resolution:** authenticate the gateway to the services with a shared token that every service verifies, and keep the ports off untrusted networks.

**Resolved November 27, 2026:** `cryptoscope_shared.internal_auth` adds an ASGI middleware that compares the `X-Internal-Auth` header in constant time and rejects mismatches with `401`, leaving `/healthz` open for orchestrator probes. The gateway sends `INTERNAL_AUTH_TOKEN` with every proxied command and alert request and as gRPC metadata to query-service; query-service validates it on both surfaces through a server interceptor. The gateway strips any client-supplied `X-Internal-Auth` header before proxying so a caller cannot smuggle its own value. Settings require the token from a mounted `INTERNAL_AUTH_TOKEN_FILE` with at least 16 characters when `CRYPTOSCOPE_ENV=production`, and an unset token keeps the check disabled only for local development. Compose binds the three service ports to `127.0.0.1`, the Swarm and Kubernetes definitions inject the token from their secret stores, and the existing NetworkPolicies already restrict ingress to the gateway. Python and Go tests cover the middleware, the gRPC interceptor, the proxied header, header stripping, and production validation.

These were found by static inspection. The documentation change records them; it does not change runtime code.

### P1 — Alert routes do not enforce tenant ownership (resolved November 26, 2026)

`services/alert-service/app/api/routes.py` accepts optional caller-supplied `tenant_id` filters for listing rules and triggers. The gateway forwards the authenticated tenant in headers, but the alert routes do not derive scope from that identity. `get_alert_rule`, `acknowledge_trigger`, and `clear_triggers` query or mutate records without tenant predicates. A caller with a valid account can supply another tenant ID to read its lists, fetch a rule by ID, acknowledge another tenant's trigger, or delete trigger history across tenants. The service routes are reachable through authenticated gateway paths, so gateway authentication alone does not prevent this.

**Resolution:** require a trusted tenant identity at the alert-service boundary (or an equivalent verified internal contract), remove caller-selected tenant filters from public routes, and include tenant ID in every select/update/delete predicate. Add cross-tenant route tests for list, detail, acknowledge, and clear operations.

**Resolved November 26, 2026:** `app/api/deps.py` resolves the tenant from the gateway-forwarded `X-Tenant-Id` header and rejects a missing or non-UUID identity with `401` (tenant columns are UUIDs). All list/detail/acknowledge/clear routes scope by that identity, the public `tenant_id` query filter is gone, and another tenant's rule or trigger yields `404`. `tests/test_routes.py` covers list, detail, acknowledge, and clear across tenants. Because the header is trusted, keep the service reachable only through the gateway; that boundary requirement remains open under delivery priority 1.

### P1 — Failed Kafka publish can permanently suppress an ingested tick (resolved November 26, 2026)

`services/ingest-service/internal/pipeline/pipeline.go` called `Deduper.FirstSeen` before publishing. `libs/go/idempotency/idempotency.go` committed the key immediately with `SETNX`; ingestion configures a 24-hour TTL. If Kafka publish failed, a later scheduler retry saw the key and skipped the tick even though it was never published.

**Resolution:** make dedupe state represent successful publication, use a claim/complete or pending-state protocol, or use a transactional/outbox approach. Preserve concurrent duplicate protection and cover the publish-failure retry path.

**Resolved November 26, 2026:** the store now uses a token-guarded claim/confirm/release protocol. `Claim` reserves the key with `SETNX` for a 30-second in-flight window and rejects concurrent claimants; `Confirm` marks it completed for the configured 24-hour TTL only while the claim token still owns it; `Release` deletes only that token's reservation. The pipeline confirms after a successful Kafka publish and releases the claim on publish failure, so the next poll republishes the tick instead of skipping it. Confirm and release compare the token inside Lua scripts, so a stale worker cannot overwrite or delete a newer reservation. `TestProcessPublishFailureDoesNotSuppressRetry` covers failure, retry, and post-success dedupe.

### P1 — SSE does not serve the requesting tenant or market series (resolved November 26, 2026)

`services/api-gateway/internal/gateway/stream.go` polled ClickHouse with an empty tenant ID, hardcoded `BTCUSDT` and three intervals, and broadcast every candle to every connected client. It did not read the authenticated tenant, requested symbol, or requested interval. In addition, browser `EventSource` cannot attach the Bearer token stored by the frontend, so the authenticated production gateway rejected the connection.

**Resolution:** define a tenant-bound stream request contract, authorize it using a transport that supports credentials (or a short-lived stream token), query only the authenticated tenant and requested series, and cover reconnect and isolation behavior.

**Resolved November 26, 2026:** the gateway now issues HMAC-SHA256 stream tokens at `POST /v1/candles/stream-token`; each token is bound to one tenant, symbol, and interval and expires after `STREAM_TOKEN_TTL_SECONDS` (default 60). `GET /v1/candles/stream` accepts the token in its query string (or a Bearer header for non-browser clients), rejects mismatched series and expired tokens with `401`, and takes tenant identity from the token rather than request headers. `StreamHub` now polls each distinct tenant/symbol/interval subscription once per tick and delivers candles only to clients subscribed to that series; the hardcoded `BTCUSDT` broadcast and wildcard CORS origin are gone. The frontend hook mints a fresh token per connection attempt, so reconnect backoff and token refresh work together. Go tests cover token tampering, expiry, series binding, route authentication, and cross-tenant fan-out; the frontend hook tests cover token URL construction and reconnection. Stream tokens still appear in query strings, so access logs must not record query parameters beyond the 60-second lifetime.

### P2 — Production browser writes fail CORS preflight (resolved November 26, 2026)

`services/api-gateway/internal/gateway/security.go` allows `Content-Type`, `Authorization`, and tenant headers, but omits `Idempotency-Key`. The frontend adds that header to every non-GET request in `frontend/src/api/client.ts`. A browser frontend on a separate allowed origin will preflight these requests and refuse to send them because the required header is not listed in `Access-Control-Allow-Headers`.

**Resolution:** allow `Idempotency-Key` and test preflight with the exact headers used by the frontend.

**Resolved November 26, 2026:** the CORS middleware lists `Idempotency-Key` in `Access-Control-Allow-Headers`, and `TestCORSPreflightAllowsFrontendWriteHeaders` in `internal/gateway/security_test.go` drives an `OPTIONS` preflight with the headers the frontend sends (`content-type`, `authorization`, `idempotency-key`) and asserts each is allowed along with `POST`.

### P2 — Gateway candle export ignores the requested format

`services/api-gateway/internal/gateway/gateway.go` implements `/v1/candles/export` by fetching candles and returning JSON with a `format` field. It does not emit CSV or delegate to query-service's CSV implementation. A `format=csv` request therefore receives JSON.

**Resolution:** implement the gateway response serialization and content headers for both formats, or proxy to the query-service export route; test downloaded CSV and JSON responses.

**Resolved November 26, 2026:** `/v1/candles/export` now serializes the query-service candles itself. `format=csv` (the default) returns `text/csv; charset=utf-8` with the `open_time_ms,open_time,open,high,low,close,volume` header matching the query-service export, `format=json` returns a flat JSON array with an ISO-8601 `open_time`, and both set `Content-Disposition` with a sanitized `<symbol>_<interval>_candles.<format>` filename. An unknown format returns `400`. Gateway tests cover CSV and JSON downloads, the empty-result shapes, tenant-scoped query arguments, and the unsupported-format rejection.

## Other correctness and reliability work

- **P2 — Clean-checkout Compose startup is not self-contained.** `docker-compose.yml` requires `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, `MONGO_ROOT_USERNAME`, `MONGO_ROOT_PASSWORD`, and `POSTGRES_DSN`, references an external `shared-services-network`, and assumes PostgreSQL is already running there. The repository now ships `.env.example`, but it does not define a Postgres service in this Compose file. Either include PostgreSQL and an example local environment/network setup, or provision/document the shared dependency as an explicit prerequisite. Ensure first-run instructions work from a clean checkout.

**Partially addressed November 26, 2026:** the existing `.env.example` is now referenced by the setup docs and satisfies the Compose file's required values (verified with `docker compose config`). The external `shared-services-network` and the shared PostgreSQL instance remain deliberate prerequisites; the Compose file intentionally does not provide PostgreSQL, so first-run setup still requires those shared services and the `.env` values. Runtime startup against the shared instance was verified with `make seed` and the candle export endpoint.
- **P2 — Failed exchange fetches can look like empty successful batches (resolved November 27, 2026).** `services/ingest-service/internal/source/coinbase.go` skipped per-product errors and returned nil error; Binance returned a successful empty result when requested symbols were absent, so a fully failed poll looked healthy and nothing in the scheduler or metrics distinguished it.

  **Resolved November 27, 2026:** `source.Fetch` now returns a `FetchResult` with the priced ticks plus a `SymbolMiss` for every requested symbol it could not price (`not_listed`, `unparsable_price`, `unsupported_symbol`, or `request_failed`). Coinbase still keeps a single failed product from failing the batch, but reports it instead of dropping it. The scheduler warns on empty and partial batches and names the missing symbols and reasons, and the ingest metrics server exports fetch outcomes, ticks fetched, missing symbols, and a last-success timestamp that only advances when a poll returned a tick. Tests cover missing and unparsable Binance symbols, failed and unsupported Coinbase products, partial batches, scheduler recording, and metric classification. Retry policy is unchanged: the next scheduled poll retries every missed symbol.
- **P2 — Malformed tick messages are acknowledged after being dropped (resolved November 27, 2026).** `services/stream-processor/internal/etl/etl.go` logged malformed JSON and returned nil, allowing the consumer to commit the message with no copy retained.

  **Resolved November 27, 2026:** malformed payloads are published to `market.ticks.dlq` (configurable with `KAFKA_TOPIC_TICKS_DLQ`) as a dead-letter record carrying the source topic, partition, offset, key, parse error, failure time, and the original bytes as base64. The processor returns success only after that publish succeeds, so the consumer commits the source offset only once the copy is durable; a dead-letter publish failure returns an error and leaves the offset uncommitted for redelivery. The DLQ producer uses the same Kafka transport security as the rest of the processor. `TestHandleDeadLettersMalformedPayload`, `TestHandleReturnsErrorWhenDeadLetterPublishFails`, and the end-to-end malformed-tick test cover the path.
- **P2 — Coinbase USD prices are labeled as USDT symbols (resolved November 27, 2026).** `toProduct` maps `BTCUSDT` to Coinbase `BTC-USD`, but the resulting USD price was published with the original `BTCUSDT` symbol and combined with Binance USDT prices. That mixed quote currencies in candle aggregation.

  **Resolved November 27, 2026:** the source now labels each tick with the quote it was actually priced in. `toProduct` still resolves the request to the Coinbase product, but `fetchOne` publishes the symbol derived from that product (`BTC-USD` becomes `BTCUSD`), so USD and USDT quotes aggregate into separate candle series instead of one blended bar. No conversion is applied; clients that want a USDT series read the Binance series, and symbol search now shows both. `TestCoinbaseFetchUsesThePricedQuoteSymbol` and `TestProductSymbol` cover the mapping.
- **P2 — Alert evaluation uses process-local price history (resolved November 27, 2026).** `services/alert-service/app/infra/consumer.py` kept rolling closes only in `PriceHistory`; a restart lost prior samples required for percentage-change/window comparisons, leaving those rules unable to fire until a full window refilled.

  **Resolved November 27, 2026:** closes are written to the new `price_history` table on every `candle_updated` event and pruned to `PRICE_HISTORY_MAXLEN` per series, and startup restores the in-memory windows from PostgreSQL. The series key now includes the tenant, so one tenant's closes can no longer feed another tenant's evaluation. A database write failure is logged and does not suppress evaluation of the event that arrived. Administrators can repopulate a series from historical ClickHouse candles with `POST /v1/admin/price-history/backfill`, which the gateway exposes only to tokens carrying the `admin` realm role and which the alert service accepts only from the gateway's internal token. Import runs as an asynchronous job: the request returns `202`, an alert-service worker claims the row with `FOR UPDATE SKIP LOCKED`, reads a range capped by the history size from query-service, and records `pending`/`running`/`succeeded`/`failed`/`cancelled` plus imported and stored counts for the polling Admin UI; stale running jobs fail after a 15-minute lease, and admins can cancel a queued or running job from the same page, with the worker stopping at its next checkpoint. Failed jobs can be retried in place, which clears the error and queues one new attempt. Tests cover history restore and pruning semantics, tenant isolation, write-failure tolerance, job creation and tenant-scoped list/detail, the worker's success and failure paths, the query-service client, the admin role guard, and the Admin UI.

## Delivery priorities

### 1. Tenant and request security

- [x] Enforce tenant scope on every alert-service read and mutation, with cross-tenant regression coverage. (November 26, 2026)
- [x] Include `Idempotency-Key` in production CORS allow headers and validate browser preflight. (November 26, 2026)
- [x] Bind SSE connections to the authenticated tenant and requested series with a short-lived stream token. (November 26, 2026)
- [x] Review internal service exposure and require authentication/network policy at the service boundary where traffic can bypass the gateway. (November 27, 2026)
- [x] Remove or clearly gate the staging `DEV_MODE=true` overlay before any shared or externally reachable staging environment. (November 26, 2026)

### 2. Data integrity

- [x] Correct ingestion dedupe ordering so publish failures remain retryable. (November 26, 2026)
- [x] Decide and implement dead-letter handling for malformed processor messages. (November 27, 2026)
- [x] Prevent mixed USD/USDT source values from entering the same candle series. (November 27, 2026)
- [x] Add explicit partial-source/empty-poll observability. (November 27, 2026)
- [x] Define restart behavior for alert windows and preserve required history. (November 27, 2026)

### 3. Production operations

- [ ] Add load tests and publish measured API/streaming latency and throughput baselines.
- [ ] Define service-level indicators, objectives, alert thresholds, and operational runbooks.
- [ ] Verify backups and restore procedures for PostgreSQL, ClickHouse, MongoDB, Kafka, Redis, and observability state as applicable.
- [ ] Exercise broker, database, and downstream outage recovery and consumer replay behavior.
- [x] Document supported production topology, required external infrastructure, and secret delivery for both Swarm and Kubernetes. (November 27, 2026)

**Documented November 27, 2026:** `docs/production-topology.md` records what each path deploys (from a rendered `kubectl kustomize` of both overlays), the ports and replica counts, the per-secret delivery mechanism against the service config loaders, the production validation rules, rotation order, and the gaps below. Neither path was deployed to a cluster for this documentation.

Configuration gaps recorded while writing that page, none verified against a live cluster:

- The Kubernetes manifests have no secured Kafka wiring: every service points at plaintext `kafka:9092`, the Secret carries no SASL or CA keys, and the production overlay sets neither `CRYPTOSCOPE_ENV` nor `CORS_ALLOWED_ORIGINS`. Setting `CRYPTOSCOPE_ENV=production` there fails Python startup until `_FILE` mounts and SASL_SSL settings are added, so the file-backed production validation is currently bypassed on that path while Swarm satisfies it.
- The Kubernetes datastore NetworkPolicies select in-namespace `app: postgres|clickhouse|mongo|redis|kafka` pods, but the base deploys none of them; with default deny in place, managed external endpoints are unreachable until `ipBlock` egress rules are added.
- Neither path terminates TLS: the Swarm stack publishes plaintext 80/8080, and the Kubernetes Ingress omits a `tls` block. The Kubernetes path also has no `imagePullSecrets`, no external secret operator, and a committed placeholder Secret.
- Kubernetes ships Fluent Bit and Loki but not the Prometheus, Grafana, Jaeger, or OpenTelemetry collector that services and NetworkPolicies reference.
- `command-service` runs `alembic upgrade head` from every replica on both paths (an initContainer in Kubernetes, a shell prefix in Swarm with `replicas: 2` despite a comment asking for 1), so concurrent migrations are possible.
- The Swarm stack defines no health checks and no autoscaling, and its Keycloak service runs `start-dev` without a published port, so browsers cannot reach that issuer without an external TLS front.

## Capability follow-ups

- [ ] Decide whether to add persistent market-source coverage/quality status.
- [x] Revisit analytics breadth after data-series semantics are corrected. (November 27, 2026) Added ATR, Stochastic (%K/%D), Williams %R, CCI, OBV, VWAP, and ROC indicators on top of the separated USD/USDT candle series.
- [ ] Keep SSE behavior and authentication documented as it evolves; no WebSocket endpoint is implemented.

## Targets and evidence

| Measure | Target | Current evidence |
| --- | --- | --- |
| Tenant data isolation | No cross-tenant reads or writes | Alert-service routes scope from the gateway-forwarded tenant with cross-tenant route tests; SSE subscriptions are tenant- and series-bound with isolation tests; downstream services require the gateway's shared internal token, backed by loopback-only Compose ports and NetworkPolicies that admit only the gateway (plus alert-service's backfill reads of query-service) |
| API p95 latency | Establish target after load test | Not measured in this review |
| Availability objective | Define SLO and error budget | Not established |
| Tests | Meaningful tests for critical paths | Go, Python, and frontend test targets exist; not run for this review |
| Notifications | Multiple optional channels | SMTP, Slack, Telegram, and generic webhook implementations exist |
| Production deployment | Repeatable secure deploy and restore | Compose, Swarm, and Kustomize assets exist and are documented in [production topologies](production-topology.md); integration and recovery not verified |
