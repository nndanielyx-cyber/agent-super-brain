#!/usr/bin/env bash
# S4 STEP 0-1: init a clean independent PG instance on 5438, enable WAL archiving,
# then create m2s4 database and apply the S3-audited migration foundation (1-4).
# Boundaries: only touches 5438 / /tmp/asb-pg-s4* ; never 5433/5435/5437.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
PGH=127.0.0.1 PGP=5438 PGU=m2_admin
DATA=/tmp/asb-pg-s4
ARCH=/tmp/asb-pg-s4-archive
BASE=/tmp/asb-pg-s4-base
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S4_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID" "$ARCH"

FULL="$EVID/s4-setup.log"
: > "$FULL"
log(){ echo "$@" | tee -a "$FULL"; }

log "=== S4 SETUP META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "PG=$(pg_ctl --version)"

# --- idempotent teardown of S4-owned artifacts only ---
log "=== STEP 0a: teardown prior S4 artifacts (5438 only) ==="
if pg_isready -h "$PGH" -p "$PGP" >/dev/null 2>&1; then
  pg_ctl -D "$DATA" -m immediate stop >>"$FULL" 2>&1
fi
if [ -d "$DATA" ]; then rm -rf "$DATA"; fi
if [ -d "$BASE" ]; then rm -rf "$BASE"; fi
if [ -d "$ARCH" ]; then rm -f "$ARCH"/*; fi
log "teardown done"

# --- initdb with m2_admin as superuser ---
log "=== STEP 0b: initdb + archive config ==="
initdb -D "$DATA" -U "$PGU" -A trust --no-instructions >>"$FULL" 2>&1
cat >> "$DATA/postgresql.conf" <<EOF
listen_addresses = '127.0.0.1'
port = $PGP
wal_level = replica
archive_mode = on
archive_command = 'test ! -f $ARCH/%f && cp %p $ARCH/%f'
archive_timeout = 60
max_wal_senders = 10
EOF
pg_ctl -D "$DATA" -l "$EVID/s4-postgres.log" start >>"$FULL" 2>&1
rc=$?
log "initdb+start rc=$rc"
[ $rc -eq 0 ] || { log "SETUP_RESULT=FAIL"; exit 1; }

log "archive_mode=$(psql -h $PGH -p $PGP -U $PGU -d postgres -tAc 'SHOW archive_mode')"
log "wal_level=$(psql -h $PGH -p $PGP -U $PGU -d postgres -tAc 'SHOW wal_level')"
log "archive_timeout=$(psql -h $PGH -p $PGP -U $PGU -d postgres -tAc 'SHOW archive_timeout')"

# --- create DB + migrate foundation ---
log "=== STEP 1: create m2s4 + migrate up 1-4 ==="
psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE m2s4;" >>"$FULL" 2>&1
[ $? -eq 0 ] || { log "create db FAIL"; log "SETUP_RESULT=FAIL"; exit 1; }

bash "$ROOT/scripts/verify_checksum.sh" > "$EVID/s1-migration-checksum.log" 2>&1
ck=$(grep -c 'OK' "$EVID/s1-migration-checksum.log")
log "migration files OK=$ck"
[ "$ck" = "8" ] || { log "SETUP_RESULT=FAIL"; exit 1; }

migrate -path "$MIG" -database "postgresql://$PGU@${PGH}:${PGP}/m2s4?sslmode=disable" up > "$EVID/s2-migrate-up.log" 2>&1
mrc=$?
cat "$EVID/s2-migrate-up.log" >> "$FULL"
log "migrate up rc=$mrc"
[ $mrc -eq 0 ] || { log "SETUP_RESULT=FAIL"; exit 1; }

fn=$(psql "postgresql://$PGU@${PGH}:${PGP}/m2s4?sslmode=disable" -tAc "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname IN ('create_task_tx','write_task_event','orphan_cleanup_decision')")
log "controlled_functions=$fn"
[ "$fn" = "3" ] || { log "SETUP_RESULT=FAIL"; exit 1; }

log "SETUP_RESULT=PASS"
