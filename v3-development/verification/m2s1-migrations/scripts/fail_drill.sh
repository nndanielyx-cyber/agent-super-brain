#!/usr/bin/env bash
# H-S1-001-R1 / H-S1-002-R1 failure-injection drills.
#
#   ownership : pre-existing m2 schema with a foreign comment must survive
#               000001 UP and 000001 DOWN unchanged (rollback ownership).
#   script    : a forced step failure inside a COPY of run_s1.sh must produce
#               S1_DRYRUN_RESULT=FAIL and exit 1 (verification failure closure).
#
# Both drills write their raw logs into the evidence directory. Nothing here
# is allowed to touch the frozen baselines, roles, or other PG instances.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S1_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
PGH=127.0.0.1
PGP=5436
PGU=m2_admin
DBURL_BASE="postgresql://${PGU}@${PGH}:${PGP}"

die() { echo "FAIL_DRILL_FAIL: $1" >&2; exit 1; }
psql_admin() { psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=1 -tAc "$@"; }
psql_db() { psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$1" -v ON_ERROR_STOP=1 -tAc "$2"; }

ownership() {
    local db=m2s1_ownerdrill
    local log="$EVID/fail-drill-ownership.log"
    : > "$log"
    {
        echo "=== OWNERSHIP INJECTION: pre-existing schema must not be dropped ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        psql_admin "DROP DATABASE IF EXISTS $db"
        psql_admin "CREATE DATABASE $db"
        psql_db "$db" "CREATE SCHEMA m2; COMMENT ON SCHEMA m2 IS 'foreign-owner';"
        local before
        before="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_BEFORE_UP=$before"
        [ "$before" = "foreign-owner" ] || die "pre-existing comment not established"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" up 1
        local after_up
        after_up="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_AFTER_UP=$after_up"
        [ "$after_up" = "foreign-owner" ] || die "000001 UP overwrote a foreign schema comment"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        [ "$remains" = "1" ] || die "000001 DOWN dropped a foreign schema"
        echo "OWNERSHIP_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership drill command failed"
}

script_closure() {
    local log="$EVID/fail-drill-script.log"
    local inj_evid=/tmp/s1-fail-drill-evidence
    INJ="$ROOT/scripts/.run_s1_inject.sh"
    : > "$log"
    trap 'rm -f "${INJ:-}"' EXIT
    sed 's|^migrate -path "\$MIG" -database "\$DBURL" up 2>&1|false -path "$MIG" -database "$DBURL" 2>&1|' \
        "$ROOT/scripts/run_s1.sh" > "$INJ"
    chmod +x "$INJ"
    grep -q '^false -path' "$INJ" || die "failed to inject a step failure into the copy"
    {
        echo "=== SCRIPT CLOSURE INJECTION: forced up failure must exit 1 ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        echo "INJECTED_COPY=$INJ"
        rm -rf "$inj_evid"
        S1_EVID_DIR="$inj_evid" bash "$INJ"
        echo "INJECTED_RUN_RC=$?"
    } > "$log" 2>&1
    RC=$(grep '^INJECTED_RUN_RC=' "$log" | tail -1 | cut -d= -f2)
    echo "INJECTED_RUN_RC_REPORTED=$RC" | tee -a "$log"
    [ "$RC" = "1" ] || die "injected failed run did not exit 1 (rc=$RC)"
    grep -q 'S1_DRYRUN_RESULT=FAIL' "$log" || die "injected failed run did not print S1_DRYRUN_RESULT=FAIL"
    echo "SCRIPT_CLOSURE_DRILL=PASS" | tee -a "$log"
}

case "${1:-all}" in
    ownership) ownership ;;
    script) script_closure ;;
    all) ownership; script_closure ;;
    *) die "usage: $0 {ownership|script|all}" ;;
esac
