#!/usr/bin/env bash
# Back up cryptoscope's durable state.
#
# Covered: PostgreSQL (pg_dump custom format), ClickHouse (candles and
# large_prints in Native format), MongoDB raw_ticks (archive), and Kafka topic
# and topic-config descriptions.
#
# Redis holds only rebuildable state (rate-limit buckets and 24-hour ingest
# dedupe keys), so it is deliberately not dumped. Kafka message data is not
# copied; topics are recreated from the description dump and the pipeline
# refills candles from live ticks.
#
# The script checks that the PostgreSQL dump and MongoDB archive are non-empty
# and records source row counts in counts.txt, which scripts/restore.sh compares
# against the restored target.
#
# Usage:
#   POSTGRES_DSN=... ./scripts/backup.sh
#   BACKUP_DIR=/secure/cryptoscope-2026-11-30 DRY_RUN=1 ./scripts/backup.sh
#
# Environment:
#   POSTGRES_DSN     required; the same DSN the services use
#   PG_CONTAINER     optional container with pg_dump; when unset, a host pg_dump is used
#   MONGO_URI        required for the MongoDB archive
#   MONGO_DB         default cryptoscope
#   CLICKHOUSE_DB    default cryptoscope
#   CLICKHOUSE_USER / CLICKHOUSE_PASSWORD  required by the ClickHouse client
#   COMPOSE          default "docker compose"
#   BACKUP_DIR       default backups/<UTC timestamp>
#   DRY_RUN          1 prints the commands without running them

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-backups/$(date -u +%Y%m%dT%H%M%SZ)}"
DRY_RUN="${DRY_RUN:-0}"
COMPOSE="${COMPOSE:-docker compose}"
MONGO_DB="${MONGO_DB:-cryptoscope}"
CLICKHOUSE_DB="${CLICKHOUSE_DB:-cryptoscope}"

export POSTGRES_DSN="${POSTGRES_DSN:-}"
export MONGO_URI="${MONGO_URI:-}"

note() { printf '==> %s\n' "$*"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
run_shell() {
  printf '+ %s\n' "$1"
  if [ "$DRY_RUN" != "1" ]; then
    bash -o pipefail -c "$1"
  fi
}

[ -n "$POSTGRES_DSN" ] || fail "POSTGRES_DSN is required"
[ -n "$MONGO_URI" ] || fail "MONGO_URI is required"
[ -n "${CLICKHOUSE_USER:-}" ] || fail "CLICKHOUSE_USER is required"
[ -n "${CLICKHOUSE_PASSWORD:-}" ] || fail "CLICKHOUSE_PASSWORD is required"

if [ "$DRY_RUN" != "1" ]; then
  mkdir -p "$BACKUP_DIR"
  printf '+ mkdir -p %s\n' "$BACKUP_DIR"
else
  printf '+ mkdir -p %s\n' "$BACKUP_DIR"
fi

note "PostgreSQL -> $BACKUP_DIR/postgres.dump"
if [ -n "${PG_CONTAINER:-}" ]; then
  run_shell "docker exec '$PG_CONTAINER' pg_dump -Fc -d \"\$POSTGRES_DSN\" > '$BACKUP_DIR/postgres.dump'"
else
  if [ "$DRY_RUN" != "1" ]; then
    command -v pg_dump >/dev/null 2>&1 || fail "pg_dump not found; install the PostgreSQL client or set PG_CONTAINER"
  fi
  run_shell "pg_dump -Fc -d \"\$POSTGRES_DSN\" > '$BACKUP_DIR/postgres.dump'"
fi

note "ClickHouse -> $BACKUP_DIR/clickhouse-<table>.native"
for table in candles large_prints; do
  exists=""
  if [ "$DRY_RUN" = "1" ]; then
    printf '+ %s exec -T clickhouse clickhouse-client ... --query "EXISTS TABLE %s"\n' "$COMPOSE" "$table"
  else
    exists="$(
      $COMPOSE exec -T clickhouse clickhouse-client \
        --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
        --database "$CLICKHOUSE_DB" --query "EXISTS TABLE $table" 2>/dev/null | tr -d '[:space:]'
    )"
  fi
  if [ "$DRY_RUN" != "1" ] && [ "$exists" != "1" ]; then
    note "  $table does not exist yet; skipping"
    continue
  fi
  run_shell "$COMPOSE exec -T clickhouse clickhouse-client --user \"\$CLICKHOUSE_USER\" --password \"\$CLICKHOUSE_PASSWORD\" --database \"\$CLICKHOUSE_DB\" --query \"SELECT * FROM $table FORMAT Native\" > \"$BACKUP_DIR/clickhouse-$table.native\""
