#!/usr/bin/env bash
# Restore a cryptoscope backup created by scripts/backup.sh.
#
# Restoring is destructive: PostgreSQL is restored with --clean, ClickHouse
# tables are truncated in replace mode, and MongoDB is restored with --drop.
# It therefore requires an explicit RESTORE_CONFIRM=yes and should target a
# scratch stack first (see docs/runbooks/backup-restore.md).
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
#   PG_CONTAINER     optional container with pg_restore
#   COMPOSE          default "docker compose"
#   DRY_RUN          1 prints the commands without running them

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-}"
RESTORE_CONFIRM="${RESTORE_CONFIRM:-}"
RESTORE_MODE="${RESTORE_MODE:-replace}"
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

[ -n "$BACKUP_DIR" ] || fail "BACKUP_DIR is required"
[ "$RESTORE_CONFIRM" = "yes" ] || fail "Refusing to restore without RESTORE_CONFIRM=yes"
[ -d "$BACKUP_DIR" ] || fail "backup directory not found: $BACKUP_DIR"
[ -n "$POSTGRES_DSN" ] || fail "POSTGRES_DSN is required"
[ -n "$MONGO_URI" ] || fail "MONGO_URI is required"

case "$RESTORE_MODE" in
  replace | append) ;;
  *) fail "RESTORE_MODE must be replace or append" ;;
esac

note "restoring from $BACKUP_DIR (mode: $RESTORE_MODE)"

if [ -f "$BACKUP_DIR/postgres.dump" ]; then
  note "PostgreSQL"
  if [ -n "${PG_CONTAINER:-}" ]; then
    run_shell "docker exec -i '$PG_CONTAINER' pg_restore --clean --if-exists --no-owner -d \"\$POSTGRES_DSN\" < '$BACKUP_DIR/postgres.dump'"
  else
    if [ "$DRY_RUN" != "1" ]; then
      command -v pg_restore >/dev/null 2>&1 || fail "pg_restore not found; install the PostgreSQL client or set PG_CONTAINER"
    fi
    run_shell "pg_restore --clean --if-exists --no-owner -d \"\$POSTGRES_DSN\" '$BACKUP_DIR/postgres.dump'"
  fi
else
  note "no postgres.dump; skipping PostgreSQL"
fi

for table in candles large_prints; do
  file="$BACKUP_DIR/clickhouse-$table.native"
  [ -f "$file" ] || continue
  note "ClickHouse $table"
  if [ "$RESTORE_MODE" = "replace" ]; then
    run_shell "$COMPOSE exec -T clickhouse clickhouse-client --user \"\$CLICKHOUSE_USER\" --password \"\$CLICKHOUSE_PASSWORD\" --database \"\$CLICKHOUSE_DB\" --query \"TRUNCATE TABLE $table\""
  fi
  run_shell "$COMPOSE exec -T clickhouse clickhouse-client --user \"\$CLICKHOUSE_USER\" --password \"\$CLICKHOUSE_PASSWORD\" --database \"\$CLICKHOUSE_DB\" --query \"INSERT INTO $table FORMAT Native\" < '$file'"
done

if [ -f "$BACKUP_DIR/mongo-$MONGO_DB.archive.gz" ]; then
  note "MongoDB"
  run_shell "$COMPOSE exec -T mongo mongorestore --archive --gzip --drop --uri \"\$MONGO_URI\" < '$BACKUP_DIR/mongo-$MONGO_DB.archive.gz'"
else
  note "no MongoDB archive; skipping"
fi

note "Kafka and Redis are not restored automatically"
printf '    Recreate topics from %s/kafka-topic-configs.txt if the cluster is new.\n' "$BACKUP_DIR"
printf '    Redis rate-limit and dedupe keys are rebuildable and intentionally skipped.\n'

note "verify the restore (counts should match the source environment)"
if [ "$DRY_RUN" != "1" ]; then
  bash -c "psql \"\$POSTGRES_DSN\" -tAc 'SELECT count(*) FROM alert_rules'" || true
  $COMPOSE exec -T clickhouse clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
    --database "$CLICKHOUSE_DB" --query "SELECT count() FROM candles" || true
fi

note "restore complete"
