#!/usr/bin/env bash
# Restore a cryptoscope backup created by scripts/backup.sh.
#
# Restoring is destructive: PostgreSQL is restored with --clean, ClickHouse
# tables are truncated in replace mode, and MongoDB is restored with --drop.
# It therefore requires an explicit RESTORE_CONFIRM=yes and should target a
# scratch stack first (see docs/runbooks/backup-restore.md).
#
# Everything that can be checked is checked before the first datastore is
# touched: that the backup holds artifacts, that the client tools exist, that
# the ClickHouse credentials are set, and that the target tables exist. A
# missing table aborts here instead of after PostgreSQL has been replaced;
# stream-processor owns that schema, so start it once against a new stack.
#
# The restore then compares the target's row counts with counts.txt, which
# scripts/backup.sh writes from the source. A mismatch exits non-zero.
#
# Usage:
#   BACKUP_DIR=backups/20261130T120000Z RESTORE_CONFIRM=yes ./scripts/restore.sh
#   BACKUP_DIR=backups/... RESTORE_MODE=append RESTORE_CONFIRM=yes ./scripts/restore.sh
#
# Environment:
#   BACKUP_DIR       required; a directory produced by scripts/backup.sh
#   RESTORE_CONFIRM  must be "yes"
#   RESTORE_MODE     replace (default) or append; append skips the ClickHouse truncate
#   POSTGRES_DSN, MONGO_URI, CLICKHOUSE_* as in scripts/backup.sh
#   PG_CONTAINER     optional container with pg_restore/psql
#   COMPOSE          default "docker compose"; use "-p <project>" for a scratch stack
#   MONGO_DB         default cryptoscope
#   CLICKHOUSE_DB    default cryptoscope
#   DRY_RUN          1 prints the commands without running them

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-}"
RESTORE_CONFIRM="${RESTORE_CONFIRM:-}"
RESTORE_MODE="${RESTORE_MODE:-replace}"
DRY_RUN="${DRY_RUN:-0}"
COMPOSE="${COMPOSE:-docker compose}"
MONGO_DB="${MONGO_DB:-cryptoscope}"
CLICKHOUSE_DB="${CLICKHOUSE_DB:-cryptoscope}"
CH_TABLES=(candles large_prints)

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

[ -n "$BACKUP_DIR" ] || fail "BACKUP_DIR is required"
[ "$RESTORE_CONFIRM" = "yes" ] || fail "Refusing to restore without RESTORE_CONFIRM=yes"
[ -d "$BACKUP_DIR" ] || fail "backup directory not found: $BACKUP_DIR"
[ -n "$POSTGRES_DSN" ] || fail "POSTGRES_DSN is required"
[ -n "$MONGO_URI" ] || fail "MONGO_URI is required"

case "$RESTORE_MODE" in
  replace | append) ;;
  *) fail "RESTORE_MODE must be replace or append" ;;
esac

postgres_dump="$BACKUP_DIR/postgres.dump"
mongo_archive="$BACKUP_DIR/mongo-$MONGO_DB.archive.gz"
ch_tables=()
for table in "${CH_TABLES[@]}"; do
  [ -f "$BACKUP_DIR/clickhouse-$table.native" ] && ch_tables+=("$table")
done

if [ ! -f "$postgres_dump" ] && [ ! -f "$mongo_archive" ] && [ "${#ch_tables[@]}" -eq 0 ]; then
  fail "no backup artifacts found in $BACKUP_DIR (expected postgres.dump, clickhouse-*.native, or mongo-$MONGO_DB.archive.gz)"
fi

# --- preflight: everything below must pass before the first destructive step ---

if [ -f "$postgres_dump" ] && [ "$DRY_RUN" != "1" ]; then
  if [ -n "${PG_CONTAINER:-}" ]; then
    docker exec "$PG_CONTAINER" sh -c 'command -v pg_restore >/dev/null' ||
      fail "pg_restore not found in container $PG_CONTAINER"
  else
    command -v pg_restore >/dev/null 2>&1 ||
      fail "pg_restore not found; install the PostgreSQL client or set PG_CONTAINER"
  fi
fi

if [ "${#ch_tables[@]}" -gt 0 ]; then
  [ -n "${CLICKHOUSE_USER:-}" ] || fail "CLICKHOUSE_USER is required to restore ClickHouse tables"
  [ -n "${CLICKHOUSE_PASSWORD:-}" ] || fail "CLICKHOUSE_PASSWORD is required to restore ClickHouse tables"
fi

ch_query() {
  $COMPOSE exec -T clickhouse clickhouse-client \
    --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
    --database "$CLICKHOUSE_DB" --query "$1"
}

pg_query() {
  if [ -n "${PG_CONTAINER:-}" ]; then
    docker exec "$PG_CONTAINER" psql "$POSTGRES_DSN" -tAc "$1"
  else
    psql "$POSTGRES_DSN" -tAc "$1"
  fi
}

