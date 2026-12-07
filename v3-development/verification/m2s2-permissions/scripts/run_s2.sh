#!/usr/bin/env bash
# M2.1 S2 full drill on a clean database: permission & data-isolation verification.
# Covers plan 3.4 isolation items 1-9 + migration integrity + rollback.
# Every failing step sets S2_DRYRUN_RESULT=FAIL and exits 1. RUN_RC is written by caller.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S2_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
PGH=127.0.0.1 PGP=5436
DB=m2s2
DBURL="postgresql://m2_admin@${PGH}:${PGP}/${DB}?sslmode=disable"
RESULT=PASS
FAILS=0

log() { echo "$@" | tee -a "$FULL"; }
step() { log ""; log "=== $* ==="; }
check() { # check <desc> <cond-expr-evaluable>
    local desc="$1" cond="$2"
    if eval "$cond" >/dev/null 2>&1; then log "  PASS: $desc";
    else log "  FAIL: $desc"; FAILS=$((FAILS+1)); RESULT=FAIL; fi
}
# Run SQL as a role; capture rc + output into named vars via files (no PIPESTATUS trap).
psql_role() { # psql_role <role> <sql> <outfile> -> echoes rc
    local role="$1" sql="$2" out="$3"
    psql -h "$PGH" -p "$PGP" -U "$role" -d "$DB" -v ON_ERROR_STOP=1 -tAc "$sql" > "$out" 2>&1
    echo $?
}
psql_admin() { psql -h "$PGH" -p "$PGP" -U m2_admin -d "$DB" -tAc "$1" 2>/dev/null; }

FULL="$EVID/S2-RUN-FULL.log"
: > "$FULL"
log "=== S2 RUN META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "MIGRATE_VERSION=$(migrate -version 2>&1)"
log "PSQL_VERSION=$(psql --version)"
log "DATABASE_URL=$DBURL"
log "MIGRATION_DIR=$MIG"
log "EVIDENCE_DIR=$EVID"

step "STEP 0: rebuild clean database $DB and cluster-level roles"
# Roles are cluster-wide: DROP DATABASE does not remove them. A prior run (or an
# interrupted run leaving version=4 dirty=true) can leave m2_app2/m2_evil2 behind.
# Reset is safe here because the 000004 UP guard itself refuses to adopt any
# pre-existing role; we only remove roles created by a prior S2 drill. All other
# m2_* roles (notably m2_admin) are untouched, and 5433/5435 are never contacted.
bash "$ROOT/scripts/cleanup_s2.sh" >> "$FULL" 2>&1
rc0=$?
if [ "$rc0" -ne 0 ]; then log "STEP0 cleanup rc=$rc0"; log "S2_DRYRUN_RESULT=FAIL"; exit 1; fi
psql -h "$PGH" -p "$PGP" -U m2_admin -d postgres -v ON_ERROR_STOP=1 -q \
  -c "CREATE DATABASE $DB;" >> "$FULL" 2>&1
[ $? -eq 0 ] || { log "S2_DRYRUN_RESULT=FAIL"; exit 1; }

step "STEP 1: digest gate BEFORE migrate"
bash "$ROOT/scripts/verify_checksum.sh" > "$EVID/01-checksum-before-up.log" 2>&1
ck_rc=$?
check "checksum gate OK before up" "[ \$ck_rc -eq 0 ]"
if grep -q 'FAILED' "$EVID/01-checksum-before-up.log"; then log "  FAIL: checksum mismatch detected"; FAILS=$((FAILS+1)); RESULT=FAIL; fi

step "STEP 2: migrate up (versions 1-4)"
migrate -path "$MIG" -database "$DBURL" up > "$EVID/02-migrate-up.log" 2>&1
up_rc=$?
check "migrate up rc=0" "[ \$up_rc -eq 0 ]"
cat "$EVID/02-migrate-up.log" >> "$FULL"

