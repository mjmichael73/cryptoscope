# Roadmap

This page lists only what is open. What is already delivered is inventoried in the [capability inventory](CAPABILITIES.md). The dated narrative of everything delivered (November 15, 2026 onward) is preserved in [archived roadmap history](archive/roadmap-history.md); do not add new history here. The archive keeps the relative links of its original location, so a few links inside it do not resolve from `docs/archive/`.

## Open work

### Production verification

- **Deploy either supported path to a real cluster.** Neither the Swarm stack nor the Kubernetes overlays have run against a live cluster. Replace the operator placeholders first: Kafka broker endpoints, datastore `ipBlock` CIDRs, the CORS origin, TLS certificates, the `cryptoscope-secrets` Secret and registry pull secret, and a default StorageClass. See [production topologies](production-topology.md#gaps-to-close-before-exposure).
- **Run the outage-recovery drill.** Procedures exist in the [outage drill runbook](runbooks/outage-drills.md) for broker, database, and downstream outages plus consumer replay; none has been executed.
- **Back up observability state.** Prometheus, Grafana, Loki and Jaeger state are excluded from the backup scripts ([backup and restore](runbooks/backup-restore.md)). Kafka topics and Redis are documented as manual/rebuildable.
- **Re-confirm the SLOs in the target environment.** The latency targets in [operations](operations.md) come from a single-host Compose baseline with about 3× headroom; no error budget is in force yet.

### Security hardening

- **Stream tokens travel in query strings.** They are short-lived and series-scoped, but edge and access logs must strip query parameters; keep `STREAM_TOKEN_TTL_SECONDS` short. See [security](SECURITY.md).

### Test depth

- The deferred review minors from the B0-B8 refactor batches are recorded in each batch plan under `docs/superpowers/plans/`; the largest remaining frontend gaps are the `Admin`, `AlertRules`, and `MarketData` page branches.

## Planned phases

The five phases proposed on December 20, 2026 were reconciled against the code the same day: most were already delivered, and the remaining gaps shipped. Two evaluable-rule gaps stay open; each is independently shippable and gets its own spec and plan under `docs/superpowers/` before implementation.

### Liquidation alert comparators

`GET /v1/liquidations` and the liquidation tape are delivered, but no alert comparator reads stored forced orders yet. Add liquidation-notional comparators (with a long/short split) over a rolling series, with the usual cooldown semantics and backtest support.

**Done when:** a rule fires on a synthetic liquidation cascade and the engine, route, and cross-tenant tests cover it.

### Book-imbalance alert comparators

`GET /v1/book-imbalance` and the depth heatmap are delivered, but the imbalance report is not an evaluable rule comparator. Persist the imbalance closes and add `book_imbalance_above` / `book_imbalance_below`.

**Done when:** an alert fires on a synthetic imbalance series and cross-tenant depth can never feed it.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
