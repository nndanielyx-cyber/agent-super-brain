#!/usr/bin/env bash
# H-S1-001-R3/R4 / H-S1-002-R1 failure-injection drills.
#
#   ownership_nocomment       : pre-existing schema WITHOUT comment survives.
#   ownership_foreign         : pre-existing schema WITH foreign comment survives.
#   ownership_marker_collision: pre-existing schema whose comment EQUALS the
#                               ownership marker must still survive (R3).
#   ownership_owned           : a schema ACTUALLY created by UP is recorded in
#                               the ledger and removed by DOWN (R3/R4).
#   ownership_ledger_collision: pre-existing EMPTY ledger table makes UP fail
#                               closed and survives UP/DOWN unchanged (R4).
#   script                    : forced step failure in a COPY of run_s1.sh must
#                               produce S1_DRYRUN_RESULT=FAIL and exit 1.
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
ledger_table_exists() { psql_db "$1" "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name='m2s1_owned_objects'"; }
ledger_record_count() {
    [ "$(ledger_table_exists "$1")" = "1" ] || { echo 0; return; }
    psql_db "$1" "SELECT count(*) FROM public.m2s1_owned_objects"
}
summarize() { echo "$1" | tee -a "$EVID/fail-drill-ownership-summary.log"; }

ownership_nocomment() {
    local db=m2s1_drill_nocomment
    local log="$EVID/fail-drill-ownership-nocomment.log"
    : > "$log"
    {
        echo "=== OWNERSHIP R3/R4 INJECTION 1/5: pre-existing schema WITHOUT comment ==="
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
        echo "LEDGER_RECORDS_AFTER_UP=$(ledger_record_count "$db")"
        [ "$(ledger_record_count "$db")" = "0" ] || die "000001 UP claimed a pre-existing no-comment schema in ledger"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains after_down
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        after_down="$(psql_db "$db" "SELECT coalesce(obj_description('m2'::regnamespace,'pg_namespace'),'(none)')")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        echo "COMMENT_AFTER_DOWN=$after_down"
        echo "LEDGER_RECORDS_AFTER_DOWN=$(ledger_record_count "$db")"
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
        echo "=== OWNERSHIP R3/R4 INJECTION 2/5: pre-existing schema WITH foreign comment ==="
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
        echo "LEDGER_RECORDS_AFTER_UP=$(ledger_record_count "$db")"
        [ "$(ledger_record_count "$db")" = "0" ] || die "000001 UP claimed a foreign schema in ledger"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains after_down
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        after_down="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        echo "COMMENT_AFTER_DOWN=$after_down"
        echo "LEDGER_RECORDS_AFTER_DOWN=$(ledger_record_count "$db")"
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
        echo "=== OWNERSHIP R3/R4 INJECTION 4/5: schema CREATED by this migration ==="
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
        echo "LEDGER_RECORDS_AFTER_UP=$(ledger_record_count "$db")"
        [ "$(ledger_record_count "$db")" = "2" ] || die "created schema/ledger were not both recorded (version 0 + 1 expected)"
        local oid_match ledger_proof
        oid_match="$(psql_db "$db" "SELECT count(*) FROM public.m2s1_owned_objects WHERE version=1 AND object_kind='schema' AND object_oid='m2'::regnamespace::oid")"
        echo "LEDGER_OID_MATCHES=$oid_match"
        [ "$oid_match" = "1" ] || die "ledger OID does not match the created schema"
        ledger_proof="$(psql_db "$db" "SELECT count(*) FROM public.m2s1_owned_objects l WHERE l.version=0 AND l.object_kind='ledger' AND l.object_oid='public.m2s1_owned_objects'::regclass::oid AND 'm2-s1-ledger-owned:000001:' || l.marker=obj_description('public.m2s1_owned_objects'::regclass,'pg_class')")"
        echo "LEDGER_CREATION_PROOF=$ledger_proof"
        [ "$ledger_proof" = "1" ] || die "ledger creation proof not bound by OID and nonce"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        echo "LEDGER_TABLE_AFTER_DOWN=$(ledger_table_exists "$db")"
        [ "$remains" = "0" ] || die "000001 DOWN did not remove its own created schema"
        [ "$(ledger_table_exists "$db")" = "0" ] || die "000001 DOWN left the ownership ledger behind"
        echo "OWNERSHIP_OWNED_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership-owned drill command failed"
    summarize "OWNERSHIP_OWNED_DRILL=PASS  log=$log"
}

ownership_marker_collision() {
    local db=m2s1_drill_collision
    local log="$EVID/fail-drill-ownership-marker-collision.log"
    : > "$log"
    {
        echo "=== OWNERSHIP R3/R4 INJECTION 3/5: pre-existing schema WITH IDENTICAL marker comment ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        echo "DATABASE=$db"
        psql_admin "DROP DATABASE IF EXISTS $db"
        psql_admin "CREATE DATABASE $db"
        psql_db "$db" "CREATE SCHEMA m2; COMMENT ON SCHEMA m2 IS 'm2-s1-migration-owned:000001';"
        local before
        before="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_BEFORE_UP=$before"
        [ "$before" = "m2-s1-migration-owned:000001" ] || die "marker collision setup failed"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" up 1
        local after_up
        after_up="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "COMMENT_AFTER_UP=$after_up"
        [ "$after_up" = "m2-s1-migration-owned:000001" ] || die "UP changed the colliding schema comment"
        echo "LEDGER_RECORDS_AFTER_UP=$(ledger_record_count "$db")"
        [ "$(ledger_record_count "$db")" = "0" ] || die "UP wrongly claimed a pre-existing schema with identical marker"
        migrate -path "$MIG" -database "$DBURL_BASE/$db?sslmode=disable" down 1
        local remains after_down
        remains="$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"
        after_down="$(psql_db "$db" "SELECT obj_description('m2'::regnamespace,'pg_namespace')")"
        echo "SCHEMA_REMAINS_AFTER_DOWN=$remains"
        echo "COMMENT_AFTER_DOWN=$after_down"
        echo "LEDGER_RECORDS_AFTER_DOWN=$(ledger_record_count "$db")"
        [ "$remains" = "1" ] || die "DOWN deleted a historical schema whose comment matched the marker"
        [ "$after_down" = "m2-s1-migration-owned:000001" ] || die "DOWN changed the colliding schema comment"
        echo "OWNERSHIP_MARKER_COLLISION_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership-marker-collision drill command failed"
    summarize "OWNERSHIP_MARKER_COLLISION_DRILL=PASS  log=$log"
}

ownership_ledger_collision() {
    local db=m2s1_drill_ledger_collision
    local log="$EVID/fail-drill-ownership-ledger-collision.log"
    : > "$log"
    {
        echo "=== OWNERSHIP R4 INJECTION 5/5: pre-existing EMPTY ledger table ==="
        echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
        echo "DATABASE=$db"
        psql_admin "DROP DATABASE IF EXISTS $db"
        psql_admin "CREATE DATABASE $db"
        psql_db "$db" "CREATE TABLE public.m2s1_owned_objects (version integer PRIMARY KEY, object_kind text NOT NULL, object_oid oid NOT NULL, marker text, created_at timestamptz NOT NULL DEFAULT now());"
        local struct_before rows_before
        struct_before="$(psql_db "$db" "SELECT string_agg(column_name||':'||data_type||':'||is_nullable, ',' ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' AND table_name='m2s1_owned_objects'")"
        rows_before="$(psql_db "$db" "SELECT count(*) FROM public.m2s1_owned_objects")"
        echo "LEDGER_STRUCT_BEFORE=$struct_before"
        echo "LEDGER_ROWS_BEFORE=$rows_before"
        [ "$rows_before" = "0" ] || die "pre-existing ledger table is not empty"

        local up_out up_rc
        up_out="$(psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$db" -v ON_ERROR_STOP=1 -f "$MIG/000001_create_schema.up.sql" 2>&1)"
        up_rc=$?
        echo "$up_out"
        echo "UP_SQL_RC=$up_rc"
        [ "$up_rc" -ne 0 ] || die "UP adopted a pre-existing ledger table instead of failing closed"
        echo "$up_out" | grep -q 'H-S1-001-R4' || die "UP failure did not identify H-S1-001-R4"
        echo "SCHEMA_AFTER_UP=$(psql_db "$db" "SELECT count(*) FROM pg_namespace WHERE nspname='m2'")"

        local down_out down_rc
        down_out="$(psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$db" -v ON_ERROR_STOP=1 -f "$MIG/000001_create_schema.down.sql" 2>&1)"
        down_rc=$?
        echo "$down_out"
        echo "DOWN_SQL_RC=$down_rc"
        [ "$down_rc" -eq 0 ] || die "DOWN failed on a pre-existing ledger table"

        local table_after struct_after rows_after
        table_after="$(ledger_table_exists "$db")"
        struct_after="$(psql_db "$db" "SELECT string_agg(column_name||':'||data_type||':'||is_nullable, ',' ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' AND table_name='m2s1_owned_objects'")"
        rows_after="$(psql_db "$db" "SELECT count(*) FROM public.m2s1_owned_objects")"
        echo "LEDGER_TABLE_AFTER_UPDOWN=$table_after"
        echo "LEDGER_STRUCT_AFTER=$struct_after"
        echo "LEDGER_ROWS_AFTER=$rows_after"
        [ "$table_after" = "1" ] || die "DOWN dropped a pre-existing ledger table"
        [ "$struct_after" = "$struct_before" ] || die "pre-existing ledger structure changed"
        [ "$rows_after" = "0" ] || die "pre-existing ledger contents changed"
        echo "OWNERSHIP_LEDGER_COLLISION_DRILL=PASS"
    } 2>&1 | tee -a "$log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "ownership-ledger-collision drill command failed"
    summarize "OWNERSHIP_LEDGER_COLLISION_DRILL=PASS  log=$log"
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
    ownership_marker_collision
    ownership_owned
    ownership_ledger_collision
}

case "${1:-all}" in
    ownership) ownership_all ;;
    ownership_nocomment) ownership_nocomment ;;
    ownership_foreign) ownership_foreign ;;
    ownership_marker_collision) ownership_marker_collision ;;
    ownership_owned) ownership_owned ;;
    ownership_ledger_collision) ownership_ledger_collision ;;
    script) script_closure ;;
    all) ownership_all; script_closure ;;
    *) die "usage: $0 {ownership|ownership_nocomment|ownership_foreign|ownership_marker_collision|ownership_owned|ownership_ledger_collision|script|all}" ;;
esac