step "STEP 3: baseline state after up"
log "schema_migrations=$(psql_admin "SELECT version||' dirty='||dirty FROM schema_migrations")"
log "roles=$(psql_admin "SELECT string_agg(rolname,',') FROM pg_roles WHERE rolname LIKE 'm2_%' AND rolname<>'m2_admin'")"
check "version=4 dirty=false" "[ \"\$(psql_admin \"SELECT version||' '||dirty FROM schema_migrations\")\" = '4 false' ]"

# ---------- Plan 3.4 isolation items ----------
step "STEP 4: item9 - SECURITY DEFINER four-fold protection"
log "$(psql_admin "SELECT p.proname||'|secdef='||p.prosecdef||'|owner='||pg_get_userbyid(p.proowner)||'|cfg='||coalesce(array_to_string(p.proconfig,','),'-') FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' ORDER BY 1")"
check "all 3 functions SECURITY DEFINER" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.prosecdef\")\" = '3' ]"
check "owner is controlled m2_admin" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND pg_get_userbyid(p.proowner)='m2_admin'\")\" = '3' ]"
check "search_path fixed (pg_catalog,m2) on all 3" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND array_to_string(p.proconfig,',')='search_path=pg_catalog, m2'\")\" = '3' ]"
check "PUBLIC EXECUTE revoked on all 3" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND has_function_privilege('public',p.oid,'EXECUTE')\")\" = '0' ]"
check "m2_app2 EXECUTE granted on all 3" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND has_function_privilege('m2_app2',p.oid,'EXECUTE')\")\" = '3' ]"
check "m2_evil2 has NO execute" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND has_function_privilege('m2_evil2',p.oid,'EXECUTE')\")\" = '0' ]"

step "STEP 5: item1/2/3/14 - least privilege on tables (app has zero direct DML)"
log "$(psql_admin "SELECT relname||'|sel='||has_table_privilege('m2_app2',c.oid,'SELECT')||'|ins='||has_table_privilege('m2_app2',c.oid,'INSERT')||'|upd='||has_table_privilege('m2_app2',c.oid,'UPDATE')||'|del='||has_table_privilege('m2_app2',c.oid,'DELETE') FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='m2' AND c.relkind='r' ORDER BY 1")"
check "app has no SELECT/INSERT/UPDATE/DELETE on any of 8 tables" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='m2' AND c.relkind='r' AND (has_table_privilege('m2_app2',c.oid,'SELECT') OR has_table_privilege('m2_app2',c.oid,'INSERT') OR has_table_privilege('m2_app2',c.oid,'UPDATE') OR has_table_privilege('m2_app2',c.oid,'DELETE'))\")\" = '0' ]"
check "audit_log: app cannot SELECT" "[ \"\$(psql_admin \"SELECT has_table_privilege('m2_app2','m2.audit_log'::regclass,'SELECT')\")\" = 'f' ]"
check "evil cannot SELECT any table" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='m2' AND c.relkind='r' AND has_table_privilege('m2_evil2',c.oid,'SELECT')\")\" = '0' ]"

step "STEP 6: positive - app writes ONLY through controlled functions"
T1=11111111-2222-3333-4444-555555555555
T2=22222222-3333-4444-5555-666666666666
rc=$(psql_role m2_app2 "SELECT m2.create_task_tx('$T1','s2 task1','agent-s2','ck1','fp1')" "$EVID/06-create1.log"); log "create1 rc=$rc out=$(cat "$EVID/06-create1.log")"
check "app create_task_tx succeeds" "[ \"$rc\" = '0' ]"
rc=$(psql_role m2_app2 "SELECT m2.write_task_event('submit','$T1','agent-s2','ck2','fp2','TASK_SUBMITTED',NULL,'SUBMITTED',1)" "$EVID/06-write1.log"); log "write1 rc=$rc out=$(cat "$EVID/06-write1.log")"
check "app write_task_event succeeds" "[ \"$rc\" = '0' ]"
check "task1 projection at seq2" "[ \"\$(psql_admin \"SELECT applied_seq FROM m2.task_projection WHERE task_id='$T1'\")\" = '2' ]"

