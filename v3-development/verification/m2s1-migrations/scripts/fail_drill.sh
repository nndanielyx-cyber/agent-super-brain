#!/usr/bin/env bash
# H-S1-001-R2 / H-S1-002-R1 failure-injection drills.
#
#   ownership_nocomment : pre-existing m2 schema with NO comment must survive
#                         000001 UP and 000001 DOWN unchanged (R2 regression).
#   ownership_foreign   : pre-existing m2 schema with a foreign comment must
#                         survive 000001 UP and 000001 DOWN unchanged (R1 case).
#   ownership_owned     : a schema ACTUALLY created by 000001 UP gets the marker
#                         and is removed by 000001 DOWN.
#   script              : a forced step failure inside a COPY of run_s1.sh must
#                         produce S1_DRYRUN_RESULT=FAIL and exit 1.
#
# Raw logs are written per scenario into the evidence directory. Nothing here
# touches frozen baselines, roles, or other PG instances.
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
summarize() { echo "$1" | tee -a "$EVID/fail-drill-ownership-summary.log"; }

ownership_nocomment() {
    local db=m2s1_drill_nocomment
    local log="$EVID/fail-drill-ownership-nocomment.log"
    : > "$log"
    {
        echo "=== OWNERSHIP R2 INJECTION 1/3: pre-existing schema WITHOUT comment ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        echo "DATABASE=$db"
        psql_admin "DROP DATABASE IF EXISTS $db"
        psql_admin "CREATE DATABASE $db"
        psql_db "$db" "CREATE SCHEMA m2;"
        local before
        before="$(psql_db "$db" "SELECT coalesce(obj_description('m2'::regnamespace,'pg_namespace'),'(none)')")"
        echo "COMMENT_BEFORE_UP=$before"
        [ "$before" = "(none)" ] || die "pre-existing no-comment state not established"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" up 1
        local after_up
        after_up="$(psql_db "$db" "SELECT coalesce(obj_description('m2'::regnamespace,'pg_namespace'),'(none)')")"
        echo "COMMENT_AFTER_UP=$after_up"
        [ "$after_up" = "(none)" ] || die "000001 UP stamped a pre-existing no-comment schema"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains after_down
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        after_down="$(psql_db "$db" "SELECT coalesce(obj_description('m2'::regnamespace,'pg_namespace'),'(none)')")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        echo "COMMENT_AFTER_DOWN=$after_down"
        [ "$remains" = "1" ] || die "000001 DOWN dropped a pre-existing no-comment schema"
        [ "$after_down" = "(none)" ] || die "000001 DOWN changed comment of pre-existing no-comment schema"
        echo "OWNERSHIP_NOCOMMENT_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership-nocomment drill command failed"
    summarize "OWNERSHIP_NOCOMMENT_DRILL=PASS  log=$log"
}

ownership_foreign() {
    local db=m2s1_drill_foreign
    local log="$EVID/fail-drill-ownership-foreign.log"
    : > "$log"
    {
        echo "=== OWNERSHIP R2 INJECTION 2/3: pre-existing schema WITH foreign comment ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        echo "DATABASE=$db"
        psql_admin "DROP DATABASE IF EXISTS $db"
        psql_admin "CREATE DATABASE $db"
        psql_db "$db" "CREATE SCHEMA m2; COMMENT ON SCHEMA m2 IS 'foreign-owner';"
        local before
        before="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_BEFORE_UP=$before"
        [ "$before" = "foreign-owner" ] || die "pre-existing foreign comment not established"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" up 1
        local after_up
        after_up="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_AFTER_UP=$after_up"
        [ "$after_up" = "foreign-owner" ] || die "000001 UP overwrote a foreign schema comment"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains after_down
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        after_down="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        echo "COMMENT_AFTER_DOWN=$after_down"
        [ "$remains" = "1" ] || die "000001 DOWN dropped a foreign schema"
        [ "$after_down" = "foreign-owner" ] || die "000001 DOWN changed a foreign schema comment"
        echo "OWNERSHIP_FOREIGN_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership-foreign drill command failed"
    summarize "OWNERSHIP_FOREIGN_DRILL=PASS  log=$log"
}

ownership_owned() {
    local db=m2s1_drill_owned
    local log="$EVID/fail-drill-ownership-owned.log"
    : > "$log"
    {
        echo "=== OWNERSHIP R2 INJECTION 3/3: schema CREATED by this migration ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        echo "DATABASE=$db"
        psql_admin "DROP DATABASE IF EXISTS $db"
        psql_admin "CREATE DATABASE $db"
        local before
        before="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        echo "SCHEMA_BEFORE_UP=$before"
        [ "$before" = "0" ] || die "owned drill database is not blank"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" up 1
        local marker
        marker="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_AFTER_UP=$marker"
        [ "$marker" = "m2-s1-migration-owned:000001" ] || die "created schema did not receive ownership marker"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        [ "$remains" = "0" ] || die "000001 DOWN did not remove its own created schema"
        echo "OWNERSHIP_OWNED_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership-owned drill command failed"
    summarize "OWNERSHIP_OWNED_DRILL=PASS  log=$log"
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
        # Run the injected COPY from /tmp so any shell side-effect file lands
        # outside the migration tree; ROOT is resolved from the script path.
        (cd /tmp && S1_EVID_DIR="$inj_evid" bash "$INJ")
        echo "INJECTED_RUN_RC=$?"
    } > "$log" 2>&1
    RC=$(grep '^INJECTED_RUN_RC=' "$log" | tail -1 | cut -d= -f2)
    echo "INJECTED_RUN_RC_REPORTED=$RC" | tee -a "$log"
    [ "$RC" = "1" ] || die "injected failed run did not exit 1 (rc=$RC)"
    grep -q 'S1_DRYRUN_RESULT=FAIL' "$log" || die "injected failed run did not print S1_DRYRUN_RESULT=FAIL"
    echo "SCRIPT_CLOSURE_DRILL=PASS" | tee -a "$log"
}

ownership_all() {
    : > "$EVID/fail-drill-ownership-summary.log"
    ownership_nocomment
    ownership_foreign
    ownership_owned
}

case "${1:-all}" in
    ownership) ownership_all ;;
    ownership_nocomment) ownership_nocomment ;;
    ownership_foreign) ownership_foreign ;;
    ownership_owned) ownership_owned ;;
    script) script_closure ;;
    all) ownership_all; script_closure ;;
    *) die "usage: $0 {ownership|ownership_nocomment|ownership_foreign|ownership_owned|script|all}" ;;
esac
