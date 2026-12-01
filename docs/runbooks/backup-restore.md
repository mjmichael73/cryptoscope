# Backup and restore

Covers PostgreSQL (watchlists, alert rules, triggers, `price_history`,
`backfill_jobs`, `backtest_runs`, notification routing), ClickHouse (`candles`,
`large_prints`), MongoDB (`raw_ticks`), and Kafka topic configuration.

## Scope and objectives

| Store | Backup method | Restore method | Proposed RPO | Proposed RTO |
| --- | --- | --- | --- | --- |
| PostgreSQL | `pg_dump -Fc` | `pg_restore --clean` | 24 h | 1 h |
| ClickHouse | Native-format export per table | truncate + `INSERT … FORMAT Native` | 24 h (rebuildable from Kafka + archive) | 2 h |
| MongoDB | `mongodump --archive --gzip` | `mongorestore --archive --gzip --drop` | 24 h | 2 h |
| Kafka | topic list and topic configs only | recreate topics manually | n/a (stream) | 30 min |
| Redis | not backed up | not restored | n/a | immediate |

Redis holds rate-limit buckets and 24-hour ingest dedupe keys. Losing Redis
means a small window of duplicate protection is lost, not data loss. Kafka
messages are not copied; candles and the raw archive are the durable record.

These RPO/RTO values are proposals, not measured capabilities.

## Prerequisites

- `POSTGRES_DSN`, `MONGO_URI`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` set for
  the environment being backed up.
- `pg_dump`/`pg_restore` on the host, or `PG_CONTAINER` pointing at a container
  that has them.
- Compose service names `clickhouse`, `mongo`, and `kafka`, or a `COMPOSE`
  override for another project name.
- A backup destination outside the datastore volumes, encrypted at rest. The
  scripts do not encrypt; use the storage layer or `age`/`gpg` around the
  directory.
- Never place backups in source control.

## Take a backup

```sh
BACKUP_DIR=/secure/backups/$(date -u +%Y%m%dT%H%M%SZ) ./scripts/backup.sh
```

or `make backup BACKUP_DIR=...`.

Dry-run first when changing the script or the environment:

```sh
DRY_RUN=1 POSTGRES_DSN=... MONGO_URI=... CLICKHOUSE_USER=... CLICKHOUSE_PASSWORD=... \
  ./scripts/backup.sh