step "STEP 7: item4 - app cannot bypass controlled functions (direct INSERT/UPDATE/DELETE)"
rc=$(psql_role m2_app2 "INSERT INTO m2.event_record(event_id,task_id,task_seq,event_type,new_status,actor_id) VALUES (gen_random_uuid(),'$T1',9,'BYPASS','X','evil')" "$EVID/07-direct-insert.log"); log "direct insert rc=$rc err=$(grep -o 'permission denied[^\"]*' "$EVID/07-direct-insert.log" | head -1)"
check "direct INSERT rejected" "[ \"$rc\" -ne 0 ]"
rc=$(psql_role m2_app2 "UPDATE m2.event_record SET actor_id='tamper' WHERE task_id='$T1'" "$EVID/07-direct-update.log"); log "direct update rc=$rc out=$(cat "$EVID/07-direct-update.log")"
# NOTE: event_record carries DO INSTEAD NOTHING rules (event_no_update/no_delete),
# so a direct UPDATE/DELETE may legally affect 0 rows (rc=0) rather than raise.
# The enforced guarantee is ZERO HISTORY MUTATION + no table privilege, asserted below.
upd_priv=$(psql_admin "SELECT has_table_privilege('m2_app2','m2.event_record','UPDATE')")
del_priv=$(psql_admin "SELECT has_table_privilege('m2_app2','m2.event_record','DELETE')")
tamper_rows=$(psql_admin "SELECT count(*) FROM m2.event_record WHERE actor_id='tamper'")
check "app has no UPDATE privilege on event_record" "[ \"$upd_priv\" = 'f' ]"
check "app has no DELETE privilege on event_record" "[ \"$del_priv\" = 'f' ]"
check "direct UPDATE left history untouched (no 'tamper' actor)" "[ \"$tamper_rows\" = '0' ]"
ev_before=$(psql_admin "SELECT count(*) FROM m2.event_record")
rc=$(psql_role m2_app2 "DELETE FROM m2.event_record WHERE task_id='$T1'" "$EVID/07-direct-delete.log"); log "direct delete rc=$rc out=$(cat "$EVID/07-direct-delete.log")"
ev_after=$(psql_admin "SELECT count(*) FROM m2.event_record")
log "event rows before/after direct DELETE = [$ev_before]/[$ev_after]"
check "direct DELETE left all event rows intact (before==after)" "[ \"$ev_after\" = \"$ev_before\" ]"

step "STEP 8: item2/14 - audit_log isolation (direct read + indirect via function)"
rc=$(psql_role m2_app2 "SELECT count(*) FROM m2.audit_log" "$EVID/08-audit-direct.log"); check "app SELECT audit_log rejected" "[ \"$rc\" -ne 0 ]"
check "no function in m2 references audit_log (indirect read impossible)" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.prosrc ILIKE '%audit_log%'\")\" = '0' ]"

step "STEP 9: item1/5 - app DDL rejected + idempotency scope"
rc=$(psql_role m2_app2 "CREATE TABLE m2.evil(x int)" "$EVID/09-ddl.log"); check "app DDL rejected" "[ \"$rc\" -ne 0 ]"
rc=$(psql_role m2_app2 "SELECT m2.create_task_tx('$T2','s2 task2','agent-s2','ck1','DIFFERENT_FP')" "$EVID/09-idem.log"); log "idem diff-fp out=$(cat "$EVID/09-idem.log")"
check "same create idem-key different fingerprint -> rejected" "grep -q 'IDEMPOTENCY_KEY_REUSED\|\"replayed\": *false' "$EVID/09-idem.log""
check "create-scope key did not collide with task-scope (scope separation)" "[ \"\$(psql_admin \"SELECT count(*) FROM m2.idempotency_record WHERE scope='create' AND idempotency_key='ck1'\")\" = '1' ]"