done

note "MongoDB -> $BACKUP_DIR/mongo-$MONGO_DB.archive.gz"
run_shell "$COMPOSE exec -T mongo mongodump --archive --gzip --uri \"\$MONGO_URI\" --db \"\$MONGO_DB\" > \"$BACKUP_DIR/mongo-$MONGO_DB.archive.gz\""

note "Kafka topic configuration -> $BACKUP_DIR/kafka-*.txt"
run_shell "$COMPOSE exec -T kafka kafka-topics --bootstrap-server localhost:9092 --describe > \"$BACKUP_DIR/kafka-topics.txt\""
run_shell "$COMPOSE exec -T kafka kafka-configs --bootstrap-server localhost:9092 --describe --all --entity-type topics > \"$BACKUP_DIR/kafka-topic-configs.txt\""

if [ "$DRY_RUN" != "1" ]; then
  note "validating artifacts"
  [ -s "$BACKUP_DIR/postgres.dump" ] || fail "postgres.dump is empty"
  [ -s "$BACKUP_DIR/mongo-$MONGO_DB.archive.gz" ] || fail "MongoDB archive is empty"
  [ -s "$BACKUP_DIR/kafka-topics.txt" ] ||
    printf '    warning: kafka-topics.txt is empty; the broker described no topics\n'

  note "row counts -> $BACKUP_DIR/counts.txt"
  counts_file="$BACKUP_DIR/counts.txt"
  : >"$counts_file"
  record_count() { printf '%s|%s|%s\n' "$1" "$2" "$3" >>"$counts_file"; }
  pg_count() {
    if [ -n "${PG_CONTAINER:-}" ]; then
      docker exec "$PG_CONTAINER" psql "$POSTGRES_DSN" -tAc "$1"
    else
      psql "$POSTGRES_DSN" -tAc "$1"
    fi
  }
  for table in alert_rules alert_triggers price_history watchlists; do
    n=$(pg_count "SELECT count(*) FROM $table" 2>/dev/null | tr -d '[:space:]') || n=""
    [ -n "$n" ] && record_count postgres "$table" "$n"
  done
  for table in candles large_prints; do
    [ -f "$BACKUP_DIR/clickhouse-$table.native" ] || continue
    n=$($COMPOSE exec -T clickhouse clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --database "$CLICKHOUSE_DB" --query "SELECT count() FROM $table" 2>/dev/null | tr -d '[:space:]') || n=""
    [ -n "$n" ] && record_count clickhouse "$table" "$n"
  done
  n=$($COMPOSE exec -T mongo mongosh --quiet "$MONGO_URI" --eval "print(db.getSiblingDB('$MONGO_DB').raw_ticks.countDocuments())" 2>/dev/null | tr -d '[:space:]') || n=""
  [ -n "$n" ] && record_count mongo raw_ticks "$n"
  note "wrote $counts_file"

  {
    printf 'created_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'git_commit=%s\n' "$(git rev-parse HEAD 2>/dev/null || echo unknown)"
    printf 'postgres_dsn_host=%s\n' "$(printf '%s' "$POSTGRES_DSN" | sed -E 's#^[^@]*@##; s#/.*##')"
    printf 'mongo_db=%s\n' "$MONGO_DB"
    printf 'clickhouse_db=%s\n' "$CLICKHOUSE_DB"
    printf 'notes=Redis is rebuildable and not dumped; Kafka messages are not dumped.\n'
  } >"$BACKUP_DIR/manifest.txt"
  note "wrote $BACKUP_DIR/manifest.txt"
fi

note "backup complete: $BACKUP_DIR"