```

The script writes:

```
postgres.dump
clickhouse-candles.native        (only when the table exists)
clickhouse-large_prints.native   (only when the table exists)
mongo-cryptoscope.archive.gz
kafka-topics.txt
kafka-topic-configs.txt
counts.txt
manifest.txt
```

`manifest.txt` records the timestamp, git commit, and target hosts. It does not
contain credentials. `counts.txt` records the source row counts per store
(`store|table|count`), which `scripts/restore.sh` compares against the restored
target. The script fails if the PostgreSQL dump or MongoDB archive is empty.

## Verify a backup

1. Confirm file sizes are non-trivial: `ls -lh "$BACKUP_DIR"`. `backup.sh`
   already fails on an empty dump, so a zero-byte artifact means it was deleted
   or truncated after the run.
2. List the PostgreSQL archive contents without restoring:
   `pg_restore --list "$BACKUP_DIR/postgres.dump" | head`.
3. Check `counts.txt` against the source: each line is the row count the dump
   was taken with, and the restore compares against it.
4. Count ClickHouse rows in the backup by restoring into a scratch database, or
   compare file size against the previous run for an obvious drop.
5. Confirm `kafka-topics.txt` names the expected topics (`market.ticks.raw`,
   `market.ticks.dlq`, `domain.events`, `alerts.triggers`).
6. Copy the directory to off-host storage and record where it went.

## Restore

Restoring is destructive. Always rehearse on a scratch stack first.

`restore.sh` preflights everything it can before touching a datastore: the
backup artifacts, `pg_restore`/`psql` (host or `PG_CONTAINER`), the ClickHouse
credentials, and the presence of `candles` and `large_prints` on the target. A
missing table aborts before PostgreSQL is replaced. A brand-new ClickHouse has
no schema, so start `stream-processor` once against that stack before restoring
— it creates both tables at startup.

The run ends by comparing PostgreSQL, ClickHouse, and MongoDB row counts with
`counts.txt` and exits non-zero on any mismatch, so "restore complete" means the
target matches the backup's counts rather than merely that the commands exited
0. A backup taken before `counts.txt` existed still restores, with a warning
that its counts were not compared.

```sh
BACKUP_DIR=/secure/backups/20261130T000000Z \
POSTGRES_DSN=postgresql://... MONGO_URI=mongodb://... \
CLICKHOUSE_USER=... CLICKHOUSE_PASSWORD=... \
RESTORE_CONFIRM=yes ./scripts/restore.sh
```

`RESTORE_MODE=append` skips the ClickHouse truncate and appends instead; use it
only when the target tables are known to be empty or the duplicates are
acceptable (the engine merges identical candle keys, but `large_prints` uses the
print identity as its key).

After restoring:

- Run `alembic upgrade head` for command-service if the backup predates a
  migration.
- Start stream-processor once so it creates the ClickHouse schema. This is
  required *before* a restore into a new stack; the preflight refuses to run
  without `candles` and `large_prints`.
- Restart command-service, query-service, alert-service, and the gateway.
- Check `GET /v1/symbols` and one candle read with the gateway credentials.
- Check `price_history` row counts against the backup's tenant/series list.

## Drill schedule

Run a restore drill at least quarterly and after any schema migration:

1. Provision a scratch stack with no production credentials, and start
   `stream-processor` once so ClickHouse has its `candles`/`large_prints`
   schema.
2. Restore the newest backup.
3. Record wall-clock restore time per store (this is the measured RTO).
4. Check the counts the restore prints against `counts.txt`, then compare a
   sample of candle closes, triggers, and rules by hand.
5. Delete the scratch stack and record the result in the table below.

| Date | Backup | PostgreSQL | ClickHouse | MongoDB | Measured RTO | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-01 | `backup-20261201T001731Z` (local Compose) | 1 rule, 1 watchlist, 2 triggers, 227 closes | 379 candles, 75 prints | 1,416 raw ticks | 3 s (backup 6 s) | Restored into scratch project `cryptoscope-drill` and database `cryptoscope_drill`; all seven counts matched `counts.txt`, `large_prints` and `raw_ticks` included. 33 KB PostgreSQL dump, so this validates the procedure, not a production RTO |

**What the drill found (all fixed):** `docker compose` could not be parsed
without `--profile dev` because `frontend` depended on the profiled `keycloak`,
and `make up-all` listed a `postgres` service the file does not define. The
restore's post-check ran host `psql` under `|| true`, so a host without the
client printed `psql: command not found` and still ended with "restore
complete". Restoring into a ClickHouse without tables truncated *after*
PostgreSQL had already been replaced, leaving a half-restored target. And the
script never required `CLICKHOUSE_USER`/`CLICKHOUSE_PASSWORD` even though it
needs them for every ClickHouse step.

## Known gaps

- Kafka topic recreation is manual; there is no scripted restore of topic
  configuration.
- Redis is intentionally excluded, so rate-limit and dedupe state reset.
- The scripts assume the Compose service names; adapt `COMPOSE` for another
  deployment.
- Backups are not encrypted by the scripts.
- A new ClickHouse needs `stream-processor` to run once before a restore so the
  tables exist; the restore refuses to start without them.
- Prometheus TSDB, Loki chunks, and Grafana's database are not backed up.
  Dashboards and provisioning are in git, so only alert state and history are
  lost.
- Verification compares row counts, not contents; the sample close comparison
  in the drill steps stays manual.
- The measured RTO above used a 33 KB PostgreSQL dump and a few hundred rows.
  Re-measure with production-sized data before relying on the proposed 1–2 h
  RTOs.