step "STEP 10: item6/7 - task isolation + projection consistency"
rc=$(psql_role m2_app2 "SELECT m2.create_task_tx('$T2','s2 task2','agent-s2','ck3','fp3')" "$EVID/10-task2.log"); check "second task created independently" "[ \"$rc\" = '0' ]"
check "task2 projection independent (seq1)" "[ \"\$(psql_admin \"SELECT applied_seq FROM m2.task_projection WHERE task_id='$T2'\")\" = '1' ]"
check "projection == event tail for both tasks" "[ \"\$(psql_admin \"SELECT count(*) FROM m2.task_projection pr WHERE pr.current_status=(SELECT new_status FROM m2.event_record e WHERE e.task_id=pr.task_id ORDER BY task_seq DESC LIMIT 1) AND pr.applied_seq=(SELECT max(task_seq) FROM m2.event_record e WHERE e.task_id=pr.task_id)\")\" = '2' ]"

step "STEP 11: item8 - DEFAULT PRIVILEGES drift protection"
psql_admin "CREATE TABLE m2.future_probe(x int);" >/dev/null 2>&1
probe_app=''; probe_pub=''
probe_app=$(psql_admin "SELECT has_table_privilege('m2_app2','m2.future_probe'::regclass,'SELECT')" 2>/dev/null); probe_pub=$(psql_admin "SELECT has_table_privilege('public','m2.future_probe'::regclass,'SELECT')" 2>/dev/null)
check "new table not auto-granted to app (SELECT)" "[ \"$probe_app\" = 'f' ]"
check "new table not auto-granted to PUBLIC" "[ \"$probe_pub\" = 'f' ]"
psql_admin "DROP TABLE m2.future_probe;" >/dev/null 2>&1

step "STEP 12: S2 ownership ledger proof state"
log "$(psql_admin "SELECT version||'|'||object_kind||'|'||object_identity FROM public.m2s2_owned_objects ORDER BY version")"
check "ledger has 3 proof rows (0=ledger,1/2=roles)" "[ \"\$(psql_admin \"SELECT count(*) FROM public.m2s2_owned_objects\")\" = '3' ]"

step "STEP 13: rollback down to 0 (reversible with proof)"
migrate -path "$MIG" -database "$DBURL" down 1 > "$EVID/13-down-from-4.log" 2>&1
down_rc=$?
check "down from 4 rc=0" "[ \$down_rc -eq 0 ]"
cat "$EVID/13-down-from-4.log" >> "$FULL"
check "version=3 dirty=false after down" "[ \"\$(psql_admin \"SELECT version||' '||dirty FROM schema_migrations\")\" = '3 false' ]"
check "roles dropped by down" "[ \"\$(psql -h $PGH -p $PGP -U m2_admin -d postgres -tAc \"SELECT count(*) FROM pg_roles WHERE rolname IN ('m2_app2','m2_evil2')\")\" = '0' ]"
check "S2 ledger table dropped by down" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='m2s2_owned_objects'\")\" = '0' ]"
check "functions reverted to SECURITY INVOKER" "[ \"\$(psql_admin \"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.prosecdef\")\" = '0' ]"
check "S1 function bodies unchanged after down (md5)" "[ \"\$(psql_admin \"SELECT md5(prosrc) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname='write_task_event'\")\" = 'b534ae893cd361dd19a323e2d45a8044' ]"

step "STEP 14: final up restore"
migrate -path "$MIG" -database "$DBURL" up > "$EVID/14-final-up.log" 2>&1
final_up_rc=$?
check "final up rc=0" "[ \$final_up_rc -eq 0 ]"
check "final version=4 dirty=false" "[ \"\$(psql_admin \"SELECT version||' '||dirty FROM schema_migrations\")\" = '4 false' ]"

log ""
log "S2_DRYRUN_RESULT=$RESULT"
log "S2_DRYRUN_COMPLETE"
log "CHECKS $(( ${FAILS} )) FAILED"
if [ "$FAILS" -gt 0 ]; then exit 1; fi
exit 0
