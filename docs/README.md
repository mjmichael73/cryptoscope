# Cryptoscope documentation

This folder is the project's documentation set. It is organized so each page has one job, and overlapping material is consolidated rather than duplicated.

## Where to start

| I want to… | Read |
| --- | --- |
| Understand the product at a glance | [`../README.md`](../README.md) |
| Know how the system is put together | [architecture](architecture.md) |
| Know whether a feature already exists | [capabilities](capabilities.md) |
| Call the API | [api](api.md) |
| Run it locally | [deployment](deployment.md) |
| Change code, run tests, open a change | [development](development.md) |
| Operate it: SLOs, metrics, incidents, backups | [operations](operations.md) |
| Understand the auth and tenant model | [security](security.md) |
| Understand volume, order flow and taker side | [trade semantics](trade-semantics.md) |
| Configure the LLM features | [LLM providers](llm-providers.md) |
| Know what is still open | [roadmap](roadmap.md) |
| Understand why a design choice was made | [ADR index](adr/README.md) |

## Documentation map

| Page | Contents |
| --- | --- |
| [architecture.md](architecture.md) | Runtime data flow, service responsibilities, storage and messaging, contracts, observability, and structural limitations |
| [api.md](api.md) | HTTP API reference for every client route, plus error and rate-limit behavior and the internal APIs |
| [capabilities.md](capabilities.md) | What the platform already does by product area, and what it explicitly does not do |
| [deployment.md](deployment.md) | Local Compose setup (both stacks), service endpoints, Compose files, Docker Swarm and Kubernetes paths, secrets, production validation, and rotation |
| [development.md](development.md) | Prerequisites, workflow, repository map, Make targets, test and lint runners, and contribution conventions |
| [operations.md](operations.md) | SLIs/SLOs, alert thresholds, dashboards, load-testing method and recorded baselines, and the incident, backup/restore, and outage-drill runbooks |
| [security.md](security.md) | Authentication and authorization boundaries, implemented controls, known gaps, and development-only behavior |
| [trade-semantics.md](trade-semantics.md) | Field-by-field Binance/Coinbase mapping, taker-side derivation, aggregation limits, and large-print semantics |
| [llm-providers.md](llm-providers.md) | Supported LLM API formats, provider examples, auth and limits for chart analysis and the market copilot |
| [roadmap.md](roadmap.md) | Open work only, plus a condensed record of delivered milestones and how the roadmap is maintained |
| [adr/](adr/README.md) | Architecture decision records, kept one decision per file and immutable once accepted |
| [measurements/](measurements/) | Raw load-test JSON reports referenced by the performance section of [operations.md](operations.md) |

## Sources of truth

When documents disagree, trust them in this order:

1. The implementation and checked-in configuration.
2. [api.md](api.md) for route-level behavior.
3. [capabilities.md](capabilities.md) for what exists at feature level.
4. Prose pages such as this one.

If a page disagrees with the code, the code is right and the page should be corrected in the same change. Dated plans, reports, and ADRs are historical records: they describe the intent at the time they were written and are annotated, not silently rewritten, when behavior moves on.

Historical planning documents and earlier revisions of this documentation set are preserved in git history rather than duplicated here.
