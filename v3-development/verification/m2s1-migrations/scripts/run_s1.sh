#!/usr/bin/env bash
# M2.1 S1 dry-run: full migration lifecycle on a fresh EMPTY local database.
# Executes: digest gate -> up -> repeat(no-op) -> tamper block -> stepwise down -> up restore.
#
# H-S1-002-R1: every step now has a real failure closure. Any failed command,
# failed DB assertion, unexpected diff or tamper-drill miss prints
# S1_DRYRUN_RESULT=FAIL and exits 1. Only a fully verified run prints PASS.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S1_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
DBURL="postgresql://m2_admin@127.0.0.1:5436/m2s1?sslmode=disable"

fail() {
    echo "S1_STEP_FAIL: $1" >&2
    echo "S1_DRYRUN_RESULT=FAIL" >&2
    exit 1
}

PSQL() { psql -h 127.0.0.1 -p 5436 -U m2_admin -d m2s1 -v ON_ERROR_STOP=1 -tAc "$@"; }

# Explicit DB assertion: used at every stage where an expected state is known.
# A query error is a failure, never silently treated as "(none)".
assert_db() {
    label="$1"
    expected="$2"
    sql="$3"
    actual="$(PSQL "$sql" 2>&1)" || fail "db query error at $label: $actual"
    [ "$actual" = "$expected" ] || fail "db assertion $label: expected=[$expected] actual=[$actual]"
    echo "DB_ASSERT $label=$actual OK"
}

echo "=== S1 RUN META ===" | tee "$EVID/00-migrate-version.txt"
echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')" | tee -a "$EVID/00-migrate-version.txt"
echo "MIGRATE_BIN=$(command -v migrate)" | tee -a "$EVID/00-migrate-version.txt"
echo "MIGRATE_VERSION=$(migrate -version 2>&1)" | tee -a "$EVID/00-migrate-version.txt"
echo "PSQL_VERSION=$(psql --version)" | tee -a "$EVID/00-migrate-version.txt"
echo "DATABASE_URL=$DBURL" | tee -a "$EVID/00-migrate-version.txt"
echo "MIGRATION_DIR=$MIG" | tee -a "$EVID/00-migrate-version.txt"
echo "EVIDENCE_DIR=$EVID" | tee -a "$EVID/00-migrate-version.txt"
echo "RUN_S1_SHA=$(shasum -a 256 "$0" | awk '{print $1}')" | tee -a "$EVID/00-migrate-version.txt"

inventory() {
    tag="$1"
    {
        echo "-- schema_migrations (version dirty) --"
        PSQL "SELECT version::text || ' dirty=' || dirty FROM schema_migrations ORDER BY version" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        echo "-- schema ownership marker --"
        PSQL "SELECT coalesce(obj_description('m2'::regnamespace,'pg_namespace'),'(none)')" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        echo "-- tables --"
        PSQL "SELECT tablename FROM pg_tables WHERE schemaname='m2' ORDER BY 1" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        echo "-- functions --"
        PSQL "SELECT p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')' FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' ORDER BY 1" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        echo "-- indexes --"
        PSQL "SELECT indexname FROM pg_indexes WHERE schemaname='m2' ORDER BY 1" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        echo "-- rules --"
        PSQL "SELECT rulename FROM pg_rules WHERE schemaname='m2' ORDER BY 1" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        echo "-- row counts --"
        PSQL "SELECT 'task_record=' || count(*) FROM m2.task_record" 2>&1 || echo "(PSQL_UNAVAILABLE)"
        PSQL "SELECT 'event_record=' || count(*) FROM m2.event_record" 2>&1 || echo "(PSQL_UNAVAILABLE)"
    } > "$EVID/$tag.txt" 2>&1
    echo "INVENTORY_WRITTEN=$tag.txt"
}

echo
echo "=== STEP 1: digest gate BEFORE migrate up ==="
bash "$ROOT/scripts/verify_checksum.sh" 2>&1 | tee "$EVID/01-checksum-before-up.log"
RC=${PIPESTATUS[0]}
echo "STEP1_RC=$RC"
[ "$RC" -eq 0 ] || fail "digest gate failed before up (rc=$RC)"

echo
echo "=== STEP 2: object inventory BEFORE migration ==="
inventory "02-objects-before"

echo
echo "=== STEP 3: migrate up (all versions) ==="
migrate -path "$MIG" -database "$DBURL" up 2>&1 | tee "$EVID/03-migrate-up.log"
RC=${PIPESTATUS[0]}
echo "STEP3_RC=$RC"
[ "$RC" -eq 0 ] || fail "migrate up failed (rc=$RC)"

echo
echo "=== STEP 4: object inventory AFTER migration + ownership/state assertions ==="
inventory "04-objects-after-up"
assert_db "after_up_version"  "3 dirty=false" "SELECT version::text || ' dirty=' || dirty FROM schema_migrations"
assert_db "after_up_tables"   "8" "SELECT count(*) FROM pg_tables WHERE schemaname='m2'"
assert_db "after_up_functions" "3" "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2'"
assert_db "after_up_owner_marker" "m2-s1-migration-owned:000001" "SELECT obj_description('m2'::regnamespace,'pg_namespace')"

