#!/usr/bin/env bash
# S5 STEP 0-1: init a clean independent PG instance on 5440, create m2s5 database,
# apply the S3-audited migration foundation (1-4). No WAL archiving (S4 scope).
# Boundaries: only touches 5440 / /tmp/asb-pg-s5* ; never 5433/5435/5436/5437/5438/5439.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
PGH=127.0.0.1 PGP=5440 PGU=m2_admin
DATA=/tmp/asb-pg-s5
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S5_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"

FULL="$EVID/s5-setup.log"
: > "$FULL"
log(){ echo "$@" | tee -a "$FULL"; }

log "=== S5 SETUP META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "PG=$(pg_ctl --version)"
log "EVID=$EVID"

# --- idempotent teardown of S5-owned artifacts only ---
log "=== STEP 0a: teardown prior S5 artifacts (5440 only) ==="
if pg_isready -h "$PGH" -p "$PGP" >/dev/null 2>&1; then
  pg_ctl -D "$DATA" -m immediate stop >>"$FULL" 2>&1
fi
if [ -d "$DATA" ]; then rm -rf "$DATA"; fi
log "teardown done"

# --- initdb with m2_admin as superuser ---
log "=== STEP 0b: initdb ==="
initdb -D "$DATA" -U "$PGU" -A trust --no-instructions >>"$FULL" 2>&1
cat >> "$DATA/postgresql.conf" <<EOF
listen_addresses = '127.0.0.1'
port = $PGP
wal_level = replica
EOF
pg_ctl -D "$DATA" -l "$EVID/s5-postgres.log" start >>"$FULL" 2>&1
rc=$?
log "initdb+start rc=$rc"
[ $rc -eq 0 ] || { log "SETUP_RESULT=FAIL"; exit 1; }
log "wal_level=$(psql -h $PGH -p $PGP -U $PGU -d postgres -tAc 'SHOW wal_level')"

# --- create DB + migrate foundation ---
log "=== STEP 1: create m2s5 + migrate up 1-4 ==="
psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE m2s5;" >>"$FULL" 2>&1
[ $? -eq 0 ] || { log "create db FAIL"; log "SETUP_RESULT=FAIL"; exit 1; }

bash "$ROOT/scripts/verify_checksum.sh" > "$EVID/s5-migration-checksum.log" 2>&1
ck=$(grep -c 'OK' "$EVID/s5-migration-checksum.log")
log "migration files OK=$ck"
[ "$ck" = "8" ] || { log "SETUP_RESULT=FAIL"; exit 1; }

migrate -path "$MIG" -database "postgresql://$PGU@${PGH}:${PGP}/m2s5?sslmode=disable" up > "$EVID/s5-migrate-up.log" 2>&1
mrc=$?
cat "$EVID/s5-migrate-up.log" >> "$FULL"
log "migrate up rc=$mrc"
[ $mrc -eq 0 ] || { log "SETUP_RESULT=FAIL"; exit 1; }

fn=$(psql "postgresql://$PGU@${PGH}:${PGP}/m2s5?sslmode=disable" -tAc "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname IN ('create_task_tx','write_task_event','orphan_cleanup_decision')")
log "controlled_functions=$fn"
[ "$fn" = "3" ] || { log "SETUP_RESULT=FAIL"; exit 1; }

log "SETUP_RESULT=PASS"
