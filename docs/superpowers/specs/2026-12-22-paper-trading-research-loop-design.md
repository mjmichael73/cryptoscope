# Paper-trading research loop (P11–P15) — design

Approved 2026-12-22. Recorded as phases P11–P15 in [roadmap.md](../../roadmap.md).

## Intent and why

The platform can already ingest, analyze, alert, and paper-trade, but a paper
result is not yet an honest research result: fills ignore costs, there is no
benchmark to beat, strategies cannot be compared side by side, and manual
portfolios have no risk read. This batch deepens the existing loop instead of
adding new surface area.

## Goals

- P11: a paper fill pays a fee and slippage, configured per portfolio, and the
  analytics report what was paid.
- P12: a paper portfolio's equity curve is shown against buy-and-hold of the
  same symbol, with alpha and excess return.
- P13: several saved strategies can be backtested over one window and ranked.
- P14: a manual portfolio has concentration, VaR, and benchmark beta reads.
- P15: Discord is a notification channel kind like the existing ones.

## Non-goals

- No real order execution; every fill stays paper.
- No intrabar path simulation, order-book deltas, WebSocket transport, or FX
  conversion (all remain documented gaps).
- No new market data sources; everything reads what is already stored.

## Constraints

- Tenant identity comes from the verified gateway JWT; every new read and
  write is tenant-scoped and gets a cross-tenant test where it touches a store.
- Contracts stay in `proto/cryptoscope/v1/`; REST routes are added to
  `docs/api.md` and the gateway routing table.
- Migrations go through command-service Alembic (`make migrate-new`).
- Existing paper fills keep working: new columns are nullable and their
  defaults mean zero cost.

## Approaches

- **Costs as fields on the portfolio plus net fill prices (chosen).** The raw
  price is stored beside the net one, so analytics can separate market result
  from costs and old fills stay explainable. Alternative: apply costs only in
  analytics (rejected, because the stored cash and position would then be
  wrong); apply costs globally via config (rejected, because cost preferences
  are per research run, not per deployment).
- **Benchmark computed on read from stored candles (chosen).** Alternative:
  persist a benchmark series per portfolio (rejected: duplicate state that
  drifts when candles are backfilled).
- **Strategy comparison as one read (chosen)** that runs each strategy's
  existing backtest path over a shared window. Alternative: frontend loops N
  backtests (rejected: N round trips and ranking logic in the UI).
- **Risk analytics in command-service beside the portfolio read (chosen).**
  Alternative: a new service (rejected: it reads the same stores as the
  portfolio page).
- **Discord as one more notifier kind (chosen)**, reusing the encrypted
  channel-secret storage.

## What's left to the builder

Exact metric definitions (VaR confidence and horizon, HHI scaling, Sharpe
convention), column names, and route shapes are settled during each phase
against the existing code conventions.