if [ "${#ch_tables[@]}" -gt 0 ] && [ "$DRY_RUN" != "1" ]; then
  for table in "${ch_tables[@]}"; do
    exists=$(ch_query "EXISTS TABLE $table" 2>/dev/null | tr -d '[:space:]') || exists=""
    [ "$exists" = "1" ] || fail "ClickHouse table $table does not exist on the target; start stream-processor once against this stack so it creates the schema, then re-run this restore"
  done
fi

note "restoring from $BACKUP_DIR (mode: $RESTORE_MODE)"

if [ -f "$postgres_dump" ]; then
  note "PostgreSQL"
  if [ -n "${PG_CONTAINER:-}" ]; then
    run_shell "docker exec -i '$PG_CONTAINER' pg_restore --clean --if-exists --no-owner -d \"\$POSTGRES_DSN\" < '$postgres_dump'"
  else
    run_shell "pg_restore --clean --if-exists --no-owner -d \"\$POSTGRES_DSN\" '$postgres_dump'"
  fi
else
  note "no postgres.dump; skipping PostgreSQL"
fi

for table in "${ch_tables[@]}"; do
  file="$BACKUP_DIR/clickhouse-$table.native"
  note "ClickHouse $table"
  if [ "$RESTORE_MODE" = "replace" ]; then
    run_shell "$COMPOSE exec -T clickhouse clickhouse-client --user \"\$CLICKHOUSE_USER\" --password \"\$CLICKHOUSE_PASSWORD\" --database \"\$CLICKHOUSE_DB\" --query \"TRUNCATE TABLE $table\""
  fi
  run_shell "$COMPOSE exec -T clickhouse clickhouse-client --user \"\$CLICKHOUSE_USER\" --password \"\$CLICKHOUSE_PASSWORD\" --database \"\$CLICKHOUSE_DB\" --query \"INSERT INTO $table FORMAT Native\" < '$file'"
done

if [ -f "$mongo_archive" ]; then
  note "MongoDB"
  run_shell "$COMPOSE exec -T mongo mongorestore --archive --gzip --drop --uri \"\$MONGO_URI\" < '$mongo_archive'"
else
  note "no MongoDB archive; skipping"
fi

note "Kafka and Redis are not restored automatically"
printf '    Recreate topics from %s/kafka-topic-configs.txt if the cluster is new.\n' "$BACKUP_DIR"
printf '    Redis rate-limit and dedupe keys are rebuildable and intentionally skipped.\n'

# --- verify: compare the restored counts with the counts recorded at backup ---

mongo_count() {
  $COMPOSE exec -T mongo mongosh --quiet "$MONGO_URI" \
    --eval "print(db.getSiblingDB('$MONGO_DB').$1.countDocuments())"
}

expected_count() {
  [ -f "$BACKUP_DIR/counts.txt" ] || return 0
  awk -F'|' -v store="$1" -v name="$2" '$1 == store && $2 == name { print $3; exit }' "$BACKUP_DIR/counts.txt"
}

actual_count() {
  case "$1" in
    postgres) pg_query "SELECT count(*) FROM $2" ;;
    clickhouse) ch_query "SELECT count(*) FROM $2" ;;
    mongo) mongo_count "$2" ;;
    *) return 1 ;;
  esac
}

mismatches=0
verification=()

check_count() {
  local store="$1" name="$2" expected actual
  expected=$(expected_count "$store" "$name")
  actual=$(actual_count "$store" "$name" 2>/dev/null | tr -d '[:space:]') || actual=""
  if [ -z "$actual" ]; then
    verification+=("$(printf '    %-10s %-16s could not be read' "$store" "$name")")
    mismatches=$((mismatches + 1))
  elif [ -n "$expected" ] && [ "$expected" != "$actual" ]; then
    verification+=("$(printf '    %-10s %-16s expected %s, got %s' "$store" "$name" "$expected" "$actual")")
    mismatches=$((mismatches + 1))
  else
    verification+=("$(printf '    %-10s %-16s %s' "$store" "$name" "$actual")")
  fi
}

if [ "$DRY_RUN" != "1" ]; then
  note "verifying the restore"
  if [ -f "$postgres_dump" ]; then
    for table in alert_rules alert_triggers price_history watchlists; do
      check_count postgres "$table"
    done
  fi
  for table in "${ch_tables[@]}"; do
    check_count clickhouse "$table"
  done
  if [ -f "$mongo_archive" ]; then
    check_count mongo raw_ticks
  fi
  printf '%s\n' "${verification[@]}"
  if [ ! -f "$BACKUP_DIR/counts.txt" ]; then
    printf '    counts.txt is absent (backup predates it); counts were not compared with the source\n'
  fi
  [ "$mismatches" -eq 0 ] ||
    fail "$mismatches verification item(s) do not match the backup; the target is not a faithful restore"
fi

note "restore complete"
