#!/usr/bin/env bash
# M2.1 S1 dry-run: full migration lifecycle on a fresh EMPTY local database.
# Executes: digest gate -> up -> repeat(no-op) -> tamper block -> stepwise down -> up restore.
# Captures per-step logs and object inventories as stage-gate evidence.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="$ROOT/evidence"
mkdir -p "$EVID"
DBURL="postgresql://m2_admin@127.0.0.1:5436/m2s1?sslmode=disable"

PSQL() { psql -h 127.0.0.1 -p 5436 -U m2_admin -d m2s1 -v ON_ERROR_STOP=1 -tAc "$@"; }

echo "=== S1 RUN META ===" | tee "$EVID/00-migrate-version.txt"
echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')" | tee -a "$EVID/00-migrate-version.txt"
echo "MIGRATE_BIN=$(command -v migrate)" | tee -a "$EVID/00-migrate-version.txt"
echo "MIGRATE_VERSION=$(migrate -version 2>&1)" | tee -a "$EVID/00-migrate-version.txt"
echo "PSQL_VERSION=$(psql --version)" | tee -a "$EVID/00-migrate-version.txt"
echo "DATABASE_URL=$DBURL" | tee -a "$EVID/00-migrate-version.txt"
echo "MIGRATION_DIR=$MIG" | tee -a "$EVID/00-migrate-version.txt"

inventory() {
    tag="$1"
    {
        echo "-- schema_migrations (version dirty) --"
        PSQL "SELECT version::text || ' dirty=' || dirty FROM schema_migrations ORDER BY version" 2>&1 || echo "(none)"
        echo "-- tables --"
        PSQL "SELECT tablename FROM pg_tables WHERE schemaname='m2' ORDER BY 1" 2>&1 || echo "(none)"
        echo "-- functions --"
        PSQL "SELECT p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')' FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' ORDER BY 1" 2>&1 || echo "(none)"
        echo "-- indexes --"
        PSQL "SELECT indexname FROM pg_indexes WHERE schemaname='m2' ORDER BY 1" 2>&1 || echo "(none)"
        echo "-- rules --"
        PSQL "SELECT rulename FROM pg_rules WHERE schemaname='m2' ORDER BY 1" 2>&1 || echo "(none)"
        echo "-- row counts --"
        PSQL "SELECT 'task_record=' || count(*) FROM m2.task_record" 2>&1 || echo "(no task_record)"
        PSQL "SELECT 'event_record=' || count(*) FROM m2.event_record" 2>&1 || echo "(no event_record)"
    } > "$EVID/$tag.txt" 2>&1
    echo "INVENTORY_WRITTEN=$tag.txt"
}

echo
echo "=== STEP 1: digest gate BEFORE migrate up ==="
bash "$ROOT/scripts/verify_checksum.sh" 2>&1 | tee "$EVID/01-checksum-before-up.log"
RC=${PIPESTATUS[0]}
echo "STEP1_RC=$RC"
[ "$RC" -eq 0 ] || { echo "ABORT: digest gate failed before up"; exit 1; }

echo
echo "=== STEP 2: object inventory BEFORE migration ==="
inventory "02-objects-before"

echo
echo "=== STEP 3: migrate up (all versions) ==="
migrate -path "$MIG" -database "$DBURL" up 2>&1 | tee "$EVID/03-migrate-up.log"
RC=${PIPESTATUS[0]}
echo "STEP3_RC=$RC"
[ "$RC" -eq 0 ] || { echo "ABORT: migrate up failed"; exit 1; }

echo
echo "=== STEP 4: object inventory AFTER migration ==="
inventory "04-objects-after-up"

echo
echo "=== STEP 5: repeat migrate up (expected NO-OP, not an error) ==="
migrate -path "$MIG" -database "$DBURL" up 2>&1 | tee "$EVID/05-repeat-up.log"
RC=${PIPESTATUS[0]}
echo "STEP5_RC=$RC (0 = no-op success; no custom engine built to force nonzero)"
inventory "05-objects-after-repeat-up"
diff "$EVID/04-objects-after-up.txt" "$EVID/05-objects-after-repeat-up.txt" > "$EVID/05-repeat-state-diff.txt" 2>&1
echo "REPEAT_DIFF_LINES=$(wc -l < "$EVID/05-repeat-state-diff.txt" | tr -d ' ') (0 = version/schema unchanged)"

echo
echo "=== STEP 6: SHA-256 tamper -> must BLOCK (real file, trap-restored) ==="
BAK=/tmp/m2s1-000002-up.s1bak
cp "$MIG/000002_create_tables.up.sql" "$BAK"
trap 'cp "$BAK" "$MIG/000002_create_tables.up.sql" 2>/dev/null; rm -f "$BAK"' EXIT
printf '\n-- TAMPER DRILL (must be rejected)\n' >> "$MIG/000002_create_tables.up.sql"
bash "$ROOT/scripts/verify_checksum.sh" 2>&1 | tee "$EVID/06-tamper-drill-detect.log"
RC=${PIPESTATUS[0]}
echo "STEP6_RC=$RC (nonzero expected: digest mismatch blocks execution)"
cp "$BAK" "$MIG/000002_create_tables.up.sql"
echo "--- digest gate AFTER restore ---"
bash "$ROOT/scripts/verify_checksum.sh" 2>&1 | tee "$EVID/06-checksum-after-restore.log"
RC2=${PIPESTATUS[0]}
echo "STEP6_RESTORE_RC=$RC2 (0 expected)"
if [ "$RC" -eq 1 ] && [ "$RC2" -eq 0 ]; then echo "TAMPER_DRILL=PASS"; else echo "TAMPER_DRILL=FAIL"; fi

echo
echo "=== STEP 7: stepwise down (one version per command, RESTRICT/no CASCADE) ==="
for V in 3 2 1; do
    echo "--- down 1 (from version $V) ---" | tee -a "$EVID/07-migrate-down.log"
    migrate -path "$MIG" -database "$DBURL" down 1 2>&1 | tee -a "$EVID/07-migrate-down.log"
    RC=${PIPESTATUS[0]}
    echo "DOWN_FROM_$V RC=$RC" | tee -a "$EVID/07-migrate-down.log"
    inventory "07-objects-after-down-from-$V"
done

echo
echo "=== STEP 8: final up restore (leave DB in migrated state for review) ==="
migrate -path "$MIG" -database "$DBURL" up 2>&1 | tee "$EVID/08-final-up.log"
RC=${PIPESTATUS[0]}
echo "STEP8_RC=$RC"
inventory "08-objects-final"

echo
echo "=== STEP 9: before/final object diff ==="
diff "$EVID/02-objects-before.txt" "$EVID/08-objects-final.txt" > "$EVID/09-before-final-diff.txt" 2>&1
echo "DIFF_WRITTEN=09-before-final-diff.txt (expected: schema_migrations 0->3 plus 8 tables/3 functions/2 indexes/2 rules)"
echo
echo "S1_DRYRUN_COMPLETE"
