# Roadmap

This page lists only what is open. What is already delivered is inventoried in the [capability inventory](capabilities.md), and a condensed record of delivered milestones follows the open work. Detailed dated plans and reports from earlier documentation revisions are preserved in git history.

## Open work

### Production verification

- **Deploy either supported path to a real cluster.** Neither the Swarm stack nor the Kubernetes overlays have run against a live cluster. Replace the operator placeholders first: Kafka broker endpoints, datastore `ipBlock` CIDRs, the CORS origin, TLS certificates, the `cryptoscope-secrets` Secret and registry pull secret, and a default StorageClass. See [deployment](deployment.md#gaps-to-close-before-exposure).
- **Run the outage-recovery drill.** Procedures exist in [operations](operations.md#outage-and-replay-drills) for broker, database, and downstream outages plus consumer replay; none has been executed end to end (the 2026-12-06 attempt only verified datastore/broker restart recovery).
- **Back up observability state.** Prometheus, Grafana, Loki, and Jaeger state are excluded from the backup scripts ([operations](operations.md#backup-and-restore)). Kafka topics and Redis are documented as manual/rebuildable.
- **Re-confirm the SLOs in the target environment.** The latency targets in [operations](operations.md) come from a single-host Compose baseline with about 3× headroom; no error budget is in force yet.

### Security hardening

- **Stream tokens travel in query strings.** They are short-lived and series-scoped, but edge and access logs must strip query parameters; keep `STREAM_TOKEN_TTL_SECONDS` short. See [security](security.md).

### Test depth

- The largest remaining frontend gaps are the `Admin`, `AlertRules`, and `MarketData` page branches. Deferred review minors from earlier refactor batches were recorded in the planning documents preserved in git history.

### Planned phases

Open phases are tracked in the tables below; each is independently shippable and ships with its own tests, docs, and commit.

#### Market intelligence, planning & navigation (P96–P100, approved 2027-01-01)

Five features that add a composite sentiment read, a DCA simulator, a visual market map, copilot usage analytics, and a global command palette. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below. The batch design is in `docs/superpowers/specs/2027-01-01-cool-features-p96-p100-design.md`.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P96 Market sentiment & Fear/Greed index | Delivered | Composite 0–100 sentiment score from stored candles: momentum, trend, breadth, volatility, and taker-buy pressure, with component scores, a short history, and per-symbol rows. | `GET /v1/sentiment?interval=&lookback_days=&history_bars=&symbols=` returns a tenant-scoped bounded report (score/label/components/history/rows), the gateway proxies it, the Dashboard shows a Sentiment card, and pure/route/component tests pass. |
| P97 DCA & lump-sum simulator | Delivered | Stateless periodic-investing calculator comparing dollar-cost averaging with an equal lump sum, including fees, contribution ledger, and equity curve. | `POST /v1/dca-simulator` validates bounded inputs and returns contributions, fees, units, average cost, final value/return, a lump-sum benchmark, buys, and curve; the gateway proxies it; the Portfolio page offers a DCA panel; pure/route/component tests pass. |
| P98 Market map treemap | Delivered | Squarified treemap of tracked symbols sized by volume and colored by change, reusing the volume-leaders read. | A tested `lib/treemap.ts` layout and `MarketTreemap` component render on the Dashboard from `GET /v1/volume-leaders` (no new endpoint), with labels/tooltips and a selection detail strip; layout/component tests pass. |
| P99 Copilot usage & cost analytics | Delivered | Tenant-scoped read over the existing `llm_usage` daily ledger: totals, daily series, and budget usage. | `GET /v1/copilot/usage?days=` returns tenant-scoped daily rows and totals (bounded, cross-tenant safe), the gateway proxies it, the Copilot page shows a usage panel, and service/route/component tests pass. |
| P100 Global command palette | Delivered | Cmd/Ctrl+K palette with fuzzy search over pages, symbols, and the tenant's watchlists/rules/portfolios/strategies, with keyboard navigation. | A tested fuzzy matcher and `CommandPalette` mounted in the global layout open on Cmd/Ctrl+K and a button, support arrow/Enter/Esc, navigate correctly, and degrade when optional list calls fail; matcher/component tests pass. |

#### Market snapshot & workspace cleanup (P91–P95, approved 2026-12-27)

Five features that add quick market-glance endpoints and workspace cleanup controls. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P91 Symbol ticker snapshot | Delivered | Compact per-symbol market snapshot over a bounded window. | `GET /v1/ticker?symbols=&interval=&window_hours=` returns tenant-scoped per-symbol last price, change %, high, low, volume, and buy volume (bounded symbols/window), the gateway proxies it, and the Dashboard shows a Ticker card, with tests. |
| P92 Volume leaders | Delivered | Rank symbols by traded volume over a bounded window. | `GET /v1/volume-leaders?interval=&lookback_days=&limit=` returns tenant-scoped symbols ranked by volume with volume/change context (bounded), the gateway proxies it, and the Dashboard shows a Volume leaders card, with tests. |
| P93 Backtest run delete | Delivered | Delete a tenant-owned backtest run. | `DELETE /v1/backtests/{run_id}` removes a tenant-owned backtest run (404 on foreign/missing), the gateway proxies it, and the Alert Rules/Backtests UI offers a Delete action with confirmation, with tests. |
| P94 Replay session delete | Delivered | Delete a tenant-owned replay session and its orders. | `DELETE /v1/replay-sessions/{id}` removes a tenant-owned replay session and its orders (404 on foreign/missing), the gateway proxies it, and the Replay page offers a Delete action with confirmation, with tests. |
| P95 Optimization run delete | Delivered | Delete tenant-owned optimization runs (alert-rule and strategy). | `DELETE /v1/optimizations/{run_id}` and `DELETE /v1/strategy-optimizations/{run_id}` remove tenant-owned runs (404 on foreign/missing), the gateway proxies them, and the Strategy Lab / Alert Rules UI offer Delete actions with confirmation, with tests. |

#### Workspace lifecycle & export parity (P86–P90, approved 2026-12-27)

Five features that close remaining chart-workspace lifecycle gaps and add portable exports for backtests, portfolios, and market breadth. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P86 Chart workspace rename | Delivered | Rename a tenant-owned chart workspace without replacing its configuration. | `PATCH /v1/chart-workspaces/{id}` updates only the workspace name (tenant-owned, 404 on foreign/missing), the gateway proxies it, and the Market Data workspace picker offers a Rename control, with tests. |
| P87 Chart workspace duplicate | Delivered | Clone a saved chart workspace into a new workspace. | `POST /v1/chart-workspaces/{id}/duplicate` copies a tenant-owned chart workspace (name/symbol/interval/indicators/drawings) into a new workspace (idempotent), the gateway proxies it, and the Market Data page offers a Duplicate action, with tests. |
| P88 Manual portfolio duplicate | Delivered | Clone a manual portfolio including its positions. | `POST /v1/portfolios/{id}/duplicate` copies a tenant-owned portfolio (name + positions) into a new portfolio (idempotent), the gateway proxies it, and the Portfolio page offers a Duplicate action, with tests. |
| P89 Backtest run export | Delivered | Download a backtest run's summary and recorded timeline as CSV or JSON. | `GET /v1/backtests/{run_id}/export?format=` returns a tenant-owned backtest run's summary and recorded trigger/trade timeline as CSV/JSON (bounded), the gateway proxies it, and the backtest result view offers export controls, with tests. |
| P90 Market breadth export | Delivered | Download the market breadth snapshot as CSV or JSON. | `GET /v1/market-breadth/export?symbols=&interval=&lookback_days=&format=` returns the same tenant-scoped market breadth snapshot as CSV/JSON (bounded), the gateway proxies it, and the Dashboard Market Pulse card offers export controls, with tests. |

#### Workspace lifecycle parity & market movers (P81–P85, approved 2026-12-27)

Five features that close remaining rename/prune lifecycle gaps and add a compact market-movers surface. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P81 Manual portfolio rename | Delivered | Rename a tenant-owned manual portfolio without changing its positions. | `PATCH /v1/portfolios/{id}` updates only the portfolio name (tenant-owned, 404 on foreign/missing), the gateway proxies it, and the Portfolio page offers a Rename control, with tests. |
| P82 Screener screen rename | Delivered | Rename a tenant-owned saved screener screen. | `PATCH /v1/screener-screens/{id}` updates only the screen name (tenant-owned, 404 on foreign/missing), the gateway proxies it, and the Screener page offers a Rename control, with tests. |
| P83 Dashboard layout rename | Delivered | Rename a tenant-owned dashboard layout without replacing its widgets. | `PATCH /v1/dashboards/{id}` updates only the layout name (tenant-owned, 404 on foreign/missing), the gateway proxies it, and the Dashboard page offers a Rename control, with tests. |
| P84 Alert trigger prune | Delivered | Delete old tenant-owned alert triggers by age. | `POST /v1/triggers/prune` deletes tenant-owned triggers older than a bounded `older_than_days` value and returns the deleted count, the gateway proxies it, and the Alert Triggers page offers a Prune control with confirmation, with tests. |
| P85 Market movers leaderboard | Delivered | Rank top gainers and losers over a bounded window. | `GET /v1/leaderboard?interval=&lookback_days=&limit=&direction=` returns tenant-scoped ranked symbols with close, return %, and volume (bounded), the gateway proxies it, and the Dashboard shows a Market movers card, with tests. |

#### Workspace lifecycle & exports (P76–P80, approved 2026-12-26)

Five features that round out workspace lifecycle controls and portable paper-trading data: deleting paper portfolios, duplicating saved dashboard/screener layouts, exporting paper fills, and clearing manual portfolio positions. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P76 Paper portfolio delete | Delivered | Delete a tenant-owned paper portfolio and its fills/positions. | `DELETE /v1/paper-portfolios/{id}` removes a tenant-owned paper portfolio (and its fills/positions, 404 on foreign/missing), the gateway proxies it, and Strategy Lab offers a Delete action with confirmation, with tests. |
| P77 Dashboard layout duplicate | Delivered | Clone a saved dashboard layout into a new layout. | `POST /v1/dashboards/{id}/duplicate` copies a tenant-owned dashboard layout (name/symbol/interval/widgets) into a new layout (idempotent), the gateway proxies it, and the Dashboard offers a Duplicate action, with tests. |
| P78 Screener screen duplicate | Delivered | Clone a saved screener screen into a new screen. | `POST /v1/screener-screens/{id}/duplicate` copies a tenant-owned screener screen (name/filters) into a new screen (idempotent), the gateway proxies it, and the Screener offers a Duplicate action, with tests. |
| P79 Paper fills export | Delivered | Download a paper portfolio's fills as CSV or JSON. | `GET /v1/paper-portfolios/{id}/fills/export?format=` returns tenant-owned paper fills as CSV/JSON (bounded), the gateway proxies it, and Strategy Lab offers fills export controls, with tests. |
| P80 Portfolio positions clear | Delivered | Clear all positions from a manual portfolio. | `DELETE /v1/portfolios/{id}/positions` removes all tenant-owned positions for the portfolio (204, idempotent, keeps the portfolio), the gateway proxies it, and the Portfolio page offers a Clear positions action, with tests. |

#### Workspace housekeeping & portfolio import (P71–P75, approved 2026-12-26)

Five features that round out day-to-day workspace maintenance: watchlist renaming, paper-portfolio lifecycle controls, bulk alert snoozing, and portable manual-portfolio positions. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P71 Watchlist rename | Delivered | Rename a tenant-owned watchlist without replacing its symbols. | `PATCH /v1/watchlists/{id}` updates only the watchlist name (tenant-owned, 404 on foreign/missing), the gateway proxies it, and the Watchlists page offers a Rename control, with tests. |
| P72 Paper portfolio reset | Delivered | Clear a paper portfolio's fills and open position while keeping its configuration. | `POST /v1/paper-portfolios/{id}/reset` deletes the tenant-owned portfolio's fills and position but keeps name/symbol/interval/strategy/costs/brackets, the gateway proxies it, and Strategy Lab offers a Reset action with confirmation, with tests. |
| P73 Alert rule bulk snooze | Delivered | Snooze multiple tenant-owned alert rules for a duration in one request. | `POST /v1/alert-rules/bulk-snooze` snoozes bounded tenant-owned rule IDs for a bounded duration (skipping deleted/missing as reported), the gateway proxies it, and the Alert Rules page offers a Bulk snooze control, with tests. |
| P74 Portfolio positions import | Delivered | Import positions into a manual portfolio from JSON. | `POST /v1/portfolios/{id}/positions/import` validates and upserts bounded positions (merge by symbol/side) into a tenant-owned portfolio, the gateway proxies it, and the Portfolio page offers an Import positions control, with tests. |
| P75 Paper portfolio duplicate | Delivered | Clone a paper portfolio's configuration without fills or position. | `POST /v1/paper-portfolios/{id}/duplicate` copies a tenant-owned portfolio's config into a new portfolio (idempotent), the gateway proxies it, and Strategy Lab offers a Duplicate action, with tests. |

#### Workspace hygiene & trigger reporting exports (P66–P70, approved 2026-12-26)

Five features that add bulk cleanup actions and portable trigger reporting. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P66 Alert rule bulk delete | Delivered | Soft-delete multiple tenant-owned alert rules in one request. | `POST /v1/alert-rules/bulk-delete` soft-deletes bounded tenant-owned rule IDs (skipping deleted/missing as reported), the gateway proxies it, and the Alert Rules page offers bulk delete with confirmation, with tests. |
| P67 Watchlist bulk delete | Delivered | Delete multiple tenant-owned watchlists in one request. | `POST /v1/watchlists/bulk-delete` deletes bounded tenant-owned watchlist IDs (skipping missing as reported), the gateway proxies it, and the Watchlists page offers bulk delete with confirmation, with tests. |
| P68 Portfolio snapshots clear | Delivered | Clear all saved valuation snapshots for a portfolio. | `DELETE /v1/portfolios/{id}/snapshots` removes all tenant-owned snapshots for the portfolio (204, idempotent), the gateway proxies it, and the Portfolio page offers a Clear history action, with tests. |
| P69 Trigger summary export | Delivered | Download the trigger summary as CSV or JSON. | `GET /v1/triggers/summary/export?days=&symbol=&format=` returns the same tenant-scoped daily trigger summary as CSV/JSON (bounded), the gateway proxies it, and the Alert Triggers page offers summary export controls, with tests. |
| P70 Trigger stats export | Delivered | Download per-rule trigger stats as CSV or JSON. | `GET /v1/triggers/stats/export?days=&symbol=&format=` returns the same tenant-scoped per-rule trigger stats as CSV/JSON (bounded), the gateway proxies it, and the Alert Triggers page offers stats export controls, with tests. |

### Stress, markers, layouts, import & execution quality (P51–P55, approved 2026-12-25)

Five new features that add forward-looking portfolio stress testing, alert context on the chart, reusable dashboard layouts, portable alert-rule configs, and paper execution quality. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below. The design is in `docs/superpowers/specs/2026-12-25-cool-features-p51-p55-design.md`.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P51 Portfolio stress-test simulator | Delivered | Apply a benchmark shock or per-symbol shocks to a manual portfolio's holdings and rank the PnL impact. | `POST /v1/portfolio-stress` returns stressed values, PnL, before/after weights, and top contributors (tenant-scoped, stateless, bounded), and the Portfolio page offers a stress panel, with tests. |
| P52 Alert trigger markers on the chart | Delivered | Draw recent tenant alert triggers on the Market Data candle chart. | `GET /v1/trigger-markers?symbol=` returns bounded tenant-scoped trigger time/price/rule markers, the gateway proxies it, and the chart draws them behind an off-by-default toggle, with tests. |
| P53 Saved dashboard layouts | Delivered | Save, load, and delete named tenant-owned dashboard widget layouts. | `GET/POST /v1/dashboards` and `GET/PUT/DELETE /v1/dashboards/{id}` persist tenant-owned layouts in PostgreSQL (new migration), the gateway proxies them, and the Dashboard page offers save/load/delete controls, with tests. |
| P54 Alert rule import | Delivered | Create tenant-owned alert rules from pasted JSON matching the export shape. | `POST /v1/alert-rules/import` validates, dedupes duplicate payloads, and creates up to 25 rules idempotently, the gateway proxies it, and the Alert Rules page offers an Import control, with tests. |
| P55 Paper execution quality scorecard | Delivered | Grade recorded paper fills by slippage and fee cost drag. | `GET /v1/paper-portfolios/{id}/execution-quality` derives slippage/fee bps, cost drag, and a quality grade from tenant-owned fills, the gateway proxies it, and Strategy Lab renders a scorecard, with tests. |

#### Market pulse & workspace maintenance (P61–P65, approved 2026-12-26)

Five features that add a market-breadth snapshot, watchlist pruning, per-rule trigger diagnostics, portfolio drift visibility, and portable correlation data. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P61 Market breadth pulse | Delivered | Summarize advancers/decliners and momentum for a bounded symbol set. | `GET /v1/market-breadth?symbols=&interval=&lookback_days=` returns tenant-scoped counts (advancers/decliners/unchanged), average return %, total volume, and top gainer/loser (bounded), the gateway proxies it, and the Dashboard shows a Market Pulse card, with tests. |
| P62 Watchlist symbol removal | Delivered | Remove symbols from an existing watchlist without recreating it. | `POST /v1/watchlists/{id}/symbols/remove` removes/dedupes bounded symbols from a tenant-owned watchlist (idempotent, missing symbols ignored), the gateway proxies it, and the Watchlists page offers a Remove-symbols control, with tests. |
| P63 Alert trigger rule stats | Delivered | Show per-rule trigger volume and recency over a bounded window. | `GET /v1/triggers/stats?days=&symbol=` returns tenant-scoped per-rule trigger counts, last-triggered time, and window totals (bounded), the gateway proxies it, and the Alert Triggers page shows a rule-stats table, with tests. |
| P64 Portfolio drift report | Delivered | Compare current holdings weights to target weights. | `POST /v1/portfolio-drift` returns per-holding current/target weight, drift %, and max absolute drift for equal-weight or supplied targets (stateless, bounded), the gateway proxies it, and the Portfolio page shows a drift panel, with tests. |
| P65 Correlation export | Delivered | Download the correlation matrix as CSV or JSON. | `GET /v1/correlation/export?symbols=&interval=&days=&format=` returns the same tenant-scoped correlation matrix/summary as CSV/JSON (bounded), the gateway proxies it, and the Screener page offers correlation export controls, with tests. |

#### Operations & workflow insights (P56–P60, approved 2026-12-25)

Five features that add trigger visibility, portfolio portability, faster watchlist/rule maintenance, and a breakout signal. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P56 Trigger summary report | Delivered | Aggregate alert trigger counts by day and symbol for a tenant over a bounded window. | `GET /v1/triggers/summary?days=&symbol=` returns tenant-scoped daily counts/totals (bounded), the gateway proxies it, and the Alert Triggers page shows a summary block, with tests. |
| P57 Portfolio export | Delivered | Download a manual portfolio's metadata and positions as CSV or JSON. | `GET /v1/portfolios/{id}/export` returns the tenant-owned portfolio (name, metadata, positions) as CSV/JSON, the gateway proxies it, and the Portfolio page has export controls, with tests. |
| P58 Watchlist symbol merge | Delivered | Add symbols to an existing watchlist without replacing it. | `POST /v1/watchlists/{id}/symbols` merges/dedupes bounded symbols into a tenant-owned watchlist (idempotent), the gateway proxies it, and the Watchlists page offers an Add-symbols control, with tests. |
| P59 Alert rules bulk status | Delivered | Pause or resume multiple owned alert rules in one request. | `POST /v1/alert-rules/bulk-status` updates status for bounded tenant-owned rule IDs (skipping deleted/missing as reported), the gateway proxies it, and the Alert Rules page offers bulk Pause/Resume, with tests. |
| P60 Breakout scanner | Delivered | Rank symbols by N-bar high/low breakout magnitude. | `GET /v1/breakouts?symbols=&interval=&lookback=` returns tenant-scoped breakout direction/magnitude/level for bounded symbols, the gateway proxies it, and the Screener page renders a breakout panel, with tests. |

#### Workspace productivity II (P26–P30, approved 2026-12-25)

Five more workflow and analytics features, shipped independently in order with the same conventions (tests, docs, own commit). Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P26 Alert rule snooze | Delivered | Snooze a rule until a chosen time (in addition to indefinite pause). | `PATCH /v1/alert-rules/{id}` accepts a snooze (duration/timestamp), command-service stores `snoozed_until`, alert-service skips snoozed rules until expiry, and the Alert Rules page offers Snooze controls with tests. |
| P27 Screener watchlist filter | Delivered | Filter the screener (and its export) to an explicit symbol set and show a per-watchlist performance snapshot. | `GET /v1/screener` and `/v1/screener/export` accept an optional `symbols` filter, and the Watchlists page renders a performance table for each watchlist's symbols using the filtered screener, with tests. |
| P28 Paper analytics export | Delivered | Download a paper portfolio's analytics (summary + equity curve) as CSV or JSON. | `GET /v1/paper-portfolios/{id}/analytics/export` returns the analytics as CSV/JSON (tenant-scoped), and Strategy Lab has an export control, with tests. |
| P29 Portfolio snapshot export | Delivered | Download a manual portfolio's saved valuation snapshots as CSV or JSON. | `GET /v1/portfolios/{id}/snapshots/export` returns snapshots as CSV/JSON (tenant-owned), and the Portfolio page has an export control, with tests. |
| P30 Normalized symbol comparison | Delivered | Compare 2–10 symbols on a percent-normalized basis over a window. | `GET /v1/compare` returns tenant-scoped normalized close series (bounded, capped), and the Market Data page renders a comparison chart, with tests. |

#### Risk & workflow tooling (P31–P35, approved 2026-12-25)

Five features that add risk signals, pair analytics, portfolio planning, and export workflows. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P31 Drawdown alert comparators | Delivered | Alert when drawdown from a rolling peak exceeds a threshold (%). | `drawdown_pct_above` / `drawdown_pct_below` comparators evaluate over price history (windowed), work in live engine/preview/backtest/optimizer, pass command-service validation, and the Alert Rules builder offers them, with tests. |
| P32 Pair basis study | Delivered | Chart the basis/spread between two symbols over a window. | `GET /v1/basis` returns tenant-scoped aligned bps-spread and ratio series plus summary stats (bounded), and the Market Data page renders a basis panel, with tests. |
| P33 Portfolio rebalance planner | Delivered | Compute buy/sell deltas to reach target weights. | `POST /v1/portfolio-rebalance` returns current weights, targets, and suggested trades for equal-weight or supplied targets (stateless), and the Portfolio page shows a rebalance plan panel, with tests. |
| P34 Chart journal export & tag filter | Delivered | Export chart notes and filter them by tag. | `GET /v1/chart-notes/export` returns tenant-owned notes as CSV/JSON with `symbol`/`interval`/`tag` filters, list supports `tag`, and the notes UI has export controls, with tests. |
| P35 Alert triggers export | Delivered | Download trigger history as CSV or JSON. | `GET /v1/triggers/export` returns tenant-scoped triggers as CSV/JSON with the existing filters, and the Alert Triggers page has export controls, with tests. |

#### Signal & export tooling (P36–P40, approved 2026-12-25)

Five features that add a volume signal and make key workspace objects portable as CSV/JSON. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P36 Volume spike alert comparators | Delivered | Alert when bar volume is an unusual multiple of recent average volume. | `volume_spike_above` / `volume_spike_below` comparators evaluate volume / avg(volume over window) over a rolling window, work in live engine/preview/backtest/optimizer, pass command-service validation, and the Alert Rules builder offers them, with tests. |
| P37 Watchlist export | Delivered | Download a watchlist's symbols as CSV or JSON. | `GET /v1/watchlists/{id}/export` returns the tenant-owned watchlist as CSV/JSON, and the Watchlists page has export controls, with tests. |
| P38 Paper portfolio export | Delivered | Download a paper portfolio's summary, positions, and fills as CSV or JSON. | `GET /v1/paper-portfolios/{id}/export` returns tenant-scoped portfolio detail as CSV/JSON, and Strategy Lab has an export control, with tests. |
| P39 Compare export | Delivered | Download normalized comparison series as CSV or JSON. | `GET /v1/compare/export` returns the same normalized series as CSV/JSON (tenant-scoped, bounded), and the Market Data compare panel has export controls, with tests. |
| P40 Portfolio positions export | Delivered | Download a manual portfolio's positions as CSV or JSON. | `GET /v1/portfolios/{id}/positions/export` returns tenant-owned positions as CSV/JSON, and the Portfolio page has export controls, with tests. |

#### Workspace workflow polish (P41–P45, approved 2026-12-25)

Five workflow features that make day-to-day workspace management faster and safer: portable rule configs, quick watchlist cloning, snapshot hygiene, paper-portfolio housekeeping, and bulk trigger triage. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P41 Alert rules export | Delivered | Download alert rule configurations as CSV or JSON. | `GET /v1/alert-rules/export` returns the tenant's alert rules as CSV/JSON (including condition/status/routing-relevant fields), and the Alert Rules page has export controls, with tests. |
| P42 Watchlist duplicate | Delivered | Clone a watchlist's name and symbols into a new watchlist. | `POST /v1/watchlists/{id}/duplicate` copies the watchlist for the same tenant (idempotent), and the Watchlists page has a Duplicate action, with tests. |
| P43 Portfolio snapshot delete | Delivered | Delete a saved valuation snapshot. | `DELETE /v1/portfolios/{id}/snapshots/{snapshot_id}` removes a tenant-owned snapshot (404 on foreign/missing), and the Portfolio page has a delete control, with tests. |
| P44 Paper portfolio rename | Delivered | Rename a paper portfolio. | `PATCH /v1/paper-portfolios/{id}` updates the portfolio name for the owning tenant (validation + 404 on foreign/missing), and Strategy Lab exposes a rename control, with tests. |
| P45 Trigger bulk acknowledge | Delivered | Acknowledge all unacknowledged triggers in one action. | `POST /v1/triggers/ack-all` acknowledges the tenant's unacknowledged triggers (optional `rule_id`/`symbol` filters), returns the count acknowledged, and the Alert Triggers page has an "Acknowledge all" action, with tests. |

#### Research & workflow expansion (P46–P50, approved 2026-12-25)

Five new features that add multi-horizon momentum, risk-based sizing, funding carry projection, watchlist import, and alert coverage visibility. Same conventions: shipped independently, in order, each with tests, docs, and its own commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P46 Momentum rotation heatmap | Delivered | Rank tracked symbols by 1h/24h/7d returns and momentum acceleration in one bounded read. | `GET /v1/momentum-rotation` returns tenant-scoped multi-horizon returns, score, and rank for up to 30 symbols with explicit coverage, and the Screener page renders a heatmap table, with tests. |
| P47 Volatility-aware position sizing | Delivered | Size a paper position from account equity, risk budget, and ATR-derived stop distance. | `POST /v1/position-sizing` returns stop distance, quantity, notional, risk amount, and R-multiple targets (bounded, tenant-scoped), and Strategy Lab offers a sizing calculator panel, with tests. |
| P48 Funding carry simulator | Delivered | Project carry PnL and break-even price move from stored funding samples. | `GET /v1/funding-carry` returns annualized funding, projected carry, break-even move, and sample consistency over a bounded horizon (tenant-scoped), and the Funding arbitrage panel offers a simulator, with tests. |
| P49 Watchlist import | Delivered | Create a watchlist from a pasted CSV or JSON symbol list. | `POST /v1/watchlists/import` validates and dedupes symbols into a new tenant-owned watchlist, the gateway proxies it, and the Watchlists page offers an Import control, with tests. |
| P50 Alert coverage matrix | Delivered | Show which symbols have active, paused, or snoozed alert rules and when they last fired. | `GET /v1/alert-coverage?symbols=` returns per-symbol rule counts, snooze expiry, last trigger time, and an uncovered flag (tenant-scoped, bounded), the gateway proxies it, and the Watchlists page shows coverage for a watchlist, with tests. |

#### New feature phases (approved 2026-12-21)

Five features were approved on 2026-12-21. Each is shipped independently, in order, with its own tests, docs, and commit. Status moves `Planned` → `In progress` → `Delivered`; when a phase is delivered its row is also added to [capabilities.md](capabilities.md) and the delivered milestones below.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P1 Replay trading | Delivered | Open and close paper positions while a historical replay plays, so a strategy can be practiced bar by bar against the past. | A paper position can be opened and closed from the replay clock, with fills at the replayed price, and tests cover the replay-bound fill path. |
| P2 Alert → paper order automation | Delivered | Optional per-rule action: when an alert fires, open or close a paper position in a chosen paper portfolio (never a real order). | A rule with the action enabled produces a paper fill on trigger, replay-safe (idempotent per trigger), with cross-tenant tests. |
| P3 Paper portfolio analytics | Delivered | Equity curve, max drawdown, win rate, average R, and Sharpe for a paper portfolio, beyond current holdings. | A read endpoint returns the metrics and the frontend renders them for a paper portfolio. |
| P4 Liquidation heatmap | Delivered | Aggregate stored forced orders into price × time buckets and render them beside the liquidation tape. | An aggregation read endpoint exists and the Market Data page shows the heatmap. |
| P5 Funding & open-interest history | Delivered | Read endpoints and chart panels for the derivatives samples (funding, open interest, long/short ratio) already stored in PostgreSQL. | History reads are tenant-scoped and charted, with tests. |

#### Next feature phases (P6–P10, approved 2026-12-21)

Five more features were approved on 2026-12-21, continuing the series above with the same conventions. The two comparator gaps that used to be listed here are now tracked as P6 and P7.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P6 Liquidation alert comparators | Delivered | Alert comparators over stored forced orders: rolling liquidation notional with a long/short split, the usual cooldown semantics, and backtest support. | A rule fires on a synthetic liquidation cascade and the engine, route, and cross-tenant tests cover it. |
| P7 Book-imbalance alert comparators | Delivered | Persist the depth-derived imbalance closes and add `book_imbalance_above` / `book_imbalance_below` comparators. | An alert fires on a synthetic imbalance series and cross-tenant depth can never feed it. |
| P8 Paper trading bracket orders | Delivered | Stop-loss, take-profit, and trailing-stop orders attached to paper entries, evaluated against candle highs/lows so exits are risk-managed. | Each bracket type exits a paper position with a recorded reason, idempotent per candle, with tests per order type. |
| P9 Strategy walk-forward optimizer | Delivered | Grid-sweep strategy parameters with an in-sample/out-of-sample split and an overfit delta, mirroring the alert-rule optimizer. | A queued optimization run returns ranked parameter sets with the overfit delta, and Strategy Lab shows them. |
| P10 Saved screener screens | Delivered | Named, tenant-owned screener filter sets: save, list, load, delete. | Screens persist per tenant through the gateway, with cross-tenant route tests and screener UI to save and load them. |

#### Paper-trading research loop (P11–P15, approved 2026-12-22)

Five features that make paper trading an honest research loop: realistic costs, a benchmark to beat, strategy comparison, portfolio risk, and one more notification channel. Same conventions as above: shipped independently, in order, each with tests, docs, and its own commit. The design is in `docs/superpowers/specs/2026-12-22-paper-trading-research-loop-design.md`.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P11 Trading cost model | Delivered | Configurable fee and slippage (bps) on paper portfolios, applied to every paper fill: strategy fills, rule paper actions, and replay orders. Analytics report the costs paid. | Fills book net of fee and slippage with the raw price retained, analytics expose total costs, and tests cover the buy/sell math plus the route. |
| P12 Paper portfolio benchmark | Delivered | The analytics read also returns a buy-and-hold benchmark curve for the same symbol over the portfolio's lifetime, with alpha and excess return. | The benchmark curve and alpha are computed from stored candles, tenant-scoped, and charted beside the equity curve in Strategy Lab. |
| P13 Strategy comparison | Delivered | Run several saved strategies over the same window in one request and rank them by return, max drawdown, and Sharpe. | A comparison read returns ranked results per strategy, and Strategy Lab can select strategies, run the comparison, and show the ranking. |
| P14 Portfolio risk analytics | Delivered | Risk reads for a manual portfolio: concentration (top-holding weight, HHI), historical VaR, and beta against a benchmark symbol. | The risk endpoint is tenant-scoped, computed from stored closes, rendered on the Portfolio page, and covered by tests. |
| P15 Discord notification channel | Delivered | Deliver alert and digest notifications to Discord webhooks beside email, Slack, Telegram, and generic webhooks. | A Discord channel can be created, tested, and used for delivery, with the notifier unit-tested and the frontend offering the channel kind. |

#### Workspace productivity (P21–P25, approved 2026-12-25)

Five workflow features that reduce friction in daily use: quieter rule management, portable screener/funding data, fast rule iteration, and portfolio value history. Same conventions as above: shipped independently, in order, each with tests, docs, and its own commit.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P21 Alert rule pause & resume | Delivered | Pause a noisy rule without deleting it and resume it later. | `PATCH /v1/alert-rules/{id}` toggles status active/paused in command-service, the alert engine ignores paused rules, and the Alert Rules page shows a Pause/Resume control with tests. |
| P22 Screener export | Delivered | Download the current screener snapshot as CSV or JSON. | `GET /v1/screener/export` returns the same snapshot as CSV/JSON (tenant-scoped), and the Screener page has a download control, with tests. |
| P23 Funding arbitrage export | Delivered | Download the funding-arbitrage ranking as CSV or JSON. | `GET /v1/funding-arbitrage/export` returns the ranking as CSV/JSON, and the Funding arbitrage panel has a download control, with tests. |
| P24 Alert rule duplicate | Delivered | Clone an existing rule's configuration into a new active rule. | `POST /v1/alert-rules/{id}/duplicate` copies the rule config for the same tenant, and the Alert Rules page has a Duplicate action, with tests. |
| P25 Portfolio valuation snapshots | Delivered | Save point-in-time portfolio valuations and chart value over time. | Snapshot create/list endpoints persist valuations per portfolio (tenant-owned), and the Portfolio page charts value history, with tests. |

#### Trading workspace polish (P16–P20, approved 2026-12-22)

Five features that connect the existing alert, screener, and paper-trading surfaces. Same conventions as above: shipped independently, in order, each with tests, docs, and its own commit. The design is in `docs/superpowers/specs/2026-12-22-trading-workspace-polish-design.md`.

| Phase | Status | Scope | Done when |
| --- | --- | --- | --- |
| P16 Large-print alert comparators | Delivered | Make large prints an alert source: publish them as domain events and add `large_print_above` / `large_print_below` comparators over a rolling window of net print notional, with the usual cooldown semantics and backtest support. | A rule fires on a synthetic large-print feed and the engine, route, and cross-tenant tests cover it. |
| P17 Funding arbitrage screener | Delivered | Rank the stored derivatives samples: annualized funding, open interest, long/short ratio, and mark price per symbol, surfaced as a Screener panel for crowded-positioning review. | A tenant-scoped ranked funding read exists and the Screener page shows it, with tests. |
| P18 Multi-portfolio comparison | Delivered | One read that returns several paper portfolios' analytics summaries and equity curves side by side, ranked by return, rendered in Strategy Lab. | The comparison read is tenant-scoped, ranks per portfolio, and Strategy Lab selects portfolios and shows the ranking. |
| P19 Alert dry-run preview | Delivered | Evaluate an unsaved rule payload over recent stored candles and return the triggers it would have produced, shown in the rule builder before saving. | The preview route is tenant-scoped, reuses the backtest evaluator, and the builder renders the would-be triggers. |
| P20 Paper fills on the chart | Delivered | Expose recent paper fills for a symbol across the tenant's portfolios and draw them as buy/sell markers on the Market Data chart behind a toggle. | The fills read is tenant-scoped with cross-tenant tests and the chart draws the markers when the toggle is on. |

## Delivered milestones

A condensed timeline. The [capability inventory](capabilities.md) is the current feature map; this section is history.

- **2026-08-23 — 0.1.0.** Initial platform: three Go services (ingest, stream processor, gateway), three Python services (query, command, alert), React frontend, shared Go/Python libraries, protobuf contracts, Compose stack, and test runners.
- **2026-11-15 — 0.2.0 and documentation review.** Crossing, percent-change, and RSI comparators; Telegram notifications; per-rule cooldowns; rule templates; trigger acknowledgment; migration `0004_alert_rule_params`. The documentation set was rewritten against the implementation, and historical ADRs were marked as intent rather than current behavior.
- **2026-11-26.** Alert-service tenant enforcement with cross-tenant route tests; ingestion claim/confirm/release dedupe; `Idempotency-Key` in CORS preflight; tenant-bound SSE stream tokens; real CSV/JSON export; `DEV_MODE` restricted to explicitly development environments; staging overlay no longer enables the auth bypass.
- **2026-11-27.** Persisted alert price history with admin backfill jobs; ingest coverage metrics and reasoned misses; dead-letter handling for malformed ticks; Coinbase ticks published under their actual quote (`BTCUSD`); shared internal auth token between gateway and services; production topology documented.
- **2026-11-28.** Eight high-priority product features started landing: rule backtesting, cross-venue spread rules, the market screener, multi-series live streams, composite AND/OR/NOT rules, per-rule notification routing with quiet hours and digests, batched indicator reads, and the corresponding UI work.
- **2026-11-29.** WebSocket trade streams became available (later the default), with durable Redis trade cursors and `buy_volume` in the candle contract.
- **2026-11-30.** Trade-based volume and order flow; large-print markers; `trade-semantics.md`; load-test harness, Prometheus alerts, operations/SLO page, and backup/restore scripts. The Coinbase maker-side inversion and the Binance `M`-flag decoding bug were fixed.
- **2026-12-01.** First load baseline recorded; backup/restore drill executed (all counts matched). The drill exposed and fixed restore-script and Compose defects.
- **2026-12-05.** Spread percentile comparators, retained spread baselines, and spread backtesting; Kubernetes production wiring (file-backed secrets, `CRYPTOSCOPE_ENV=production`, SASL_SSL, Redis TLS, HTTPS CORS, observability stack); Swarm health checks; self-contained local Compose (`docker-compose.local.yml`); WebSocket streams became the ingest default; advisory-locked migrations on every path; SLO latency targets adopted.
- **2026-12-06.** Recovery regression tests for processor redelivery; scratch-stack check that PostgreSQL/ClickHouse rows survive restart and Kafka replays a record. The full outage drill remains open.
- **2026-12-11.** Gateway Prometheus metrics (route-pattern labeled) closing the last recorded code gap for the availability and latency signals.
- **2026-12-14 → 2026-12-17.** The planned phase series advanced rapidly across analytics, charting, and trading workflows: depth capture and streaming, replay, order flow and footprint, strategies and backtests, the copilot, volume profile, correlation, levels, alert insights, chart workspaces and notes, anchored VWAP, risk, candlestick patterns, seasonality, multi-timeframe alignment, regime detection, divergences, data quality, journal insights, SMC, Fibonacci, sessions, Monte Carlo, pattern statistics, Hurst, liquidity, volatility cone, chart types, cascades, Kalman, GARCH, cointegration, lead-lag, book imbalance, VPIN, Kyle lambda, half-life, entropy, and Markov regimes.
- **2026-12-19.** Manual portfolios with valuation, the anomaly radar, derivatives sampling with funding comparators, share links, and scheduled market digests.
- **2026-12-20.** Price action and the copilot's final slice (SSE turns, usage metering, confirm-only drafts); the five proposed phases were reconciled against the code, with correlation clusters, watchlist concentration warnings, the depth heatmap, the walk-forward optimizer, and liquidation capture/reads shipping from the remaining gaps.
- **2026-12-21.** Capability inventory reviewed against the source. Liquidation and book-imbalance comparators remain open, alongside the remaining approved feature phases.
- **2026-12-21.** Replay practice trading (phase P1): tenant-owned replay sessions with manual buy/sell orders filled at the replay clock, a single averaged long position per session, mark-to-market equity, and a Replay page trade panel backed by command-service migration `0025_replay_trading`.
- **2026-12-21.** Alert → paper order automation (phase P2): a rule can carry one paper action (`buy`/`sell`) targeting a tenant-owned paper portfolio. Alert-service executes it at the triggering candle's close, keyed by trigger id in `paper_fills.source_trigger_id` (unique), so redelivery cannot trade twice; migration `0026_rule_paper_actions`.
- **2026-12-21.** Paper portfolio analytics (phase P3): a pure metrics module (win rate, profit factor, expectancy, average R, per-trade Sharpe, max drawdown, realized equity curve) served at `GET /v1/paper-portfolios/{id}/analytics` and rendered with an equity sparkline in Strategy Lab.
- **2026-12-21.** Liquidation heatmap (phase P4): a pure price × time notional bucketing of forced orders served at `GET /v1/liquidations/heatmap` (long/short split per cell, capped grid) and drawn beside the liquidation tape on the Market Data page.
- **2026-12-21.** Funding & open-interest history (phase P5): the existing `GET /v1/derivatives` read was reconciled as already shipped; the Funding & derivatives panel now charts open-interest and long/short history beside funding, and the read has route and store tests (newest-page ordering, `since_ms`, tenant requirement, limit bounds).
- **2026-12-21.** Liquidation alert comparators (phase P6): `stream-processor` now publishes `liquidation_updated` domain events, and `alert-service` keeps a bounded forced-order window (in memory, mirrored to the new `liquidation_history` table, migration `0027_liquidation_history`) that evaluates `liquidation_above`/`liquidation_below` rules on each forced order. Net notional is short minus long, so a short squeeze is positive and a long flush negative. Backtests, the replay-trigger route, and the optimizer replay the stored feed at candle closes; the comparators are rejected inside composite expressions because those are candle-driven.
- **2026-12-21.** Book-imbalance alert comparators (phase P7): `stream-processor` publishes `depth_updated` with each stored snapshot's resting-size imbalance, and `alert-service` scores `book_imbalance_above`/`book_imbalance_below` rules against a bounded per-tenant window persisted in `imbalance_history` (migration `0028_imbalance_history`). Unlike the market-wide forced-order feed, depth rules are matched to the event tenant only, and the threshold is validated to the `[-1, 1]` imbalance range. Backtests, replay-trigger, and the optimizer replay the stored series.
- **2026-12-22.** Paper-trading bracket orders (phase P8): a paper portfolio can start with optional stop-loss, take-profit, and trailing-stop percentages (migration `0029_paper_brackets`). The candle loop checks brackets before the strategy, books the exact level with a recorded reason, keeps the trailing peak on the position across restarts, and treats a bar that could have hit both a stop and a target conservatively as the stop.
- **2026-12-22.** Strategy walk-forward optimizer (phase P9): saved strategies are swept over entry/exit threshold grids on the shared optimization queue (migration `0030_strategy_optimizations` makes the rule id optional and adds the strategy snapshot). Each combination simulates the in-sample and out-of-sample halves independently, rows rank by out-of-sample return, and the overfit delta stays visible; Strategy Lab has an inline panel to queue, poll, and cancel sweeps.
- **2026-12-22.** Saved screener screens (phase P10): named, tenant-owned screener filter sets persist in `screener_screens` (migration `0031_screener_screens`) through command-service routes proxied by the gateway, and the Screener page can save the current filters, load one back, and delete it. Cross-tenant route tests cover the read and delete paths.
- **2026-12-22.** Trading cost model (phase P11): paper portfolios and replay sessions take optional fee and slippage in basis points (migration `0032_trading_costs`). Every fill books the slipped execution price, the raw market price, and the fee; position prices are cost bases, so recorded PnL is net. Sizing reserves entry costs, the paper analytics read reports `fees_paid`/`slippage_paid`, and the Strategy Lab and Replay forms accept the cost inputs.
- **2026-12-22.** Paper portfolio benchmark (phase P12): the analytics route prices a buy-and-hold of the same symbol from query-service candles over the portfolio's window (bounded to 2,000 candles) and returns its return, the strategy's alpha and absolute excess, and a benchmark curve sampled at the equity curve's timestamps. A query-service failure leaves the benchmark null without failing the portfolio's own analytics; Strategy Lab draws it dashed under the equity sparkline and shows Alpha and Hold.
- **2026-12-22.** Strategy comparison (phase P13): `POST /v1/strategy-comparisons` loads 2–10 tenant-owned saved strategies, reads each distinct symbol/interval once from query-service, replays every strategy through the existing close-based `simulate` engine on its own market, and ranks the rows by total return, then max drawdown, then per-bar Sharpe. Strategy Lab has a comparison panel with per-strategy selection and a ranked table.
- **2026-12-22.** Portfolio risk analytics (phase P14): `POST /v1/portfolio-risk` in query-service scores holdings from stored closes over a bounded lookback, reporting top-holding weight, HHI, historical 95% VaR (percent and quote currency), and beta against a chosen benchmark. Weights use absolute market value, returns are relative to the prior bar's gross exposure, and a window without two aligned closes is rejected. The Portfolio page renders the read beside the valuation.
- **2026-12-22.** Discord notification channel (phase P15): `discord` joins the channel kinds, the webhook URL is stored as the encrypted secret, and the notifier posts the alert and digest text as Discord message content. Notification worker, store, and the Notifications page offer the kind like Slack's.
- **2026-12-22.** Large-print alert comparators (phase P16): `stream-processor` publishes `large_print_updated` per stored print, and `alert-service` keeps a bounded per-tenant window (mirrored to `large_print_history`, migration `0033_large_print_history`) that evaluates `large_print_above`/`large_print_below` rules. Net notional is buys minus sells, so aggressive buying is positive. Backtests, the replay-trigger route, and the optimizer replay the stored feed at candle closes; the comparators are rejected inside composite expressions because those are candle-driven.
- **2026-12-22.** Funding arbitrage screener (phase P17): `GET /v1/funding-arbitrage` returns the newest derivatives sample per perpetual ranked by absolute annualized funding, with open interest, long/short ratio, mark price, and the funding sign; the Screener page renders it as a Funding arbitrage panel.
- **2026-12-22.** Multi-portfolio comparison (phase P18): `GET /v1/paper-portfolios/comparison?ids=` returns 2–10 tenant-owned portfolios' analytics ranked by total return, reusing the single-portfolio analytics read; one unknown or foreign id fails the read with 404 instead of being skipped, and Strategy Lab has a selection panel with the ranking table.
- **2026-12-22.** Alert dry-run preview (phase P19): `POST /v1/alert-rules/preview` validates an unsaved flat or composite rule with the shared vocabulary and replays it through the backtest machinery over a bounded window (2–2,000 bars, default 500) ending now, returning trigger markers, warmup, and whether the window fits retained history. Nothing is persisted; the Alert Rules builder shows the result beside the form.
- **2026-12-22.** Paper fills on the chart (phase P20):

- **2026-12-25.** Alert rule pause & resume (phase P21): command-service exposes `PATCH /v1/alert-rules/{id}` to toggle a rule between `active` and `paused` (deleted rules cannot be resumed). The alert engine already evaluates only active rules, and the Alert Rules page now has a Pause/Resume control.

- **2026-12-25.** Screener export (phase P22): `GET /v1/screener/export` downloads the tenant's screener snapshot as CSV or JSON with the same ranking and anomaly fields, and the Screener page adds CSV/JSON export buttons.

- **2026-12-25.** Funding arbitrage export (phase P23): `GET /v1/funding-arbitrage/export` downloads the ranked funding-arbitrage snapshot as CSV or JSON, and the Funding arbitrage panel adds export controls.

- **2026-12-25.** Alert rule duplicate (phase P24): `POST /v1/alert-rules/{id}/duplicate` clones an alert rule's configuration into a new active rule for the same tenant (idempotent), and the Alert Rules page adds a Duplicate action.

- **2026-12-25.** Portfolio valuation snapshots (phase P25): command-service stores point-in-time portfolio valuation snapshots (`POST/GET /v1/portfolios/{id}/snapshots`, tenant-owned, idempotent create) and the Portfolio page can save the current valuation and chart recent value history. `GET /v1/paper-fills?symbol=` returns the tenant's recent paper fills oldest first, filtered on the fills' own tenant so another tenant's portfolio can never contribute a marker. The Market Data chart draws them as star markers per side behind a "Paper fills" toggle that defaults off and refreshes only while shown.

- **2026-12-25.** Alert rule snooze (phase P26): `PATCH /v1/alert-rules/{id}` accepts `snooze_seconds` to snooze a rule for a bounded duration. Command-service stores `snoozed_until` (migration `0035_alert_rule_snooze`) and keeps the rule active so it resumes automatically when the snooze expires; alert-service skips active rules whose `snoozed_until` is still in the future. The Alert Rules page adds a Snooze control and shows the snooze state.


- **2026-12-25.** Drawdown alert comparators (phase P31): `drawdown_pct_above` / `drawdown_pct_below` compare the percent drop from the rolling peak close over a window, wired through the shared comparator vocabulary, alert evaluation/engine, command-service validation, and the Alert Rules builder; price-history based so preview/backtests/optimizer work unchanged.

- **2026-12-25.** Pair basis study (phase P32): `GET /v1/basis` returns an aligned bps spread and price-ratio series for two symbols over a window (tenant-scoped, query-service), with summary stats and a Market Data basis panel.

- **2026-12-25.** Portfolio rebalance planner (phase P33): `POST /v1/portfolio-rebalance` computes current/target weights and buy/sell deltas for equal-weight or custom targets (stateless query-service), rendered as a Portfolio page planning panel.

- **2026-12-25.** Chart journal export & tag filter (phase P34): `GET /v1/chart-notes/export` downloads tenant-owned notes as CSV/JSON with symbol/interval/tag filters, `GET /v1/chart-notes` accepts `tag`, and the notes panel exposes export controls.

- **2026-12-25.** Alert triggers export (phase P35): `GET /v1/triggers/export` downloads tenant-scoped trigger history as CSV or JSON (gateway-proxied), and the Alert Triggers page exposes export controls.

- **2026-12-25.** Volume spike alert comparators (phase P36): `volume_spike_above` / `volume_spike_below` compare the current bar's volume to the average volume over a rolling window (a multiple), wired through the shared comparator vocabulary, alert evaluation/backtests, command-service validation, and the Alert Rules builder, with tests.

- **2026-12-25.** Watchlist export (phase P37): `GET /v1/watchlists/{id}/export` downloads a tenant-owned watchlist (name and symbols) as CSV or JSON, and the Watchlists page exposes export controls.

- **2026-12-25.** Paper portfolio export (phase P38): `GET /v1/paper-portfolios/{id}/export` downloads a tenant-scoped paper portfolio summary, open position, and fills as CSV or JSON, and Strategy Lab exposes export controls.

- **2026-12-25.** Compare export (phase P39): `GET /v1/compare/export` downloads the same tenant-scoped normalized comparison series as CSV or JSON, and the Market Data compare panel exposes export controls.

- **2026-12-25.** Portfolio positions export (phase P40): `GET /v1/portfolios/{id}/positions/export` downloads a tenant-owned portfolio's positions as CSV or JSON, and the Portfolio page exposes export controls.

- **2026-12-25.** Alert rules export (phase P41): `GET /v1/alert-rules/export` downloads the tenant's alert rules as CSV or JSON (condition, status, schedule/routing-relevant fields), and the Alert Rules page exposes export controls.

- **2026-12-25.** Watchlist duplicate (phase P42): `POST /v1/watchlists/{id}/duplicate` clones a tenant watchlist's name and symbols into a new watchlist (idempotent), and the Watchlists page exposes a Duplicate action.

- **2026-12-25.** Portfolio snapshot delete (phase P43): `DELETE /v1/portfolios/{id}/snapshots/{snapshot_id}` removes a tenant-owned valuation snapshot, and the Portfolio page exposes a delete control.

- **2026-12-25.** Paper portfolio rename (phase P44): `PATCH /v1/paper-portfolios/{id}` renames a tenant-owned paper portfolio (migration `0036_paper_portfolio_name`), and Strategy Lab exposes a rename control.

- **2026-12-25.** Trigger bulk acknowledge (phase P45): `POST /v1/triggers/ack-all` acknowledges the tenant's unacknowledged triggers (optional `rule_id`/`symbol` filters) and returns the acknowledged count, and the Alert Triggers page exposes an Acknowledge all action.

- **2026-12-25.** Alert coverage matrix (phase P50): `GET /v1/alert-coverage?symbols=` rolls up active, snoozed, and paused alert rules plus the last trigger time per symbol, attributing composite and spread rules to every symbol they reference, and the Watchlists page renders a coverage table with uncovered badges.

- **2026-12-25.** Watchlist import (phase P49): `POST /v1/watchlists/import` parses pasted JSON or CSV (including the shape produced by watchlist export), dedupes and validates up to 50 symbols, and creates a tenant-owned watchlist; the Watchlists page offers an import form. Also added the missing templates for `volume_spike_above`/`volume_spike_below` so the template catalog covers every single-series comparator.

- **2026-12-25.** Funding carry simulator (phase P48): `GET /v1/funding-carry` projects carry PnL, annualized funding, break-even adverse price move, and sign consistency from up to 200 stored 8h funding samples for a bounded horizon, and the Funding arbitrage panel embeds the simulator. Also fixed the stale paper-portfolio test namespace missing `name`.

- **2026-12-25.** Volatility-aware position sizing (phase P47): `POST /v1/position-sizing` computes ATR-based stop distance, quantity, notional, risk amount, optional notional cap, and 1R/2R/3R targets from stored candles (tenant-scoped, stateless), and Strategy Lab has a sizing calculator panel.

- **2026-12-25.** Paper execution quality scorecard (phase P55): `GET /v1/paper-portfolios/{id}/execution-quality` summarizes tenant-owned paper fills into slippage/fee bps, cost drag, and a quality grade (`good`/`fair`/`poor`/`no_data`); Strategy Lab renders the scorecard.

- **2026-12-25.** Alert rule import (phase P54): `POST /v1/alert-rules/import` validates and creates up to 25 tenant-owned alert rules from an export-shaped JSON payload, skipping duplicate payloads within the import and staying idempotent by idempotency key; the Alert Rules page offers an Import JSON control.

- **2026-12-25.** Saved dashboard layouts (phase P53): `GET/POST /v1/dashboards` and `GET/PUT/DELETE /v1/dashboards/{id}` persist tenant-owned dashboard layouts (name, symbol, interval, widgets) in PostgreSQL (migration `0037_dashboard_layouts`), and the Dashboard page saves, loads, and deletes layouts.

- **2026-12-25.** Alert trigger markers on the chart (phase P52): `GET /v1/trigger-markers?symbol=` returns the tenant's recent alert triggers in a bounded time window, oldest first, for chart overlay use; the Market Data page draws them behind an off-by-default "Alert triggers" toggle.

- **2026-12-25.** Portfolio stress-test simulator (phase P51): `POST /v1/portfolio-stress` reprices signed holdings under a benchmark-wide shock plus per-symbol overrides from the caller's tenant candles, reporting base/stressed values, PnL, absolute-value weights, contributors ranked by absolute PnL, and `missing_symbols`; the Portfolio page renders a stress panel.

- **2026-12-25.** Trigger summary report (phase P56): `GET /v1/triggers/summary?days=&symbol=` aggregates tenant-owned alert triggers into UTC day buckets and top-symbol counts over a bounded window (default 7 days, max 90), and the Alert Triggers page shows a summary block.

- **2026-12-25.** Portfolio export (phase P57): `GET /v1/portfolios/{id}/export` downloads a tenant-owned portfolio's metadata and positions as CSV or JSON (gateway-proxied), and the Portfolio page exposes portfolio export controls.

- **2026-12-25.** Watchlist symbol merge (phase P58): `POST /v1/watchlists/{id}/symbols` merges and dedupes symbols into a tenant-owned watchlist (bounded to 100 symbols), and the Watchlists page offers an Add-symbols control.

- **2026-12-25.** Alert rules bulk status (phase P59): `POST /v1/alert-rules/bulk-status` pauses or resumes bounded tenant-owned alert rules in one request, reporting updated and skipped IDs, and the Alert Rules page offers Pause all / Resume all controls.

- **2026-12-25.** Breakout scanner (phase P60): `GET /v1/breakouts?symbols=&interval=&lookback=` ranks tenant-scoped symbols by N-bar high/low breakout direction and magnitude (bounded symbols/lookback), and the Screener page renders a breakout panel.

- **2026-12-25.** Momentum rotation heatmap (phase P46): `GET /v1/momentum-rotation` ranks up to 30 tenant-scoped symbols by 1h/24h/7d close-to-close returns and a recency-weighted hourly score with explicit horizon coverage, and the Screener page renders a heatmap table. Also fixed the missing `Field` import in `services/query-service/app/api/schemas.py` and the missing frontend `apiBlob`/`PortfolioSnapshot` references so the full test suites run clean.
## Conventions

- Record completed work in the delivered-milestones section above, condensed, not as a new essay. Keep the capability inventory current in the same change that ships a feature.
- Every open item should name its evidence (a command, a report, or a file) so "done" is checkable.
- Historical planning documents live in git history; don't resurrect them as current truth. ADRs are the exception and stay in [adr/](adr/README.md).

- **2026-12-26.** Market breadth pulse (phase P61): `GET /v1/market-breadth` summarizes advancers/decliners, average return, total volume, and top gainer/loser for a bounded symbol set (tenant-scoped, query-service), the gateway proxies it, and the Dashboard shows a Market Pulse card.

- **2026-12-27.** Symbol ticker snapshot (phase P91): `GET /v1/ticker?symbols=&interval=&window_hours=` returns a compact tenant-scoped per-symbol 24h-style snapshot (last, change %, high, low, volume, buy volume) over a bounded window, the gateway proxies it, and the Dashboard shows a Ticker card.

- **2026-12-27.** Volume leaders (phase P92): `GET /v1/volume-leaders?interval=&lookback_days=&limit=` ranks tenant-scoped symbols by traded volume over a bounded window (with close, buy volume, and change %), the gateway proxies it, and the Dashboard shows a Volume leaders card.

- **2026-12-27.** Backtest run delete (phase P93): `DELETE /v1/backtests/{run_id}` removes a tenant-owned backtest run (404 on foreign/missing), the gateway proxies it, and the Alert Rules backtest panel offers a Delete action with confirmation.

- **2026-12-27.** Replay session delete (phase P94): `DELETE /v1/replay-sessions/{id}` removes a tenant-owned replay session and its fills/positions (404 on foreign/missing), the gateway proxies it, and the Replay page offers a Delete action with confirmation.

- **2026-12-27.** Optimization run delete (phase P95): `DELETE /v1/optimizations/{run_id}` and `DELETE /v1/strategy-optimizations/{run_id}` remove tenant-owned alert-rule and strategy optimization runs (404 on foreign/missing), the gateway proxies them, and the Strategy Lab optimizer panel offers a Delete action with confirmation.

- **2027-01-01.** Market sentiment & Fear/Greed index (phase P96): `GET /v1/sentiment` (query-service, pure `domain/sentiment.py`) returns a tenant-scoped 0–100 composite of median window momentum, above-mean trend share, advancer/decliner breadth, annualized volatility, and volume-weighted taker-buy pressure, with renormalized weights for missing components, a trailing score history, and per-symbol rows; the gateway proxies it and the Dashboard shows a Sentiment card with gauge, component bars, history sparkline, and strongest/weakest symbols. Covered by pure/service/route tests and card component tests.

- **2027-01-01.** DCA & lump-sum simulator (phase P97): `POST /v1/dca-simulator` (query-service, pure `domain/dca.py`) invests a fixed amount at every Nth candle close with optional bps fees, books units and average cost, marks to the final close, and returns the contribution ledger, equity curve, and an equal-total lump-sum benchmark at the first close under the same fee; inputs and the 2,000-bar window are bounded, the gateway proxies it, and the Portfolio page adds a DCA panel with stats, a DCA-vs-lump verdict, curve, and buys table. Covered by pure/service/route tests (9) and panel tests.

- **2027-01-01.** Market map treemap (phase P98): the Dashboard gains a squarified treemap of up to 40 symbols sized by volume and colored by 24h change, reusing `GET /v1/volume-leaders` (no new endpoint). The deterministic squarified layout and change-color scale live in `frontend/src/lib/treemap.ts` (area conservation, tiling, and color tests), and `MarketTreemap.tsx` renders accessible keyboard/clickable tiles with a selected-symbol detail strip; the card renders nothing when the read is unavailable. Covered by layout and component tests.

- **2027-01-01.** Copilot usage & cost analytics (phase P99): `GET /v1/copilot/usage?days=` (command-service, pure `domain/usage.py` plus a range read over the existing `llm_usage` table) returns a zero-filled daily token/cost series, window totals, active days, today's usage, and daily budget remaining; the gateway proxies it and the Copilot page adds a Usage modal with stat cards, token/cost budget bars, a daily token chart, and a recent-day table. Cross-tenant seeding tests prove the ledger is tenant-scoped; covered by pure/service/route tests (7) and panel tests.

- **2027-01-01.** Global command palette (phase P100): Cmd/Ctrl+K (plus sidebar and mobile-header triggers) opens a palette that fuzzy-searches static pages/actions and the tenant's symbols, watchlists, alert rules, portfolios, and strategies, with grouped results and full arrow/Enter/Escape keyboard support. Matching/scoring/grouping is pure in `frontend/src/lib/palette.ts`; `CommandPalette.tsx` loads the existing list endpoints independently (per-source failure tolerant) and navigates with the router. Symbol hits deep-link to `/market-data?symbol=…`, and Market Data now initializes from that parameter and listens for an in-app set-symbol event. Covered by matcher and component tests plus the existing Layout/MarketData suites; no new backend route.

- **2026-12-26.** Watchlist symbol removal (phase P62): `POST /v1/watchlists/{id}/symbols/remove` removes bounded symbols from a tenant-owned watchlist (idempotent, missing symbols ignored), the gateway proxies it, and the Watchlists page offers a Remove-symbols control.

- **2026-12-26.** Alert trigger rule stats (phase P63): `GET /v1/triggers/stats` returns tenant-scoped per-rule trigger counts, last-triggered time, and window totals over a bounded window, the gateway proxies it, and the Alert Triggers page shows a rule-stats table.

- **2026-12-26.** Portfolio drift report (phase P64): `POST /v1/portfolio-drift` computes per-holding current/target weight drift and max absolute drift for equal-weight or supplied targets (stateless, tenant-scoped), the gateway proxies it, and the Portfolio page shows a drift panel.

- **2026-12-26.** Correlation export (phase P65): `GET /v1/correlation/export` downloads the tenant-scoped correlation matrix and summary as CSV or JSON (bounded), the gateway proxies it, and the Screener correlation panel offers export controls.

- **2026-12-26.** Alert rule bulk delete (phase P66): `POST /v1/alert-rules/bulk-delete` soft-deletes bounded tenant-owned alert rules (skipping missing or already-deleted IDs) and returns deleted/skipped counts, the gateway proxies it, and the Alert Rules page offers a bulk delete action with confirmation.

- **2026-12-26.** Watchlist bulk delete (phase P67): `POST /v1/watchlists/bulk-delete` deletes bounded tenant-owned watchlists (skipping missing or foreign IDs) and returns deleted/skipped counts, the gateway proxies it via the existing watchlists route, and the Watchlists page offers a bulk delete action with confirmation.

- **2026-12-26.** Portfolio snapshots clear (phase P68): `DELETE /v1/portfolios/{id}/snapshots` clears all saved valuation snapshots for a tenant-owned portfolio (idempotent), the gateway proxies it via the existing portfolio wildcard route, and the Portfolio page offers a Clear history action with confirmation.

- **2026-12-26.** Trigger summary export (phase P69): `GET /v1/triggers/summary/export` exports the tenant-scoped daily trigger summary as CSV/JSON over the same bounded window as the summary read, the gateway proxies it, and the Alert Triggers page offers summary export controls.

- **2026-12-26.** Trigger stats export (phase P70): `GET /v1/triggers/stats/export` exports tenant-scoped per-rule trigger stats as CSV/JSON over the same bounded window as the stats read, the gateway proxies it, and the Alert Triggers page offers stats export controls.

- **2026-12-26.** Watchlist rename (phase P71): `PATCH /v1/watchlists/{id}` renames a tenant-owned watchlist without replacing its symbols (tenant-scoped, 404 on foreign/missing), the gateway proxies it, and the Watchlists page offers a Rename control, with tests.

- **2026-12-26.** Paper portfolio reset (phase P72): `POST /v1/paper-portfolios/{id}/reset` clears a tenant-owned paper portfolio's fills and open position and restores cash/initial equity while keeping its configuration, the gateway proxies it, and Strategy Lab offers a Reset action with confirmation, with tests.

- **2026-12-26.** Alert rule bulk snooze (phase P73): `POST /v1/alert-rules/bulk-snooze` snoozes bounded tenant-owned alert rules for a bounded duration (skipping missing or deleted IDs) and returns updated/skipped counts, the gateway proxies it, and the Alert Rules page offers a Snooze all action, with tests.

- **2026-12-26.** Portfolio positions import (phase P74): `POST /v1/portfolios/{id}/positions/import` validates and upserts bounded positions by symbol/side into a tenant-owned manual portfolio, the gateway proxies it, and the Portfolio page offers an Import positions control, with tests.

- **2026-12-26.** Paper portfolio duplicate (phase P75): `POST /v1/paper-portfolios/{id}/duplicate` clones a tenant-owned paper portfolio's configuration into a new active portfolio (idempotent, no fills/position), the gateway proxies it, and Strategy Lab offers a Duplicate action, with tests.

- **2026-12-26.** Paper portfolio delete (phase P76): `DELETE /v1/paper-portfolios/{id}` deletes a tenant-owned paper portfolio and its fills/positions (404 on foreign/missing), the gateway proxies it, and Strategy Lab offers a Delete action with confirmation, with tests.

- **2026-12-26.** Dashboard layout duplicate (phase P77): `POST /v1/dashboards/{id}/duplicate` clones a tenant-owned dashboard layout (name/symbol/interval/widgets) into a new layout (idempotent), the gateway proxies it, and the Dashboard offers a Duplicate layout action, with tests.

- **2026-12-26.** Screener screen duplicate (phase P78): `POST /v1/screener-screens/{id}/duplicate` clones a tenant-owned screener screen (name/filters) into a new screen (idempotent), the gateway proxies it, and the Screener offers a Duplicate action, with tests.

- **2026-12-26.** Paper fills export (phase P79): `GET /v1/paper-portfolios/{id}/fills/export` exports a tenant-owned paper portfolio's fills as CSV/JSON (bounded, oldest first), the gateway proxies it, and Strategy Lab offers fills export controls, with tests.

- **2026-12-26.** Portfolio positions clear (phase P80): `DELETE /v1/portfolios/{id}/positions` clears all tenant-owned positions from a manual portfolio (204, idempotent, keeps the portfolio), the gateway proxies it, and the Portfolio page offers a Clear positions action, with tests.

- **2026-12-27.** Manual portfolio rename (phase P81): `PATCH /v1/portfolios/{id}` renames a tenant-owned manual portfolio (name-only, 404 on foreign/missing) through command-service and the gateway, and the Portfolio page offers a Rename control with route and page coverage.
- **2026-12-27.** Screener screen rename (phase P82): `PATCH /v1/screener-screens/{id}` renames a tenant-owned saved screener screen (name-only, 404 on foreign/missing) through command-service and the gateway, and the Screener page offers a Rename control with route/service coverage.
- **2026-12-27.** Dashboard layout rename (phase P83): `PATCH /v1/dashboards/{id}` renames a tenant-owned dashboard layout without replacing its widgets (name-only, 404 on foreign/missing) through command-service and the gateway, and the Dashboard page offers a Rename control with route/service coverage.
- **2026-12-27.** Alert trigger prune (phase P84): `POST /v1/triggers/prune` deletes tenant-owned alert triggers older than a bounded `older_than_days` window (1..3650) and returns the deleted count, proxied by the gateway; the Alert Triggers page offers a Prune-old control with confirmation and route tests.
- **2026-12-27.** Market movers leaderboard (phase P85): `GET /v1/leaderboard` ranks tenant-scoped symbols by return over a bounded window (gainers/losers/both) from stored candles, proxied by the gateway; the Dashboard shows a compact Market movers card, with query-service coverage.
- **2026-12-27.** Chart workspace rename (phase P86): `PATCH /v1/chart-workspaces/{id}` renames a tenant-owned chart workspace (name-only, 404 on foreign/missing) through command-service and the gateway, and the Market Data workspace picker offers a Rename control, with tests.
- **2026-12-27.** Chart workspace duplicate (phase P87): `POST /v1/chart-workspaces/{id}/duplicate` clones a tenant-owned chart workspace (name/symbol/interval/indicators) into a new workspace (idempotent, 404 on foreign/missing) through command-service and the gateway, and the Market Data workspace picker offers a Duplicate action, with tests.
- **2026-12-27.** Manual portfolio duplicate (phase P88): `POST /v1/portfolios/{id}/duplicate` clones a tenant-owned manual portfolio and its positions into a new portfolio (idempotent, 404 on foreign/missing) through command-service and the gateway, and the Portfolio page offers a Duplicate action, with tests.
- **2026-12-27.** Backtest run export (phase P89): `GET /v1/backtests/{run_id}/export?format=` exports a tenant-owned backtest run's summary and recorded trigger timeline as CSV/JSON (404 on foreign/missing), proxied by the gateway, and the Alert Rules backtest result view offers Export CSV/JSON controls, with tests.
- **2026-12-27.** Market breadth export (phase P90): `GET /v1/market-breadth/export?symbols=&interval=&lookback_days=&format=` exports the same tenant-scoped market breadth snapshot as CSV/JSON (bounded), proxied by the gateway, and the Dashboard Market Pulse card offers Export CSV/JSON controls, with tests.
