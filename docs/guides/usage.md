# API usage guide

Examples target the local gateway at `http://localhost:8080`. With local `DEV_MODE=true`, supply the seeded tenant UUID for command-service operations:

```sh
export API=http://localhost:8080
export TENANT=11111111-2222-3333-4444-555555555555
```

In a non-development environment, obtain a valid Keycloak access token and use `Authorization: Bearer ...`; the gateway derives tenant identity from its verified `tenant_id` claim. Do not trust a client-supplied tenant query parameter for authorization.

## Health

```sh
curl "$API/healthz"
curl "$API/healthz/command-service"
curl "$API/healthz/alert-service"
```

The gateway `/healthz` reports gateway process health. Proxied health endpoints are simple service checks and may not verify every database dependency.

## Query market data

Open **Market Data** in the frontend to explore live candles, technical indicators,
and the spread between two symbols. Choose a symbol and interval at the top of
the page. Use the **Indicators** checkboxes to show or hide series; hover over an
indicator name, or focus it with the keyboard, to see a plain-language hint.
Each chart has a **Description** button that explains what it shows in a popup.
The candlestick chart also has **Ask AI** and **History** controls. Ask AI sends
the latest loaded candles and enabled indicators for the selected symbol and
interval to the configured LLM. Answers are saved per tenant, chart, symbol,
and interval; History shows the saved answers for the current selection.
Configure supported providers as described in the
[LLM chart analysis guide](llm-chart-analysis.md).
The spread chart appears after choosing a second symbol.

```sh
curl "$API/v1/symbols"
curl "$API/v1/symbols/search?q=BTC&limit=20"
curl "$API/v1/candles?symbol=BTCUSDT&interval=1m"
curl "$API/v1/indicators?symbol=BTCUSDT&type=sma&interval=1m&period=14"
```

`from_ms` and `to_ms` use Unix milliseconds. The candle gateway defaults to the last 24 hours. Available indicator calculations are implemented by query-service; see [API reference](../API.md).

## Create and manage a watchlist

```sh
curl -X POST "$API/v1/watchlists" \
  -H 'Content-Type: application/json' \
  -H "X-Tenant-Id: $TENANT" \
  -H 'Idempotency-Key: example-watchlist-001' \
  -d '{"name":"Core markets","symbols":["BTCUSDT","ETHUSDT"]}'

curl -H "X-Tenant-Id: $TENANT" "$API/v1/watchlists"
```

The frontend generates a fresh idempotency key for each non-GET request. Reuse a key only when retrying the same logical create operation.

## Create an alert rule

```sh
curl -X POST "$API/v1/alert-rules" \
  -H 'Content-Type: application/json' \
  -H "X-Tenant-Id: $TENANT" \
  -H 'Idempotency-Key: example-alert-001' \
  -d '{"symbol":"BTCUSDT","comparator":"above","threshold":100000,"interval":"1m","cooldown_seconds":300}'
```

Supported comparators are `above`, `below`, `crosses_above`, `crosses_below`, `pct_change_above`, `pct_change_below`, `rsi_above`, and `rsi_below`. Trigger evaluation depends on candle events and configured interval/window values.

## Alert history

The UI uses alert-service routes for rule and trigger history, acknowledgment, and clearing. Those routes derive their scope from the tenant identity the gateway forwards: a caller-supplied `tenant_id` is ignored, and another tenant's record is `404`. Only the gateway can reach them, because they require the shared internal token; keep the internal ports off untrusted networks. See [security](../SECURITY.md).

## Export and live updates

`GET /v1/candles/export?symbol=BTCUSDT&format=csv` returns a CSV attachment (`open_time_ms,open_time,open,high,low,close,volume`); `format=json` returns the same candles as a JSON array. The SSE endpoint uses a short-lived stream token from `POST /v1/candles/stream-token` and is scoped to the authenticated tenant, one interval, and up to 20 symbols, so a watchlist can stream over one connection. See the [API reference](../API.md) for the full contract.
