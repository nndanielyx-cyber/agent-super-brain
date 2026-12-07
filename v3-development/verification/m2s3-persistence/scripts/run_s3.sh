#!/usr/bin/env bash
# M2.1 S3 持久化实现全量演练：统一事务写入 / 幂等恢复 / 并发冲突 / Outbox / 投影重建。
# 迁移与权限 foundation 逐字节来自 S2（已通过），本阶段只增加应用层参考实现与测试证据。
# 关键写入全程走 m2_app2 -> 受控函数，不直写业务表、不碰 audit_log、不碰冻结面。
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S3_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
PGH=127.0.0.1 PGP=5437
DB=m2s3
DBURL="postgresql://m2_app2@${PGH}:${PGP}/${DB}?sslmode=disable"
ADMINURL="postgresql://m2_admin@${PGH}:${PGP}/${DB}?sslmode=disable"
RESULT=PASS FAILS=0

log() { echo "$@" | tee -a "$FULL"; }
step() { log ""; log "=== $* ==="; }
# 直接值比较，避免 eval 内嵌引号解析问题
check() {
    local desc="$1" actual="$2" expected="$3"
    if [ "$actual" = "$expected" ]; then log "  PASS: $desc"
    else log "  FAIL: $desc (actual=[$actual] expected=[$expected])"; FAILS=$((FAILS+1)); RESULT=FAIL; fi
}
# 谓词检查：传 "true"/"false"
check_pred() {
    local desc="$1" truth="$2"
    if [ "$truth" = "true" ]; then log "  PASS: $desc"
    else log "  FAIL: $desc"; FAILS=$((FAILS+1)); RESULT=FAIL; fi
}
# psql 值查询，去两端空白；SQL 作为单参数传入，不再嵌套转义
adm() { psql "$ADMINURL" -v ON_ERROR_STOP=1 -Atc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
S3PY="S3_DB=$DB python3 $ROOT/lib/m2_client.py"

FULL="$EVID/S3-RUN-FULL.log"
: > "$FULL"
log "=== S3 RUN META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "MIGRATE_VERSION=$(migrate -version 2>&1)"
log "PSQL_VERSION=$(psql --version)"
log "DATABASE_URL=$DBURL"
log "MIGRATION_DIR=$MIG"
log "EVIDENCE_DIR=$EVID"

step "STEP 0: rebuild clean database $DB and cluster roles"
bash "$ROOT/scripts/cleanup_s3.sh" >> "$FULL" 2>&1
rc0=$?
if [ "$rc0" -ne 0 ]; then log "STEP0 cleanup rc=$rc0"; log "S3_DRYRUN_RESULT=FAIL"; exit 1; fi
psql -h "$PGH" -p "$PGP" -U m2_admin -d postgres -v ON_ERROR_STOP=1 -q \
  -c "CREATE DATABASE $DB;" >> "$FULL" 2>&1
[ $? -eq 0 ] || { log "S3_DRYRUN_RESULT=FAIL"; exit 1; }

step "STEP 1: digest gate before migrate + migrate up 1-4"
bash "$ROOT/scripts/verify_checksum.sh" > "$EVID/01-checksum.log" 2>&1
ck=$(grep -c 'OK' "$EVID/01-checksum.log")
check "8 migration files OK" "$ck" "8"
migrate -path "$MIG" -database "postgresql://m2_admin@${PGH}:${PGP}/${DB}?sslmode=disable" up > "$EVID/02-migrate-up.log" 2>&1
up_rc=$?
cat "$EVID/02-migrate-up.log" >> "$FULL"
check "migrate up rc=0" "$up_rc" "0"

# ---------- 统一事务写入 ----------
T1=aaaa1111-2222-3333-4444-555555555501
T2=bbbb2222-3333-4444-5555-666666666602
step "STEP 2: unified transactional write (create + event in one commit)"
out1=$(eval "$S3PY create_task '$T1' 's3 unified' 'agent-s3' 'ck-create-1' 'FP-CREATE-1'" 2>&1)
log "create1 out=$out1"
echo "$out1" > "$EVID/02-create1.json"
check_pred "create_task replayed=false" "$(echo "$out1" | grep -q '"replayed": false' && echo true || echo false)"
quad=$(adm "SELECT (SELECT count(*) FROM m2.task_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.event_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.idempotency_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1')")
check "create wrote task+event+idem+outbox atomically" "$quad" "1/1/1/1"
v=$(adm "SELECT min(task_seq) FROM m2.event_record WHERE task_id='$T1'")
check "first event task_seq=1" "$v" "1"

out2=$(eval "$S3PY write_event 'submit_task' '$T1' 'agent-s3' 'ck-write-1' 'FP-WRITE-1' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" 2>&1)
log "write1 out=$out2"
echo "$out2" > "$EVID/02-write1.json"
check_pred "write_task_event replayed=false" "$(echo "$out2" | grep -q '"replayed": false' && echo true || echo false)"
v=$(adm "SELECT applied_seq FROM m2.task_projection WHERE task_id='$T1'")
check "task1 projection advanced to seq2" "$v" "2"
tri=$(adm "SELECT (SELECT count(*) FROM m2.event_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.idempotency_record WHERE task_id='$T1' AND scope='task')||'/'||(SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1')")
check "write appended event+idem+outbox atomically" "$tri" "2/1/2"

# ---------- 幂等恢复（契约 5.5 CASE A）----------
step "STEP 3: idempotent recovery - replay same key+fingerprint (CASE A)"
out3=$(eval "$S3PY write_event 'submit_task' '$T1' 'agent-s3' 'ck-write-1' 'FP-WRITE-1' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" 2>&1)
log "replay out=$out3"
echo "$out3" > "$EVID/03-replay.json"
check_pred "replay returns replayed=true" "$(echo "$out3" | grep -q '"replayed": true' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "replay does NOT append second event" "$v" "2"
v=$(adm "SELECT response_snapshot->>'task_seq' FROM m2.idempotency_record WHERE scope='task' AND idempotency_key='ck-write-1'")
check "replay restores response_snapshot" "$v" "2"
# 应用角色无权直读幂等表（S2 权限基线）；恢复路径必须经受控函数（上方 replay 已证明）。
rec=$(eval "$S3PY recover_by_key task submit_task '$T1' agent-s3 ck-write-1" 2>&1)
log "app direct recover out=$rec"
check_pred "app cannot read idempotency table directly" "$(echo "$rec" | grep -q 'permission denied' && echo true || echo false)"
snap=$(adm "SELECT response_snapshot->>'task_seq' FROM m2.idempotency_record WHERE scope='task' AND idempotency_key='ck-write-1'")
check "admin can verify recovery snapshot (task_seq=2)" "$snap" "2"

# ---------- 幂等冲突 ----------
step "STEP 4: idempotency conflict - same key different fingerprint rejected"
out4=$(eval "$S3PY write_event 'submit_task' '$T1' 'agent-s3' 'ck-write-1' 'FP-DIFFERENT' 'X' '{}' 'X' 1" 2>&1)
log "conflict out=$out4"
echo "$out4" > "$EVID/04-conflict.json"
check_pred "different fingerprint -> IDEMPOTENCY_KEY_REUSED" "$(echo "$out4" | grep -q 'IDEMPOTENCY_KEY_REUSED' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "conflict wrote zero events" "$v" "2"

step "STEP 5: create-scope vs task-scope separation"
out5=$(eval "$S3PY create_task '$T2' 's3 task2' 'agent-s3' 'ck-create-1' 'FP-CREATE-DIFFERENT'" 2>&1)
log "create-scope reuse out=$out5"
echo "$out5" > "$EVID/05-create-conflict.json"
check_pred "same create key different fp rejected" "$(echo "$out5" | grep -q 'IDEMPOTENCY_KEY_REUSED' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.task_record WHERE task_id='$T2'")
check "second task NOT created" "$v" "0"