echo
echo "=== STEP 5: repeat migrate up (expected NO-OP) ==="
migrate -path "$MIG" -database "$DBURL" up 2>&1 | tee "$EVID/05-repeat-up.log"
RC=${PIPESTATUS[0]}
echo "STEP5_RC=$RC (0 = no-op success; no custom engine built to force nonzero)"
[ "$RC" -eq 0 ] || fail "repeat migrate up failed (rc=$RC)"
inventory "05-objects-after-repeat-up"
diff "$EVID/04-objects-after-up.txt" "$EVID/05-objects-after-repeat-up.txt" > "$EVID/05-repeat-state-diff.txt" 2>&1
REPEAT_DIFF_LINES=$(wc -l < "$EVID/05-repeat-state-diff.txt" | tr -d ' ')
echo "REPEAT_DIFF_LINES=$REPEAT_DIFF_LINES (0 = version/schema unchanged)"
[ "$REPEAT_DIFF_LINES" -eq 0 ] || fail "repeat up changed version/objects (diff lines=$REPEAT_DIFF_LINES)"

echo
echo "=== STEP 6: SHA-256 tamper -> must BLOCK (real file, trap-restored) ==="
BAK=/tmp/m2s1-000002-up.s1bak
cp "$MIG/000002_create_tables.up.sql" "$BAK" || fail "cannot back up migration file"
trap 'cp "$BAK" "$MIG/000002_create_tables.up.sql" 2>/dev/null; rm -f "$BAK"' EXIT
printf '\n-- TAMPER DRILL (must be rejected)\n' >> "$MIG/000002_create_tables.up.sql"
bash "$ROOT/scripts/verify_checksum.sh" 2>&1 | tee "$EVID/06-tamper-drill-detect.log"
RC=${PIPESTATUS[0]}
echo "STEP6_RC=$RC (1 expected: digest mismatch blocks execution)"
cp "$BAK" "$MIG/000002_create_tables.up.sql"
echo "--- digest gate AFTER restore ---"
bash "$ROOT/scripts/verify_checksum.sh" 2>&1 | tee "$EVID/06-checksum-after-restore.log"
RC2=${PIPESTATUS[0]}
echo "STEP6_RESTORE_RC=$RC2 (0 expected)"
if [ "$RC" -eq 1 ] && [ "$RC2" -eq 0 ]; then
    echo "TAMPER_DRILL=PASS"
else
    fail "tamper drill did not close the loop (tamper_rc=$RC restore_rc=$RC2)"
fi

echo
echo "=== STEP 7: stepwise down (one version per command, RESTRICT/no CASCADE) ==="
for V in 3 2 1; do
    echo "--- down 1 (from version $V) ---" | tee -a "$EVID/07-migrate-down.log"
    migrate -path "$MIG" -database "$DBURL" down 1 2>&1 | tee -a "$EVID/07-migrate-down.log"
    RC=${PIPESTATUS[0]}
    echo "DOWN_FROM_$V RC=$RC" | tee -a "$EVID/07-migrate-down.log"
    [ "$RC" -eq 0 ] || fail "down from version $V failed (rc=$RC)"
    inventory "07-objects-after-down-from-$V"
    case "$V" in
        3) assert_db "down_from_3_version" "2 dirty=false" "SELECT version::text || ' dirty=' || dirty FROM schema_migrations"
           assert_db "down_from_3_functions" "0" "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2'" ;;
        2) assert_db "down_from_2_version" "1 dirty=false" "SELECT version::text || ' dirty=' || dirty FROM schema_migrations"
           assert_db "down_from_2_tables" "0" "SELECT count(*) FROM pg_tables WHERE schemaname='m2'" ;;
        1) assert_db "down_from_1_versions" "0" "SELECT count(*) FROM schema_migrations"
           assert_db "down_from_1_schema" "0" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'" ;;
    esac
done

echo
echo "=== STEP 8: final up restore ==="
migrate -path "$MIG" -database "$DBURL" up 2>&1 | tee "$EVID/08-final-up.log"
RC=${PIPESTATUS[0]}
echo "STEP8_RC=$RC"
[ "$RC" -eq 0 ] || fail "final up failed (rc=$RC)"
inventory "08-objects-final"
assert_db "final_version"   "3 dirty=false" "SELECT version::text || ' dirty=' || dirty FROM schema_migrations"
assert_db "final_tables"    "8" "SELECT count(*) FROM pg_tables WHERE schemaname='m2'"
assert_db "final_functions" "3" "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2'"
assert_db "final_rules"     "2" "SELECT count(*) FROM pg_rules WHERE schemaname='m2'"

echo
echo "=== STEP 9: before/final object diff ==="
diff "$EVID/02-objects-before.txt" "$EVID/08-objects-final.txt" > "$EVID/09-before-final-diff.txt" 2>&1
DIFF_RC=$?
echo "DIFF_RC=$DIFF_RC (1 expected: blank -> migrated)"
[ "$DIFF_RC" -eq 1 ] || fail "before/final inventories identical; migration had no observable effect"
grep -q '3 dirty=false' "$EVID/09-before-final-diff.txt" || fail "final diff missing version 3"

echo
echo "S1_DRYRUN_RESULT=PASS"
echo "S1_DRYRUN_COMPLETE"
