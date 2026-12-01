# Trade semantics by venue

Cryptoscope builds volume, order flow, and large-print markers from exchange
trades. The two sources do not describe a trade the same way, and one of them
reports the **maker** side rather than the taker side. This page records the
conventions the implementation relies on so a future change does not silently
invert order flow again.

Implementation: `services/ingest-service/internal/source/` (REST and WebSocket
adapters, `trade_batch.go`, `large_prints.go`) and
`services/stream-processor/internal/aggregate/candle.go`.

## What a tick carries

Each provider poll or one-second WebSocket bucket is folded into one tick:

| Field | Meaning |
| --- | --- |
| `price` | Price of the newest trade in the observation |
| `volume` | Base-asset quantity traded in the observation |
| `buy_volume` | Part of `volume` where the **taker** was the buyer |
| `trade_count` | Number of trades folded into the tick |
| `large_prints` | Individual trades at or above the configured notional threshold |

`volume - buy_volume` is taker-sell volume, which is what `cvd` accumulates.
Both venues price in a quote currency and both sizes are base-asset quantity
(BTC, ETH, …), so volume is comparable across venues, but notional is not:
Binance's `BTCUSDT` tickers are USDT and Coinbase's `BTC-USD` ticks are USD.

## Venue mapping

| | Binance REST `/api/v3/aggTrades` | Binance WS `<symbol>@aggTrade` | Coinbase REST `/products/{id}/trades` | Coinbase WS `matches` |
| --- | --- | --- | --- | --- |
| Identity | aggregate-trade id (`a`) | aggregate-trade id (`a`) | `trade_id` | `trade_id` |
| Price / size | `p` / `q` | `p` / `q` | `price` / `size` | `price` / `size` |
| Time | `T` (ms) | `T` (ms) | `time` (RFC 3339) | `time` (RFC 3339) |
| Side field | `m` = buyer is maker | `m` = buyer is maker | `side` = **maker** side | `side` = **maker** side |
| Taker buy | `!m` | `!m` | `side == "sell"` | `side == "sell"` |
| Unit of aggregation | one taker order split into fills | one taker order split into fills | one match | one match |
| Cursor | aggregate-trade id, per symbol | aggregate-trade id, per symbol | trade id, per product | trade id, per product |

Coinbase's documentation states that for both the matches channel and the
product-trades endpoint, "the side field indicates the maker order side". A
maker sell therefore means the taker bought. Treating `side == "buy"` as a taker
buy inverts the split, which inverts `cvd` and `taker_buy_ratio` for every
`*-USD` series while leaving prices and totals unchanged. The adapters derive
taker buy as `side == "sell"`; the tests in `coinbase_test.go` and
`coinbase_ws_test.go` assert both directions.

Binance reports the buyer-is-maker flag per aggregate trade, so taker buy is the
complement of `m`. This is the same convention the REST adapter has always used.

One trap: both Binance payloads also carry an **`M`** (ignore) flag immediately
after `m`. Go's JSON decoder matches field names case-insensitively, so decoding
`m` into a struct without an explicit `M` field lets the later `M` key overwrite
the taker side. Before that was fixed, every Binance trade decoded as
`m: false` (taker sell), `buy_volume` stayed zero on all `BTCUSDT` series, and
`cvd` and `taker_buy_ratio` read one-sided. Both adapters now model `M`
explicitly and ignore it; `binance_taker_side_test.go` pins the decoding for both
paths.

## Known differences that matter for analysis

- **Aggregation granularity.** Binance `aggTrade` groups the fills of one taker
  order, so one record can represent several matches at the same price. Coinbase
  `matches` is one match per message. A "large print" is therefore a large
  aggregate trade on Binance and a large single match on Coinbase; the two are
  close but not identical definitions.
- **Dropped messages.** Coinbase documents that messages can be dropped from the
  matches channel and recommends reconciling through the REST trades endpoint by
  trade id. The cursor makes that reconciliation possible: REST polling resumes
  after the last counted trade id. Binance streams do not publish a comparable
  drop warning, but the aggregate-trade id cursor behaves the same way.
- **Page limits.** Binance REST reads at most five pages of 1,000 aggregate
  trades per poll and continues from the last id on the next poll. Coinbase REST
  reads one newest-first page of 1,000 trades, so a larger burst is
  under-counted for that poll and reported as a trade gap. WebSocket mode has
  neither limit because it folds every delivered trade.
- **Timestamps.** Exchange trade time is used; a missing exchange timestamp
  falls back to the local clock. The aggregator buckets by trade time, so a
  provider clock skew moves a trade to another candle rather than losing it.
- **Taker split clamping.** The processor clamps `buy_volume` to `volume` so a
  bad producer cannot make taker-sell volume negative. Candles written before
  trade-based ingestion carry `buy_volume: 0`, which reads as all taker sell;
  they cannot be retroactively split.
- **Quote currency.** `BTCUSDT` (Binance) and `BTCUSD` (Coinbase) are separate
  series. Volume and order flow are never blended between them, and no FX
  conversion is applied.

## Large prints

A large print is one trade whose notional (`price * size`, in the quote
currency) reaches `INGEST_LARGE_PRINT_NOTIONAL` (default `100000`; `0` disables
collection). Collection happens where trades are still individual:

- REST: while folding a poll's trades into one tick.
- WebSocket: while folding a second's trades into one bucket.

At most 20 prints are attached to a tick, keeping the largest by notional, so a
busy second cannot grow the Kafka record without bound. This means a second with
more than 20 qualifying prints is **not** fully represented; the markers are a
sample of the largest prints, not a complete print log. The raw-tick archive in
MongoDB stores whatever the tick carried.

Prints are persisted to ClickHouse `large_prints` keyed by
`(tenant_id, symbol, ts_millis, price, size, buy)`, so a redelivered tick
converges on merge instead of duplicating a marker. `GET /v1/large-prints`
returns them oldest first for one tenant and one symbol, with an optional
`min_notional` filter that narrows the response without changing what was
stored.

On the chart, each marker is aligned to the candle whose window contains it. The
chart draws at most one buy and one sell marker per bar — the largest by
notional — because a scatter series has one point per category. A bar with
several prints therefore shows its biggest print per side; the underlying API
response still holds all of them.

## Guiding rule for new comparators

Evaluate only on aligned candle open times, never interpolate a missing leg, and
state explicitly which venue's series is the base and which is the quote. An
order-flow comparison between venues should compare **taker-buy share** (a
ratio) rather than raw volume, because venue size, aggregation, and quote
currency differ.
