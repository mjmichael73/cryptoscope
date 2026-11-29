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
manifest.txt
```

`manifest.txt` records the timestamp, git commit, and target hosts. It does not
contain credentials.

## Verify a backup

1. Confirm file sizes are non-trivial: `ls -lh "$BACKUP_DIR"`.
2. List the PostgreSQL archive contents without restoring:
   `pg_restore --list "$BACKUP_DIR/postgres.dump" | head`.
3. Count ClickHouse rows in the backup by restoring into a scratch database, or
   compare file size against the previous run for an obvious drop.
4. Confirm `kafka-topics.txt` names the expected topics (`market.ticks.raw`,
   `market.ticks.dlq`, `domain.events`, `alerts.triggers`).
5. Copy the directory to off-host storage and record where it went.

## Restore

Restoring is destructive. Always rehearse on a scratch stack first.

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
- Start stream-processor so it recreates missing ClickHouse tables before
  inserting.
- Restart command-service, query-service, alert-service, and the gateway.
- Check `GET /v1/symbols` and one candle read with the gateway credentials.
- Check `price_history` row counts against the backup's tenant/series list.

## Drill schedule

Run a restore drill at least quarterly and after any schema migration:

1. Provision a scratch stack with no production credentials.
2. Restore the newest backup.
3. Record wall-clock restore time per store (this is the measured RTO).
4. Compare row counts and a sample of candle closes, triggers, and rules.
5. Delete the scratch stack and record the result in the table below.

| Date | Backup | PostgreSQL | ClickHouse | MongoDB | Measured RTO | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| — | — | — | — | — | not drilled | Scripts added 2026-11-30; no drill executed |

## Known gaps

- Kafka topic recreation is manual; there is no scripted restore of topic
  configuration.
- Redis is intentionally excluded, so rate-limit and dedupe state reset.
- The scripts assume the Compose service names; adapt `COMPOSE` for another
  deployment.
- Backups are not encrypted by the scripts.
