# Trading workspace polish (P16–P20) — design

Approved 2026-12-22. Recorded as phases P16–P20 in [roadmap.md](../../roadmap.md).

## Intent and why

The platform already ingests, analyzes, alerts, and paper-trades, but several
surfaces stop one step short of each other: large prints are drawn on the chart
but cannot drive an alert, funding and open-interest samples are stored but
never ranked, paper portfolios have analytics but cannot be compared, an alert
rule can only be tried after saving it, and paper fills live away from the
chart that motivated them. This batch connects existing data to existing
surfaces instead of adding new market data or new services.

## Goals

- P16: large prints become an alert source: `large_print_above` /
  `large_print_below` comparators over a rolling window of net print notional
  (taker buys positive, sells negative), with cooldown semantics and backtest
  support like the liquidation comparators.
- P17: a ranked funding read over the stored derivatives samples (annualized
  funding, open interest, long/short ratio, mark price), shown as a Screener
  panel so crowded positioning is visible at a glance.
- P18: several paper portfolios can be compared in one read: each one's
  analytics summary and equity curve, ranked by return, rendered in Strategy
  Lab.
- P19: an unsaved alert rule can be previewed against recent stored candles
  from the rule builder, listing the triggers it would have produced before
  the rule is saved.
- P20: recent paper fills for the selected symbol are drawn as buy/sell
  markers on the Market Data chart behind a toggle, so paper decisions are
  visible where they were made.

## Non-goals

- No real order execution; every fill stays paper.
- No new market data sources, WebSocket transport, FX conversion, depth
  deltas, or intrabar path simulation (all remain documented gaps).
- No new service; each phase extends the service that already owns the data.
- No ML or model training on the new reads; they are deterministic rankings
  and aggregates.

## Constraints

- Tenant identity comes from the verified gateway JWT; every new read and
  write is tenant-scoped and gets a cross-tenant test where it touches a
  tenant-owned store.
- REST routes are added to `docs/api.md`, the gateway routing table, and the
  capability inventory when the phase ships.
- Migrations go through command-service Alembic (`make migrate-new`).
- Existing behavior keeps working: new comparators are additive, new routes
  are new paths, and the chart overlay defaults to off.
- Each phase ships independently, in order, with its own tests, docs, and
  commit; roadmap status moves Planned → In progress → Delivered.

## Approaches

- **P16: publish large prints as a domain event (chosen).** The stream
  processor already sees each print as it stores it, so it publishes
  `large_print_updated` on `domain.events`; the alert service keeps a bounded
  per-tenant window and mirrors it into a history table, exactly like
  liquidations. Alternative: have the alert service query ClickHouse directly
  (rejected: it owns no ClickHouse access and would couple two stores);
  piggyback on candle events (rejected: prints are not candle aggregates).
- **P17: rank in alert-service, where the samples already live (chosen).**
  Alternative: move the read to query-service (rejected: it would duplicate
  the derivatives table access alert-service already has); compute the ranking
  in the frontend (rejected: it would re-derive what every client needs).
- **P18: one comparison read in alert-service (chosen)** that reuses the
  existing per-portfolio analytics function. Alternative: frontend loops the
  analytics route (rejected: N round trips and ranking in the UI).
- **P19: a synchronous preview route reusing the backtest evaluator
  (chosen).** Alternative: save the rule as paused and run the existing
  backtest (rejected: it round-trips through persistence and the user wanted a
  look before saving); evaluate in the frontend (rejected: the expression
  engine lives in the alert service).
- **P20: one tenant-scoped fills-by-symbol read plus a chart overlay
  (chosen).** Alternative: frontend joins every portfolio's detail (rejected:
  it fetches unrelated portfolios and their whole fill history).

## What's left to the builder

Exact route shapes and query parameters, the window defaults, the ranking
tie-breakers, marker styling, and column names are settled during each phase
against the existing code conventions.