# ---------- 并发冲突 ----------
step "STEP 6: concurrency conflict - expected_task_seq mismatch rejected"
out6=$(eval "$S3PY write_event 'submit_task' '$T1' 'agent-s3' 'ck-write-stale' 'FP-STALE' 'X' '{}' 'X' 0" 2>&1)
log "stale seq out=$out6"
echo "$out6" > "$EVID/06-stale-seq.log"
check_pred "stale expected_seq -> TASK_SEQUENCE_CONFLICT" "$(echo "$out6" | grep -q 'TASK_SEQUENCE_CONFLICT' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "conflict did not append event" "$v" "2"

# ---------- 并发同键竞态（双向两轮）----------
step "STEP 7: concurrent same-key race - at most one business commit (2 rounds x 2 dirs)"
for round in 1 2; do
  for dir in A B; do
    key="ck-race-task-$round-$dir"
    fp="FP-RACE-TASK"
    tid=$(printf 'dddd%04x-1111-2222-3333-%012x' "$round" "$((round * 10 + ($([ "$dir" = A ] && echo 1 || echo 2))))")
    eval "$S3PY create_task '$tid' 'race-$round-$dir' 'agent-s3' 'ck-create-race-$round-$dir' 'FP-CREATE-RACE-$round-$dir'" > "$EVID/07-race-${round}-${dir}-create.log" 2>&1
    ( eval "$S3PY write_event 'submit_task' '$tid' 'agent-s3' '$key' '$fp' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" > "$EVID/07-race-${round}-${dir}-1.log" 2>&1 ) &
    ( eval "$S3PY write_event 'submit_task' '$tid' 'agent-s3' '$key' '$fp' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" > "$EVID/07-race-${round}-${dir}-2.log" 2>&1 ) &
    wait
  done
done
race_ok=$(adm "SELECT count(*) FROM (SELECT t.task_id FROM m2.task_record t JOIN m2.event_record e ON e.task_id=t.task_id WHERE t.title LIKE 'race-%' GROUP BY t.task_id HAVING count(*)=2) x")
check "4 race targets each with 2 events (1 create + 1 commit)" "$race_ok" "4"
race_idem=$(adm "SELECT count(*) FROM m2.idempotency_record WHERE idempotency_key LIKE 'ck-race-task-%'")
check "one idem record per racing key (4 keys)" "$race_idem" "4"

