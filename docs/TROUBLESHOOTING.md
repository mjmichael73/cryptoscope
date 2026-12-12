# Troubleshooting

## Compose does not start

- Confirm Docker Engine and Docker Compose v2 are installed and running.
- Run `make ps` and `make logs` to identify the failing container.
- Check host port conflicts for 5173, 8080, 8081, 5432, 8123, 9000, 9090, and 3000.
- Use `make down` to stop the stack. It also removes volumes and deletes local database state.

## UI loads but API requests fail

- Confirm `api-gateway` is healthy with `curl http://localhost:8080/healthz`.
- In local Compose, inspect the frontend nginx proxy and gateway service logs.
- Local Compose enables development authentication behavior. A direct API call can send `X-Tenant-Id`; the frontend demo proxy uses the seeded demo UUID.
- Alert-rule and trigger endpoints return `401` for the gateway's `demo-tenant` fallback because tenant IDs are UUIDs; send the seeded demo UUID instead.
- If testing OIDC, check Keycloak at `http://localhost:8081`, configured frontend issuer/client values, and the demo password.
- For a browser client on a separate origin, confirm the origin is listed in the gateway's `CORS_ALLOWED_ORIGINS`. The CORS allow headers include `Idempotency-Key`, so preflight should succeed for allowed origins.

## No candles appear

- Check ingest logs for Binance/Coinbase polling errors and verify configured symbols are available from both exchanges.
- Confirm Kafka is reachable and the tick topic matches across ingest and processor configuration.
- Check stream-processor logs, ClickHouse connectivity, and configured tenant ID.
- Ingestion claims a Redis dedupe key before Kafka publication and confirms it only after the broker accepts the tick; a failed publish releases the claim, so the next poll retries it.
- Coinbase trades USD pairs, so a `BTCUSDT` request is fetched as `BTC-USD` and published as the separate `BTCUSD` series; USD and USDT quotes are never blended into one candle.

## Live candle stream is disconnected

- A stream request without a valid `token` or Bearer authorization returns `401`; the frontend mints a new stream token on every connection attempt, so repeated `401`s usually mean the session cannot refresh or `STREAM_TOKEN_SECRET` differs between gateway replicas.
- Stream tokens expire after `STREAM_TOKEN_TTL_SECONDS` (default 60) and are bound to the requested symbol set (up to 20 symbols) and interval. Fetching a token for one set and connecting with another returns `401`.
- Cross-origin streams rely on `CORS_ALLOWED_ORIGINS`; the stream route no longer sends a wildcard origin.
- Stream tokens travel in the query string. Do not log query parameters at the edge.

## Alert triggers are missing

- Confirm command-service saved the rule with an active status and expected interval/comparator.
- Confirm processor publishes candle events and alert-service consumes the same Kafka topic.
- Percentage-change comparisons read rolling price history that is persisted in PostgreSQL and restored on startup; only a failed restore leaves a warm-up period (the service logs it and keeps running).
- Inspect PostgreSQL connectivity and alert-service logs. Notifications are disabled until a supported channel is configured.
- Alert routes scope records to the gateway-forwarded tenant and ignore a caller-supplied `tenant_id`; a rule or trigger that belongs to another tenant appears as `404`.

## OIDC/JWT failures

- If sign-in immediately returns to `/callback?error=invalid_scope`, Keycloak rejected the requested `openid profile email` scopes. The local realm template lets Keycloak create its built-in scopes and puts tenant/audience mappers directly on `cryptoscope-frontend`. A realm-level `clientScopes` array containing only a custom scope suppresses creation of built-in scopes during import.
- The callback reports a verified provider error separately from a missing or mismatched OAuth `state`. Restart sign-in from `/login` in the same tab after correcting the provider configuration.
- The frontend `/auth/` proxies preserve the browser's host and port, so Keycloak login forms, resources, and issuer URLs remain under `http://localhost:5173/auth/` when signing in through the UI.
- Keycloak skips startup import for a realm that already exists. To reload the template in the stock local demo environment, run `docker compose --profile dev up -d --no-deps --force-recreate keycloak`, then `docker compose --profile dev up -d --no-deps --build frontend`. Keycloak stores its development database inside the container, so recreating it resets local Keycloak users and sessions; application database volumes are unaffected.
- Verify `KEYCLOAK_JWKS_URL`, `KEYCLOAK_ISSUER`, and `KEYCLOAK_AUDIENCE` match the token issuer and client configuration exactly.
- Ensure token has `tenant_id`, is signed with RS256, and has not expired.
- Gateway startup in non-dev mode requires a successful initial JWKS fetch.
- Never enable `DEV_MODE=true` in an externally reachable environment.

## Tests or lint fail to build

- Run a focused target such as `make test-gateway` or `make test-query` to identify the failing module.
- Python test containers may need to build dependencies the first time.
- Run `make help` and inspect `docker-compose.tests.yml` if a documented command is absent.

## Useful commands

```sh
make ps
make logs
make restart svc=api-gateway
make test-gateway
```
