# HTTP API

Client routes are exposed by `api-gateway` at `http://localhost:8080`. In Docker, the frontend nginx proxy exposes gateway paths under `/api/` and rewrites that prefix before forwarding.

## Authentication and tenant identity

When `DEV_MODE=false`, `/v1/*` routes require `Authorization: Bearer <Keycloak access token>`. The gateway validates RS256 signature, issuer, audience, expiration, and required `tenant_id` claim, then forwards tenant headers. When `DEV_MODE=true`, JWT checks are bypassed; local requests can provide `X-Tenant-Id` and otherwise use the gateway's `demo-tenant` fallback. The gateway only accepts `DEV_MODE=true` when the environment is explicitly development (`CRYPTOSCOPE_ENV`, `APP_ENV`, or `ENVIRONMENT` set to `development`, `dev`, `local`, or `test`). The frontend local demo proxy uses the demo tenant UUID.

Do not use development identity behavior in a shared deployment. Alert-service routes require the gateway-forwarded tenant identity; direct calls must provide a UUID `X-Tenant-Id`, and the gateway's non-UUID `demo-tenant` fallback is rejected with `401`.

Create operations on watchlists and alert rules require `Idempotency-Key` at command-service. The frontend generates this header for non-GET requests, and the gateway lists `Idempotency-Key` in `Access-Control-Allow-Headers` so cross-origin browser writes pass preflight when the origin is in `CORS_ALLOWED_ORIGINS`.

Browser `EventSource` connections cannot send an `Authorization` header. The frontend therefore exchanges its bearer token for a short-lived stream token at `POST /v1/candles/stream-token` and passes that token to the SSE route. A stream token is signed by the gateway, expires after 60 seconds by default (`STREAM_TOKEN_TTL_SECONDS`), and is bound to one tenant, one interval, and a set of 1–20 symbols, so a watchlist streams over a single connection. Do not log stream URLs: the token is in the query string.

## Gateway health

| Method and path | Behavior |
| --- | --- |
| `GET /healthz` | Gateway process health response `{"status":"ok"}` |
| `GET /healthz/command-service` | Proxy to command-service `/healthz` |
| `GET /healthz/alert-service` | Proxy to alert-service `/healthz` |

These checks do not all verify datastore health. The gateway's own `/healthz` is not an upstream readiness check.

## Market data

All routes below require gateway authentication outside development mode.