# ---------- Outbox 原子性 + 幂等投递 ----------
step "STEP 8: Outbox atomicity and idempotent delivery"
v=$(adm "SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1'")
check "outbox rows equal committed events for T1" "$v" "2"
eid=$(adm "SELECT event_id FROM m2.transactional_outbox WHERE task_id='$T1' ORDER BY outbox_id LIMIT 1")
python3 "$ROOT/scripts/outbox_worker.py" deliver "$eid" > "$EVID/08-deliver-1.log" 2>&1
python3 "$ROOT/scripts/outbox_worker.py" deliver "$eid" > "$EVID/08-deliver-2.log" 2>&1
check_pred "deliver once -> DELIVERED" "$(grep -q 'DELIVERED=' "$EVID/08-deliver-1.log" && ! grep -q 'DELIVERED=none' "$EVID/08-deliver-1.log" && echo true || echo false)"
check_pred "repeat deliver -> no-op (UPDATE 0)" "$(grep -q 'UPDATE 0' "$EVID/08-deliver-2.log" && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "repeat deliver did not change event count" "$v" "2"
v=$(adm "SELECT count(*) FROM m2.transactional_outbox WHERE status IN ('DELIVERED','PENDING')")
check_pred "outbox status auditable (DELIVERED+PENDING)" "$([ "${v:-0}" -ge 2 ] && echo true || echo false)"

# ---------- 投影重建 ----------
step "STEP 9: projection rebuild from event history (design 4.4)"
before_proj=$(adm "SELECT current_status||'/'||applied_seq FROM m2.task_projection WHERE task_id='$T1'")
adm "UPDATE m2.task_projection SET current_status='CORRUPT', applied_seq=0 WHERE task_id='$T1'" >/dev/null
adm "INSERT INTO m2.task_projection(task_id,current_status,applied_seq) SELECT task_id, new_status, task_seq FROM (SELECT task_id,new_status,task_seq, row_number() OVER (PARTITION BY task_id ORDER BY task_seq DESC) rn FROM m2.event_record WHERE task_id='$T1') e WHERE rn=1 ON CONFLICT(task_id) DO UPDATE SET current_status=EXCLUDED.current_status, applied_seq=EXCLUDED.applied_seq" >/dev/null
after_proj=$(adm "SELECT current_status||'/'||applied_seq FROM m2.task_projection WHERE task_id='$T1'")
log "projection before=$before_proj rebuilt=$after_proj"
check "projection rebuilt from event tail equals before" "$after_proj" "$before_proj"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "events immutable during rebuild" "$v" "2"

# ---------- 事务原子性 ----------
step "STEP 10: transaction atomicity on failed write (no partial commit)"
rc_fail=$(psql "$DBURL" -v ON_ERROR_STOP=1 -tAc "SELECT m2.write_task_event('submit_task','$T1','agent-s3','ck-fail-atomic','FP-FAIL','X','{}','X',0)" > "$EVID/10-atomic-fail.log" 2>&1; echo $?)
log "atomic fail rc=$rc_fail"
check_pred "failed write rc != 0" "$([ "${rc_fail}" -ne 0 ] && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.idempotency_record WHERE idempotency_key='ck-fail-atomic'")
check "no idem record left by failed write" "$v" "0"
v=$(adm "SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1' AND payload->>'event_type'='X'")
check "no outbox row left by failed write" "$v" "0"

# ---------- 边界 ----------
step "STEP 11: boundary - app writes only via functions, audit_log excluded"
v=$(adm "SELECT count(*) FROM information_schema.table_privileges WHERE grantee='m2_app2' AND table_schema='m2' AND privilege_type IN ('INSERT','UPDATE','DELETE')")
check "app has no direct DML on business tables" "$v" "0"
v=$(adm "SELECT has_table_privilege('m2_app2','m2.audit_log'::regclass,'SELECT')")
check "app cannot SELECT audit_log" "$v" "f"
v=$(adm "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.prosecdef")
check "3 SECURITY DEFINER functions" "$v" "3"
v=$(adm "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname LIKE '%faulty%'")
check "no faulty function deployed" "$v" "0"

step "STEP 12: final state"
v=$(adm "SELECT version||' '||dirty FROM schema_migrations")
check "version=4 dirty=false" "$v" "4 false"
log "version=$(adm "SELECT version||' dirty='||dirty FROM schema_migrations")"
log "ledger=$(adm "SELECT count(*) FROM public.m2s2_owned_objects")"
v=$(adm "SELECT count(*) FROM public.m2s2_owned_objects")
check "ledger 3 proof rows" "$v" "3"

log ""
log "S3_DRYRUN_RESULT=$RESULT"
log "S3_DRYRUN_COMPLETE"
log "CHECKS $(( ${FAILS} )) FAILED"
if [ "$FAILS" -gt 0 ]; then exit 1; fi
exit 0