| Method and path | Inputs | Success response |
| --- | --- | --- |
| `GET /v1/candles` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds default to the last 24 hours | `{"candles":[{ "open_time_ms", "open", "high", "low", "close", "volume", "buy_volume" }]}` |
| `GET /v1/indicators` | `symbol`, `type` required; `interval` defaults to `1m`; `period` parsed as integer | `{"points":[{"time_ms","value"}]}` |
| `GET /v1/indicators/batch` | `symbol` and `types` required (`types` is a comma-separated list of at most 20); `interval` defaults to `1m`; `period` defaults to 14 | `{"series":{"sma":[{"time_ms","value"}],"rsi":[...]}}` |
| `GET /v1/screener` | `interval` optional (`1m`, `5m`, `1h`, `1d`; default `1h`); `days` optional (1–30, default 7); `sigma` optional (0.5–5, default 2) | `{"interval","sigma","from_ms","to_ms","rows":[{"symbol","close","return_1h_pct","return_24h_pct","return_7d_pct","rsi","atr_pct","volume_zscore","return_24h_zscore","anomalies","sparkline"}]}` |
| `GET /v1/correlation` | `interval` optional (`1m`, `5m`, `1h`, `1d`; default `1h`); `days` optional (1–30, default 7); `benchmark` optional (default `BTCUSDT`); `min_bars` optional (5–500, default 20) | `{"interval","from_ms","to_ms","benchmark","min_bars","symbols":[...],"pairs":[{"a","b","correlation","overlap"}],"relative_strength":[{"symbol","return_pct","benchmark_return_pct","excess_pct"}]}`; `pairs` is the upper triangle including each diagonal, `correlation` is Pearson over aligned log returns and is `null` below `min_bars` shared returns or when either series is flat, and `excess_pct` is the symbol return minus the benchmark return in percentage points |
| `GET /v1/anchored-vwap` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds; `anchor_ms` optional (must fall inside the window; defaults to the window start); `bands` optional (1–3, default 2) | `{"symbol","interval","from_ms","to_ms","anchor_ms","bands","points":[{"open_time_ms","vwap","upper":[...],"lower":[...],"cumulative_volume"}]}`; `vwap` is the volume-weighted mean of typical price from the anchor, `upper`/`lower` are the ±1σ…±bands σ bands around it, and `anchor_ms` echoes the first bar actually included |
| `GET /v1/risk` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds | `{"symbol","interval","from_ms","to_ms","bars","first_close","last_close","total_return_pct","annualized_volatility_pct","sharpe","sortino","max_drawdown_pct","current_drawdown_pct","var_95_pct","expected_shortfall_95_pct","win_rate_pct","best_bar_pct","worst_bar_pct","drawdowns":[{"peak_ms","trough_ms","drawdown_pct","recovery_ms"}]}`; metrics derive from close-to-close returns and are `null` without two usable closes, volatility and ratios are annualized by the interval's bars per year, and VaR/ES 95 are the negated 5th-percentile return and tail mean (a negative value means that tail still gained) |
| `GET /v1/patterns` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds | `{"symbol","interval","from_ms","to_ms","patterns":[{"open_time_ms","pattern","direction","price"}]}`; detects `doji`, `hammer`, `shooting_star`, `bullish_engulfing`, `bearish_engulfing`, `morning_star`, `evening_star`, `three_white_soldiers`, and `three_black_crows` from OHLC shapes, ordered by bar time then pattern name; `direction` is `bullish`, `bearish`, or `neutral`, and one bar may report several patterns |
| `GET /v1/seasonality` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds | `{"symbol","interval","from_ms","to_ms","bars","returns","hours":[{"key","samples","mean_return_pct","median_return_pct","hit_rate_pct"}],"weekdays":[...],"cells":[{"weekday","hour","samples","mean_return_pct","median_return_pct","hit_rate_pct"}],"best_cell","worst_cell"}`; each close-to-close return is attributed to the bar that closed it and bucketed by UTC weekday (Monday is 0) and hour, `cells` always holds all 168 combinations in weekday-then-hour order, and empty buckets report `null` means instead of zero |
| `GET /v1/levels` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds; `lookback` optional (1–50, default 5); `tolerance_pct` optional (0.05–5, default 0.5); `max_levels` optional (1–50, default 8); `min_touches` optional (1–10, default 2) | `{"symbol","interval","from_ms","to_ms","close","pivot_count","levels":[{"price","kind","touches","last_touch_ms"}]}`; `kind` is `support` at or below the latest close and `resistance` above it, and levels rank by touches then recency |
| `GET /v1/large-prints` | `symbol` required; `from_ms`/`to_ms` Unix milliseconds; `min_notional` optional (default 0); `limit` optional (1–1000, default 500) | `{"prints":[{"ts_ms","price","size","buy","notional"}]}`, oldest first; a reversed window, negative threshold, or oversized limit returns `422` |
| `GET /v1/depth` | `symbol` required; `limit` optional (1–3600, default 60) | `{"symbol","snapshots":[{"ts_ms","source","bids":[{"price","size"}],"asks":[{"price","size"}],"imbalance"}]}`, oldest first; `imbalance` is the resting-size imbalance of the top of the book in `[-1,1]` (positive means bids dominate); a blank symbol or oversized limit returns `422` |
| `GET /v1/depth/stream` | SSE read authorized like the candle stream (short-lived stream token in `token`, or bearer); `symbols` (or `symbol`) optional and must be a subset of the token's set | SSE with `connected` and `depth` events scoped to the authenticated tenant and requested symbols; each `depth` event carries `symbol`, `source`, `ts_ms`, `imbalance`, and the top-N `bids`/`asks` levels; depth has no interval, so the token's interval is not checked |
| `GET /v1/replay` | SSE read authorized like the candle stream (short-lived stream token in `token`, or bearer); `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds; `speed` optional (1–1000, default 60); `triggers` optional (comma-separated Unix millisecond timestamps, at most 500) | SSE with `replay_started` (event count), time-ordered `candle`, `print`, and `trigger` events, and `replay_finished`; each event is sent after its market-time gap divided by `speed`, capped at 5 s. A `trigger` event carries `open_time_ms` and follows the candle at that time. A reversed window, unsupported interval or speed, more than 10,000 events, or malformed/negative triggers returns `422` |
| `GET /v1/footprint` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds; `bins` optional (10–200, default 48); `min_delta_ratio` optional (0–1, default 0.6) | `{"symbol","interval","from_ms","to_ms","bins","bucket_size","price_low","price_high","bars":[{"open_time_ms","close","volume","buy_volume","sell_volume","delta","delta_ratio","absorption","levels":[{"price_low","price_high","buy_volume","sell_volume","delta"}]}],"total_delta","buy_volume","sell_volume","bullish_absorptions","bearish_absorptions"}`; per-bar buckets come from the archived raw ticks scaled onto each candle's own `volume`/`buy_volume` so they reconcile, `absorption` is `bullish`/`bearish`/`null`, and the route returns `503` when the raw-tick archive (MongoDB) is not configured |
| `GET /v1/orderflow` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds; `lookback` optional (1–100, default 5) | `{"symbol","total_delta","buy_volume","sell_volume","bullish_divergences","bearish_divergences","rows":[{"open_time_ms","close","volume","buy_volume","sell_volume","delta","cumulative_delta","buy_ratio","divergence"}]}`; `delta` is taker buy minus sell volume per bar, `cumulative_delta` is window-relative, `buy_ratio` is `null` without volume, and `divergence` is `bullish`/`bearish`/`null` against the bar `lookback` positions earlier (consecutive same-type markers collapse to the newest) |
| `GET /v1/volume-profile` | `symbol` required; `interval` defaults to `1m`; `from_ms`/`to_ms` Unix milliseconds; `bins` optional (10–200, default 48); `value_area` optional (50–95, default 70) | `{"symbol","interval","from_ms","to_ms","bins":[{"price_low","price_high","volume","buy_volume","sell_volume"}],"poc","value_area_low","value_area_high","total_volume","buy_volume","sell_volume"}`; bins are lowest price first, `poc` is the busiest bin's midpoint (`null` when the window traded no volume), and the value area is the contiguous band around it holding `value_area` percent of the volume |
| `GET /v1/symbols` | — | `{"symbols":[...]}` |
| `GET /v1/symbols/search` | `q` optional (max 100 characters); `limit` optional (1–200, default 50) | `{"symbols":[{"symbol","first_open_time_ms","last_open_time_ms","candle_count","intervals"}]}` |
| `GET /v1/assets/search` | `q` required (2–100 characters); searches CoinGecko by asset name or ticker | `{"coins":[{"id","name","symbol","market_cap_rank","pairs":[...]}]}`; pairs are limited to symbols with candle data for the authenticated tenant |
| `GET /v1/admin/market-pairs/search` | Admin role required; `q` required (2–100 characters) | CoinGecko asset matches with active Binance and Coinbase market pairs |
| `GET /v1/admin/market-symbols` | Admin role required | `{"symbols":[...]}`; all symbols registered for ingestion |
| `POST /v1/admin/market-symbols` | Admin role required; body `{"symbol": string}` | Registers a market symbol in Redis and returns `{"symbol": string, "added": boolean}`; ingestion refreshes its subscriptions within about five seconds |
| `GET /v1/candles/export` | `symbol` required; `interval`, `from_ms`, `to_ms` optional; `format` is `csv` (default) or `json` | A download: `text/csv; charset=utf-8` with header `open_time_ms,open_time,open,high,low,close,volume,buy_volume`, or `application/json` with an array of the same fields, plus `Content-Disposition: attachment; filename="<symbol>_<interval>_candles.<format>"`; an unknown format returns `400` |
| `POST /v1/candles/stream-token` | `symbols` required (comma-separated, 1–20 symbols); `symbol` still accepted for a single series; `interval` optional (defaults to `1m`; `1m`, `5m`, `1h`, `1d`) | `{"token": string, "expires_at": unix_ms, "expires_in": seconds}` |
| `GET /v1/candles/stream` | `token` from `/v1/candles/stream-token` (or `Authorization: Bearer` for non-browser clients); `symbols` (or `symbol`) optional and must be a subset of the token's set; `interval` must match the token | SSE with `connected` and `candle` events scoped to the authenticated tenant and the requested series |

The stream token is the preferred SSE authorization path. One connection carries up to 20 series that share a tenant and interval: `POST /v1/candles/stream-token` rejects a malformed, empty, or oversized symbol set with `400`, and `GET /v1/candles/stream` rejects any symbol outside the signed set with `401`, so a client can narrow its subscription but never widen it. When the stream request omits `symbols`, the handler uses the token's own set. The `connected` event names the subscribed `symbols` and `interval`; each `candle` event includes `open_time_ms`, OHLCV, `buy_volume`, `symbol`, and `interval`, and the hub delivers a series only to clients that requested it. Tokens are versioned, so a token minted for the older single-symbol contract is rejected rather than reinterpreted. The hub polls each distinct series once per tick, reads two intervals back so a bar that has just closed is included, and delivers each closed bar exactly once. Candles are written only when their interval closes, so a `candle` event marks a completed bar rather than an in-progress one. The stream route no longer emits a wildcard CORS origin; cross-origin browser connections rely on `CORS_ALLOWED_ORIGINS`.

`GET /v1/depth/stream` uses the same token contract for order-book depth: depth has no interval, so the token is verified against its symbol set only, and the hub polls the depth read once per second, delivering each `depth` snapshot once by `ts_ms`. The depth panel seeds itself from `GET /v1/depth` and then follows the stream. The query service also exposes the depth read over gRPC as `QueryService.GetDepth` (`GetDepthRequest{tenant_id, symbol, limit}` → `GetDepthResponse{symbol, snapshots}` with `DepthSnapshot{ts_ms, source, bids, asks, imbalance}`), sharing the same use case as the REST route.

Indicators accepted by query-service include `sma`, `ema`, `volatility`, `rsi`, `macd`, `macd_signal`, `macd_histogram`, `bb_upper`, `bb_middle`, `bb_lower`, `atr`, `stoch_k`, `stoch_d`, `williams_r`, `cci`, `obv`, `vwap`, `roc`, `cvd`, and `taker_buy_ratio`; behavior and parameters are implemented in `services/query-service/app/domain/indicators.py`. `cvd` is cumulative taker-buy minus taker-sell base volume and is window-relative; `taker_buy_ratio` is the taker-buy share of each candle's volume in percent (0 when a bar has no volume). Candle `volume` is base-asset trade volume for the interval, sourced from exchange trades rather than a rolling 24-hour ticker figure; the taker-buy portion is returned as `buy_volume` on candle reads, exports, and SSE events, and `cvd`/`taker_buy_ratio` compute from it. Candles written before trade-based ingestion report `buy_volume: 0`, which reads as all taker sell. The gateway gRPC client surface passes only the indicator type and period, so do not assume all advanced indicator parameters are configurable through HTTP.

The batched read computes every requested series from a single candle query and returns them keyed by type, so a page that displays many indicators makes one request per refresh instead of one per series. Unknown types, an empty `types` list, and more than 20 types return `422` before any candles are read, and the single-type route keeps its existing response shape. The gateway reaches this route over query-service's HTTP surface with the shared internal token; the tenant still comes from the gateway identity.

The screener returns one row per tracked symbol from a single tenant-scoped candle read, ranked by 24-hour return with ties broken by symbol, so a fixed window always produces the same ranking. Returns are measured over trailing 1h, 24h, and 7d windows rather than a bar count, which is why the read is padded by one bar: a window of exactly `days` would otherwise leave the longest lookback without a base candle. A metric is `null` when the window does not hold enough bars for it (for example a 7d return at `interval=1d` over seven days). `rsi` is the 14-period Wilder value, `atr_pct` is the 14-period ATR as a percentage of the close so it compares across price scales, and the two z-scores compare the newest observation with that symbol's own recent distribution rather than with other symbols. `anomalies` lists the metrics at or beyond `sigma` standard deviations (`return` for the 24-hour return, `volume` for the latest bar), and `sparkline` carries the last 30 closes for the row chart. `interval=1m` over the full 7-day window is rejected with `422` because it needs 10,080 bars per symbol against a cap of 5,000; use a coarser interval or fewer days. The gateway proxies this route to query-service's HTTP surface with the shared internal token, and the tenant comes from the gateway identity.

Correlation reuses that same all-symbols read. Two symbols are aligned on candle open time before returns are differenced, so a missing bar on either side drops that return pair instead of shifting the series; `overlap` reports how many aligned returns were used. The coefficient is Pearson's on log returns, clamped to `[-1, 1]`, and it is `null` when the overlap is below `min_bars` or either series has zero variance (a flat price), because neither case supports a meaningful number. Relative strength uses each symbol's first and last close inside the window; a benchmark with no candles in the window leaves `benchmark_return_pct` and `excess_pct` null rather than zero.

Support and resistance levels come from swing pivots: a bar is a swing high (or low) only when its high (or low) strictly beats every bar in a symmetric `lookback` window, so the first and last `lookback` bars can never be pivots and a flat top produces none. Pivots within `tolerance_pct` of a cluster's running mean join that cluster, which stops a chain of nearby pivots from drifting into one wide level, and a cluster needs `min_touches` pivots to be reported. Each level is classified against the latest close and ranked by touches, then by how recently it was touched. The Market Data candle chart draws each returned level as a dashed line labelled `S` or `R`.

Large prints are individual trades whose notional (`price * size` in the quote currency) reached the ingest threshold (`INGEST_LARGE_PRINT_NOTIONAL`, default 100000; `0` disables collection). Ingest keeps at most the 20 largest per tick, so a second with more qualifying trades is sampled rather than complete. The read is tenant- and symbol-scoped, returns prints oldest first, and accepts `min_notional` as a response filter — it never changes what was stored, so raising it does not require a reprocess. `buy` is true when the taker was the buyer; Coinbase publishes the maker side, so the adapter inverts it (`side == "sell"` is a taker buy). The Market Data page aligns each print to the candle whose window contains it and draws at most the largest buy and largest sell marker per bar. See [trade semantics](trade-semantics.md) for the field-level venue comparison and the limits of cross-venue order-flow comparisons.

The volume profile reconstructs where volume traded from OHLCV bars: each candle's volume is spread uniformly across its high-low range, keeping the candle's `buy_volume` share, so a bar with no range puts all of its volume in one bucket. The point of control is the busiest bin's midpoint (ties go to the lower price), and the value area grows from the POC into the larger neighbouring bin until it holds the requested share, so it is always a contiguous band. This approximates a tick-level profile rather than replacing one; the Market Data panel reads a bounded window per interval instead of the whole stored history.

The Market Data spread chart is computed in the browser from two `GET /v1/candles` reads — the page's symbol and a chosen quote symbol — and pairs only identical `open_time_ms` values, reporting `(symbol - quote) / quote * 10000` in basis points. Its p10–p90 band and percentile rank summarize the candles loaded for that view, not a stored baseline; there is no spread endpoint, and unaligned candles are skipped rather than interpolated.

The Market Data candlestick chart can request an LLM analysis with `POST /v1/chart-analyses`, sending `chart_id`, `symbol`, `interval`, up to 500 recent candles, and the enabled indicator series. The command service supports OpenAI Chat Completions (`openai`), OpenAI Responses (`openai_responses`), Anthropic Messages (`anthropic`), and Gemini `generateContent` (`google`). The API key remains server-side. `GET /v1/chart-analyses?chart_id=candles&symbol=BTCUSDT&interval=1m` returns up to 50 newest responses for that tenant and exact chart series. Provider endpoints, auth options, and environment examples are in the [LLM chart analysis guide](guides/llm-chart-analysis.md).

The gateway export route reads through gRPC and serializes CSV or JSON itself rather than proxying to the query-service HTTP route; both implementations use the same CSV column order and JSON field names. CSV is the default when `format` is omitted, and any value other than `csv` or `json` is rejected with `400`.

## Watchlists and alert rules

Command-service routes are proxied by the gateway. The Admin page searches active Binance and Coinbase pairs, then adds selected symbols to the shared Redis ingestion registry. Ingest-service refreshes its polling or WebSocket subscriptions when the registry changes. Once candle data arrives, the watchlist editor can find those assets through `/v1/assets/search`. Set `COINGECKO_API_KEY` in `.env` to use a CoinGecko Demo API key and its higher request allowance; the key is optional.

| Method and path | Purpose |
| --- | --- |
| `POST /v1/watchlists` | Create; requires `Idempotency-Key`; body `{ "name": string, "symbols": string[] }`; returns `201 {"id": string}` |
| `GET /v1/watchlists` | List tenant watchlists |
| `GET /v1/watchlists/{watchlist_id}` | Fetch a tenant watchlist |
| `PUT /v1/watchlists/{watchlist_id}` | Replace name and symbols |
| `DELETE /v1/watchlists/{watchlist_id}` | Delete a tenant watchlist; `204` on success |
| `POST /v1/chart-workspaces` | Save a Market Data view; requires `Idempotency-Key`; body `{ "name": string, "symbol": string, "interval": string, "indicators": string[] }`; returns `201 {"id": string}` |
| `GET /v1/chart-workspaces` | List the caller's saved views, most recently updated first |
| `GET /v1/chart-workspaces/{workspace_id}` | Fetch one; another tenant's view is `404` |
| `PUT /v1/chart-workspaces/{workspace_id}` | Replace the view's name, symbol, interval, and indicators |
| `DELETE /v1/chart-workspaces/{workspace_id}` | Delete one of the caller's views; `204` on success |
| `POST /v1/chart-notes` | Create a trade-journal note; requires `Idempotency-Key`; body `{ "symbol", "interval", "open_time_ms", "price", "note", "tag"? }`; returns `201 {"id": string}` |
| `GET /v1/chart-notes` | List the caller's notes, oldest anchor first; optional `symbol` and `interval` filters |
| `GET /v1/chart-notes/{note_id}` | Fetch one; another tenant's note is `404` |
| `PUT /v1/chart-notes/{note_id}` | Replace the note text and tag; the candle anchor and price stay fixed |
| `DELETE /v1/chart-notes/{note_id}` | Delete one of the caller's notes; `204` on success |
| `POST /v1/alert-rules` | Create an alert rule; requires `Idempotency-Key`; returns `201 {"id": string}` |
| `DELETE /v1/alert-rules/{rule_id}` | Soft-delete an alert rule |
| `GET /v1/alert-templates` | List built-in rule templates |

Create alert-rule body fields: `symbol`, `comparator`, `threshold`; optional `symbol_b`, `interval` (`1m`, `5m`, `1h`, `1d`), `window_seconds` (60–86400), and `cooldown_seconds` (minimum 1, default 300). Comparators are `above`, `below`, `crosses_above`, `crosses_below`, `pct_change_above`, `pct_change_below`, `rsi_above`, `rsi_below`, `delta_divergence`, and `absorption`.

Spread comparators `spread_above`, `spread_below`, `spread_zscore_above`, `spread_percentile_above`, and `spread_percentile_below` compare two tenant-owned series. They require `symbol_b` (the quote leg), which must differ from `symbol`, and they never take `window_seconds`. The spread is reported in basis points as `(symbol - symbol_b) / symbol_b * 10000`; `spread_above` fires at or above `threshold` bps, `spread_below` at or below `-threshold` bps, and `spread_zscore_above` when the newest spread's z-score against the pair's aligned history reaches `threshold`. The percentile comparators compare the newest spread's percentile rank (0–100, the share of aligned spreads at or below it — the same rank the Market Data spread chart reports) against `threshold`, which must be between 0 and 100; they stay untriggered until at least five aligned pairs exist. Single-series comparators reject `symbol_b`. Order-flow comparators read each bar's volume and taker split (from the `candle_updated` event) in addition to its close: `delta_divergence` compares the newest bar with the bar five positions earlier and fires when price and cumulative taker delta move apart (a higher price high with a lower delta high is bearish and reports a negative value; a lower price low with a higher delta low is bullish and reports a positive value), with `threshold` the minimum absolute delta gap (`0` fires on any divergence); `absorption` fires when the newest bar's volume is at least `threshold` times the mean of the prior five bars while its close-to-close move stays within their mean absolute move, reporting the volume multiple. Both stay untriggered until enough bars exist and never take `window_seconds`; in backtests they replay over the candle's stored volume and taker split, and a deployment replaying old candles whose `buy_volume` is zero reads them as all taker sell. The alert engine evaluates a spread rule only when both legs have a candle with the same open time; a missing or older quote leg suppresses the trigger rather than interpolating, and the pair is always scoped to one tenant. The statistical baseline (z-score and percentile) is the pair's full retained aligned history (`PRICE_HISTORY_RETENTION_MAXLEN`, default 10,080 closes per leg), which is deliberately longer than the 480-close evaluation window the single-series comparators read. Triggers from spread rules include `symbol_b` and the compared value (bps, the z-score, or the percentile rank). Cross-venue rules can be backtested like any other rule (see the backtest section below).

Instead of the flat trio, a create request may carry a composite `expression`; the rule response then includes `expression` and `schema_version` (1). A tree is `{"type":"condition","symbol","symbol_b","comparator","threshold","window_seconds"}`, `{"type":"and"|"or","children":[...]}` with 2–6 children, or `{"type":"not","children":[one node]}`. Condition nodes use the same comparator vocabulary as flat rules, including the spread comparators, which still require `symbol_b`. A request must send either the flat trio or the expression, never both: a composite request that also sends `symbol`, `symbol_b`, `comparator`, `threshold`, or `window_seconds` is rejected with `422`, because those columns are derived from the tree's first condition so listings, cooldowns, and older clients keep working. Cost is bounded at create time — at most 10 nodes, a depth of 3, and 5 distinct symbols — and a tree over those limits returns `422`. Stored expressions are canonicalized, so re-submitting the same tree under a new `Idempotency-Key` is treated as the same rule. A single-condition rule stays flat (`expression` null) with the original schema, and evaluation only fires a composite rule when every referenced series has a current candle. Composite rules can be backtested: the run fetches each referenced series and replays the tree on aligned bar open times.

Watchlist names must contain 1–128 characters. The response includes `id`, `tenant_id`, `name`, `symbols`, and `created_at`. Command-service is the owner of these writes.

A chart workspace is a saved Market Data view rather than market data: `name` is 1–64 characters and unique per tenant, `symbol` is stored uppercase, `interval` is one of `1m`, `5m`, `1h`, `1d`, and `indicators` are the visible series keys, trimmed, de-duplicated in order, and capped at 20. Create is idempotent per `Idempotency-Key`; reads, updates, and deletes are tenant-scoped, so another tenant's workspace is `404`. The Market Data page saves the current symbol, interval, and visible indicators and applies a saved view back to the chart.

A chart note is a trade-journal entry anchored to a candle: `symbol` is stored uppercase, `interval` is one of the supported candle intervals, `open_time_ms` is the candle it belongs to, `price` is the level drawn with it, `note` is trimmed and capped at 1,000 characters, and `tag` is trimmed, lowercased, and capped at 32. Create is idempotent per `Idempotency-Key`; update only changes the text and tag, and every read, update, and delete is tenant-scoped. The Market Data page lists the current series' notes, adds one at the latest candle, and marks them on the chart.

## Strategy lab

A strategy is a tenant-owned entry/exit pair saved through command-service and replayed by alert-service over stored candles. Both expressions use the alert-rule expression contract, and every condition must reference the strategy's `symbol`.

| Method and path | Purpose |
| --- | --- |
| `POST /v1/strategies` | Create; requires `Idempotency-Key`; body `{ "name", "symbol", "interval", "entry_expression", "exit_expression", "position_size" }`; returns `201 {"id": string}` |
| `GET /v1/strategies` | List the caller's strategies |
| `GET /v1/strategies/{strategy_id}` | Fetch one; another tenant's strategy is `404` |
| `DELETE /v1/strategies/{strategy_id}` | Delete one; `204` on success |
| `POST /v1/strategy-backtests` | Replay a strategy synchronously; body `{ "symbol", "interval", "days", "entry_expression", "exit_expression", "position_size", "to_ms"? }` |
| `POST /v1/paper-portfolios` | Start paper trading for a saved strategy; body `{ "strategy_id", "initial_equity"? }` (`initial_equity` default 10,000, >0) | `201 {"id"}`; the portfolio copies the strategy's symbol, interval, and position size; another tenant's strategy is `404` |
| `GET /v1/paper-portfolios` | — | `[{"id","tenant_id","strategy_id","symbol","interval","initial_equity","cash","position_size","status","mark_price","equity","unrealized_pnl","realized_pnl","open_position","fills"}]`; equity marks cash plus the open position at the newest known close |
| `GET /v1/paper-portfolios/{portfolio_id}` | — | One portfolio with its open position and up to 100 recent fills; another tenant's portfolio is `404` |
| `POST /v1/paper-portfolios/{portfolio_id}/stop` | — | Stops applying candles and returns the portfolio with `status: "stopped"`; positions and fills stay for the record |

`interval` is one of `1m`, `5m`, `1h`; `position_size` is the fraction of equity committed per trade in `(0, 1]`. The backtest is long-only and close-based: the entry tree opens a position at the triggering bar's close, the exit tree closes it at its bar's close, an entry while long or an exit while flat is ignored, and a position still open at the end is closed on the last bar (`reason: "end"`). The response carries `final_equity`, `total_return_pct`, `win_rate_pct` (null without trades), `max_drawdown_pct`, `exposure_pct`, every fill and round-trip trade, and the mark-to-market equity curve. The range is capped at the same `MAX_BARS` limit as rule backtests, and the candle read is tenant-scoped through query-service. The same saved strategy can be paper-traded live: see the paper-portfolio routes below.

## Market copilot

The copilot answers market-data questions in tenant-owned conversations. Each turn is a two-step LLM loop over the same provider configuration as chart analysis (`LLM_*`): the model first returns a JSON tool request, command-service runs that read-only tool against query-service (candles, indicators, large prints, depth, order flow, screener, or the symbol list) with the caller's tenant and the shared internal token, and a second call turns the summarized result into the answer. A malformed planning reply falls back to keyword intent, so an obvious question still reads real data. Tool set is read-only: there are no write actions to confirm.

| Method and path | Purpose |
| --- | --- |
| `POST /v1/copilot/conversations` | Create a conversation; body `{ "title"?: string }`; returns `201 {"id": string}` |
| `GET /v1/copilot/conversations` | List the caller's conversations, most recently updated first |
| `GET /v1/copilot/conversations/{conversation_id}/messages` | List the conversation's turns; another tenant's conversation is `404` |
| `POST /v1/copilot/conversations/{conversation_id}/messages` | Send `{ "content": string }`; returns the assistant message plus the `tool` metadata (`tool`, `path`, `params`) it used |

A question is capped at 2,000 characters and a conversation at 200 messages; the tool result is summarized and truncated (6,000 characters) before it reaches the model. The API key stays server-side.

## Alert rules and triggers

These paths are proxied to alert-service:

| Method and path | Purpose |
| --- | --- |
| `GET /v1/alert-rules` | List the caller's rules |
| `GET /v1/alert-rules/{rule_id}` | Fetch one of the caller's rules; another tenant's rule is `404` |
| `GET /v1/alert-rules/{rule_id}/channels` | List the notification channels one of the caller's rules routes to |
| `PUT /v1/alert-rules/{rule_id}/channels` | Replace that rule's routing set; a rule that is not the caller's is `404` |
| `GET /v1/triggers` | List the caller's triggers; accepts `limit` (default 50) |
| `GET /v1/alert-insights` | Roll the caller's triggers up over a window; `days` optional (1–90, default 30) |
| `POST /v1/triggers/{trigger_id}/ack` | Acknowledge one of the caller's triggers; another tenant's trigger is `404` |
| `DELETE /v1/triggers?acknowledged_only=true` | Delete the caller's triggers, or acknowledged ones only |
| `POST /v1/alert-rules/{rule_id}/backtests` | Queue a replay of one of the caller's rules over stored candles; returns `202` with the run |
| `POST /v1/alert-rules/{rule_id}/replay-triggers` | Evaluate one of the caller's rules synchronously for replay markers; body `{ "from_ms", "to_ms" }` | `{ "rule_id", "symbol", "interval", "from_ms", "to_ms", "bars", "trigger_count", "triggers": [{ "open_time_ms", "close", "value", "matched_symbol"? }] }`; another tenant's rule is `404`, and a reversed window, future `to_ms`, or range over the bar limit is `422` |
| `GET /v1/backtests?rule_id={rule_id}&limit=20` | List the caller's backtest runs, optionally for one rule (`limit` 1–100) |
| `GET /v1/backtests/{run_id}` | Fetch one run and its metrics; another tenant's run is `404` |
| `POST /v1/backtests/{run_id}/cancel` | Cancel a queued or running run; a terminal run is `409` |
| `POST /v1/backtests/{run_id}/retry` | Re-queue a failed run (`202`); any other status is `409` |

Scope comes from the identity the gateway forwards, never from a request parameter; a `tenant_id` query parameter is ignored. Alert-service routes return `401` when the forwarded tenant identity is missing or not a UUID. Rules and triggers expose the optional second leg as `symbol_b`.

`GET /v1/alert-insights` reads only the caller's triggers inside the requested window and returns `{"days","from_ms","to_ms","total","busiest_rule_id","rules":[{"rule_id","symbol","triggers","share_pct","last_trigger_ms","median_gap_seconds"}],"symbols":[{"symbol","triggers"}],"hours":[24 counts]}`. Rules rank by trigger count (ties by id) and symbols by count (ties by name); `share_pct` is a rule's percentage of the window total, `median_gap_seconds` is the median gap between fires (`null` with fewer than two), and `hours` is a UTC hour-of-day histogram. The Alert Triggers page shows the summary above the history list.

A backtest request body is optional: `{ "days": 1-90, "to_ms": int }`, defaulting to 7 days ending now. The run snapshots the rule's symbol, comparator, threshold, window, and cooldown at queue time, so editing or deleting the rule later does not change a stored result. Cross-venue spread rules snapshot `symbol_b` too (the run response carries it): the worker fetches both legs over the same range and replays only bars where both legs have a candle with the same open time, with the spread baseline capped at the retained-history bound. The result then includes `symbol_b` and `aligned_bars`, and forward returns are measured on the primary (`symbol`) leg. A range that would cover more than 5,000 candles (for example 90 days of `1m` bars) is rejected with `422`; reduce `days` or use a larger interval. Runs move from `pending` to `running` and then `succeeded`, `failed`, or `cancelled`; a running run whose worker disappears fails after a 15-minute lease.

Cancelling a queued run marks it so the worker never claims it. Cancelling a running run marks it immediately: the worker records its result only while the row is still `running`, so a replay that ends after the cancellation cannot turn it back into a success, and the run keeps no metrics. A `succeeded`, `failed`, or already-`cancelled` run returns `409` and is not rewritten.

Retrying is only valid for `failed` runs. It resets the same row to `pending`, clears the previous error, bars, trigger count, and result, and preserves the run id, the snapshotted rule parameters, the window, and the creation time, so the next worker pass replays exactly the original request. A concurrent second retry sees no failed row and returns `409`, preventing duplicate work.

The `result` object reports `bars`, `trigger_count`, the most recent 200 `triggers` (`open_time_ms`, `close`, `value`), `triggers_truncated`, `warmup_bars`, `window_fits_history`, `forward_returns` keyed by `1h`/`4h`/`1d` (each with `mean_pct`, `win_rate_pct`, and `samples`), `max_adverse_excursion_pct`, `longest_quiet_seconds`, plus `evaluation: "close_based"` and a `note`. Cooldown is applied on candle open times, matching the engine's suppression of a sustained condition.

Backtests are **close-based**. Candles are aggregated from one-second ticks, so intrabar path is unknown and no fill, slippage, or stop-loss simulation is implied. `window_fits_history: false` means the rule needs more closes than the alert engine keeps (`PRICE_HISTORY_MAXLEN`, 480 by default; for spread baselines, the retained bound `PRICE_HISTORY_RETENTION_MAXLEN`), so it cannot fire in production even if the replay triggered.

## Notifications

Channels, routing, quiet hours, digests, and delivery history are tenant-owned alert-service records. The gateway proxies these paths and forwards the verified tenant, so another tenant's channel or rule is `404`.

| Method and path | Purpose |
| --- | --- |
| `GET /v1/notification-channels` | List the tenant's channels |
| `POST /v1/notification-channels` | Create a channel (`201`): `name` 1–64 characters, `kind` (`email`, `slack`, `telegram`, or `webhook`), `config`, optional write-only `secret`, `enabled` default `true` |
| `PATCH /v1/notification-channels/{channel_id}` | Update `name`, `config`, `enabled`, replace `secret`, or clear it with `clear_secret: true` |
| `DELETE /v1/notification-channels/{channel_id}` | Delete a channel; its routing rows cascade |
| `GET /v1/notification-settings` | Read the tenant's quiet-hours and digest settings |
| `PUT /v1/notification-settings` | Replace them; minutes outside 0–1439, an unknown timezone, or `digest_hour` outside 0–23 return `422` |
| `GET /v1/alert-rules/{rule_id}/channels` | List the channels one rule routes to |
| `PUT /v1/alert-rules/{rule_id}/channels` | Replace that routing set with `{"channel_ids": [...]}` (at most 20) |
| `GET /v1/notification-deliveries?limit=50` | Recent deliveries with `status`, `attempts`, `last_error`, and `sent_at` (`limit` 1–200) |
| `GET /v1/notification-attempts?limit=50` | Individual attempts behind those deliveries |
| `GET /v1/notification-digests?limit=30` | Digest runs per tenant, channel, and date |

`email` needs a non-empty `to` list and `telegram` needs a `chat_id`; `slack` and `webhook` take no public configuration. Provider credentials go in the write-only `secret`, which is encrypted with `NOTIFICATION_SECRET_KEY` before storage and never returned — a channel response exposes only `secret_configured`. Creating a `slack`, `telegram`, or `webhook` channel without a secret, or with the key unset, returns `422`.

A trigger and its queued deliveries are written in the same transaction, so a slow or failing provider can never delay or drop a trigger. A background worker dispatches the queue, records every attempt, and retries with backoff; a rule with no explicit routing keeps the previous global fan-out. Quiet hours (`quiet_hours_enabled`, `quiet_start_minute`, `quiet_end_minute`, tenant `timezone`) hold a delivery until the window ends rather than discarding it, and never suppress the trigger row. With `digest_enabled` set, triggers held for a digest are delivered in one message per channel at `digest_hour` local time, recorded in `notification-digests` with their trigger count; the triggers stay visible in `/v1/triggers` either way.

## Admin operations

| Method and path | Purpose |
| --- | --- |
| `POST /v1/admin/price-history/backfill` | Queue an asynchronous job that rebuilds one series' persisted closes; returns `202` with the job |
| `GET /v1/admin/price-history/backfill?limit=20` | List the caller tenant's recent backfill jobs (`limit` 1–100) |
| `GET /v1/admin/price-history/backfill/{job_id}` | Fetch one job; another tenant's job is `404` |
| `POST /v1/admin/price-history/backfill/{job_id}/cancel` | Cancel a queued or running job; a terminal job is `409` |
| `POST /v1/admin/price-history/backfill/{job_id}/retry` | Re-queue a failed job (`202`); any other status is `409` |

Queue body fields: `symbol` (3–24 alphanumeric characters, case-insensitive), `interval` (`1m`, `5m`, `1h`, `1d`), `days`, and optional `to_ms` (defaults to now; a future value is rejected). With the default `PRICE_HISTORY_MAXLEN=480`, the Admin form accepts `days` from 1 through 1 (`1m`), 2 (`5m`), 21 (`1h`), or 481 (`1d`). The worker clamps the request to at most 481 candles: about 8 hours 1 minute, 1 day 16 hours 5 minutes, 20 days 1 hour, and 481 days, respectively. A custom `PRICE_HISTORY_MAXLEN` changes these bounds. The Admin page can queue one registered symbol or all symbols returned by the tenant-scoped `/v1/symbols` endpoint.

A job has `id`, `tenant_id`, `symbol`, `interval`, `from_ms`, `to_ms`, `status`, `imported`, `stored`, optional `error`, and `created_at`/`started_at`/`finished_at`. Status moves from `pending` to `running` and then `succeeded`, `failed`, or `cancelled`. `imported` counts closes written by the job, and `stored` is the series length after pruning. The alert-service worker fetches candles through query-service using the shared internal token, writes `price_history`, and refreshes the in-memory window; a running job whose worker disappears is marked failed after a 15-minute lease.

Cancellation is cooperative. A `pending` job is marked `cancelled` and never claimed. A `running` job is marked immediately, and the worker stops before fetching or before writing if it observes the cancellation; a job that already finished its write keeps its closes but its status stays `cancelled`. Cancelling a `succeeded`, `failed`, or already-`cancelled` job returns `409` and does not rewrite it.

Retrying is only valid for `failed` jobs. It resets the same row to `pending`, clears the previous error and counts, and preserves the job id, request window, and creation time, so the next worker pass re-runs it. A concurrent second retry sees no failed row and returns `409`, preventing duplicate queued work.

These routes require an authenticated Keycloak token carrying the `admin` realm role; other authenticated callers receive `403`. With `DEV_MODE=true` the gateway disables authentication and therefore also skips the role check, which is why development mode is restricted to a development environment. Jobs do not modify candles or alert rules.

## Errors and rate limits

The gateway uses JSON `error` responses for its own validation and backend failures; FastAPI validation errors may use `detail`. Common statuses include `400` for gateway input checks, `401` for missing/invalid JWT, `404` for tenant-owned records not found in command-service or alert-service, `409` for conflicts, `422` for FastAPI validation, `429` for rate limits, and `500` for backend failures. Exact mappings vary by route; consult the route implementation for edge cases.

The gateway applies a Redis-backed token bucket to `/v1/*`. Defaults are 120 requests per minute and burst 40. The limiter currently fails open if Redis errors or no limiter is supplied; production availability depends on Redis configuration.

## Internal APIs

Query-service exposes internal FastAPI routes matching candle, indicator, symbol, and export operations, and a gRPC `QueryService` defined in `proto/cryptoscope/v1/query.proto`. Both surfaces require the gateway's shared `X-Internal-Auth` token (gRPC metadata), so callers that bypass the gateway receive `401`/`UNAUTHENTICATED`; keep the listeners inaccessible to untrusted clients as well. Generated contracts are not edited directly; regenerate with `make proto`.
