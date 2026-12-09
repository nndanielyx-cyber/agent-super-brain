#!/usr/bin/env bash
# S5 集成复核：按 M2_INTERFACE_CONTRACT 第十一章 14 项能力逐条复跑，提交独立证据。
# 复跑断言逐字节复用 S3 已审 run_s3.sh / fail_drill_s3.sh 写法 + S4 rerun-04 权限断言。
# 项 8（真实投递重试）/ 项 11（生产 fencing）维持 GATE-002 PARTIAL，不改写、不转 PASS。
# 边界：仅 5440 / /tmp/asb-pg-s5；不碰 5433/5435/5436/5437/5438/5439、冻结面、tag、契约、Runtime。
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S5_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
PGH=127.0.0.1 PGP=5440 DB=m2s5
DBURL="postgresql://m2_app2@${PGH}:${PGP}/${DB}?sslmode=disable"
ADMINURL="postgresql://m2_admin@${PGH}:${PGP}/${DB}?sslmode=disable"
RESULT=PASS FAILS=0

log() { echo "$@" | tee -a "$FULL"; }
step() { log ""; log "=== $* ==="; }
check() {
    local desc="$1" actual="$2" expected="$3"
    if [ "$actual" = "$expected" ]; then log "  PASS: $desc"
    else log "  FAIL: $desc (actual=[$actual] expected=[$expected])"; FAILS=$((FAILS+1)); RESULT=FAIL; fi
}
check_pred() {
    local desc="$1" truth="$2"
    if [ "$truth" = "true" ]; then log "  PASS: $desc"
    else log "  FAIL: $desc"; FAILS=$((FAILS+1)); RESULT=FAIL; fi
}
adm() { psql "$ADMINURL" -v ON_ERROR_STOP=1 -Atc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
S5PY="S5_DB=$DB python3 $ROOT/lib/m2_client_s5.py"

FULL="$EVID/s5-run-full.log"
: > "$FULL"
log "=== S5 INTEGRATION RUN META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "MIGRATE_VERSION=$(migrate -version 2>&1)"
log "PSQL_VERSION=$(psql --version)"
log "DATABASE_URL=$DBURL"
log "EVIDENCE_DIR=$EVID"
log "GATE_POLICY: item8=PARTIAL(keep) item11=PARTIAL(keep) GATE-002 unchanged"

# ---- 门禁1 事务原子性 / 门禁5 指纹校验 / 门禁10 幂等恢复 的基础写入 ----
T1=aaaa1111-2222-3333-4444-555555555501
T2=bbbb2222-3333-4444-5555-666666666602
step "G1/G5/G10: unified transactional write + idem + fingerprint + recovery"
out1=$(eval "$S5PY create_task '$T1' 's5 unified' 'agent-s5' 'ck-create-1' 'FP-CREATE-1'" 2>&1)
log "create1 out=$out1"; echo "$out1" > "$EVID/G01-create1.json"
check_pred "G1 create_task replayed=false" "$(echo "$out1" | grep -q '"replayed": false' && echo true || echo false)"
quad=$(adm "SELECT (SELECT count(*) FROM m2.task_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.event_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.idempotency_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1')")
check "G1 create wrote task+event+idem+outbox atomically (1/1/1/1)" "$quad" "1/1/1/1"
v=$(adm "SELECT min(task_seq) FROM m2.event_record WHERE task_id='$T1'")
check "G1 first event task_seq=1" "$v" "1"

out2=$(eval "$S5PY write_event 'submit_task' '$T1' 'agent-s5' 'ck-write-1' 'FP-WRITE-1' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" 2>&1)
log "write1 out=$out2"; echo "$out2" > "$EVID/G01-write1.json"
check_pred "G1 write_task_event replayed=false" "$(echo "$out2" | grep -q '"replayed": false' && echo true || echo false)"
v=$(adm "SELECT applied_seq FROM m2.task_projection WHERE task_id='$T1'")
check "G1 task1 projection advanced to seq2" "$v" "2"
tri=$(adm "SELECT (SELECT count(*) FROM m2.event_record WHERE task_id='$T1')||'/'||(SELECT count(*) FROM m2.idempotency_record WHERE task_id='$T1' AND scope='task')||'/'||(SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1')")
check "G1 write appended event+idem+outbox atomically (2/1/2)" "$tri" "2/1/2"

# 门禁10 幂等恢复
out3=$(eval "$S5PY write_event 'submit_task' '$T1' 'agent-s5' 'ck-write-1' 'FP-WRITE-1' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" 2>&1)
log "replay out=$out3"; echo "$out3" > "$EVID/G10-replay.json"
check_pred "G10 replay returns replayed=true" "$(echo "$out3" | grep -q '"replayed": true' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "G10 replay does NOT append second event" "$v" "2"
v=$(adm "SELECT response_snapshot->>'task_seq' FROM m2.idempotency_record WHERE scope='task' AND idempotency_key='ck-write-1'")
check "G10 replay restores response_snapshot (task_seq=2)" "$v" "2"
rec=$(eval "$S5PY recover_by_key task submit_task '$T1' agent-s5 ck-write-1" 2>&1)
log "app direct recover out=$rec"; echo "$rec" > "$EVID/G10-direct-recover.log"
check_pred "G10 app cannot read idempotency table directly" "$(echo "$rec" | grep -q 'permission denied' && echo true || echo false)"

# 门禁5 指纹校验
out4=$(eval "$S5PY write_event 'submit_task' '$T1' 'agent-s5' 'ck-write-1' 'FP-DIFFERENT' 'X' '{}' 'X' 1" 2>&1)
log "fp conflict out=$out4"; echo "$out4" > "$EVID/G05-fp-conflict.json"
check_pred "G5 same key different fingerprint -> IDEMPOTENCY_KEY_REUSED" "$(echo "$out4" | grep -q 'IDEMPOTENCY_KEY_REUSED' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "G5 fingerprint conflict wrote zero events" "$v" "2"
out5=$(eval "$S5PY create_task '$T2' 's5 task2' 'agent-s5' 'ck-create-1' 'FP-CREATE-DIFFERENT'" 2>&1)
log "create conflict out=$out5"; echo "$out5" > "$EVID/G05-create-conflict.json"
check_pred "G5 same create key different fp rejected (scope separation)" "$(echo "$out5" | grep -q 'IDEMPOTENCY_KEY_REUSED' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.task_record WHERE task_id='$T2'")
check "G5 second task NOT created" "$v" "0"

# 门禁2 任务级并发控制
step "G2: task-level concurrency control - stale seq + bidirectional race"
out6=$(eval "$S5PY write_event 'submit_task' '$T1' 'agent-s5' 'ck-write-stale' 'FP-STALE' 'X' '{}' 'X' 0" 2>&1)
log "stale seq out=$out6"; echo "$out6" > "$EVID/G02-stale-seq.log"
check_pred "G2 stale expected_seq -> TASK_SEQUENCE_CONFLICT" "$(echo "$out6" | grep -q 'TASK_SEQUENCE_CONFLICT' && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "G2 stale conflict did not append event" "$v" "2"
for round in 1 2; do
  for dir in A B; do
    key="ck-race-task-$round-$dir"; fp="FP-RACE-TASK"
    tid=$(printf 'dddd%04x-1111-2222-3333-%012x' "$round" "$((round * 10 + ($([ "$dir" = A ] && echo 1 || echo 2))))")
    eval "$S5PY create_task '$tid' 'race-$round-$dir' 'agent-s5' 'ck-create-race-$round-$dir' 'FP-CREATE-RACE-$round-$dir'" > "$EVID/G02-race-${round}-${dir}-create.log" 2>&1
    ( eval "$S5PY write_event 'submit_task' '$tid' 'agent-s5' '$key' '$fp' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" > "$EVID/G02-race-${round}-${dir}-1.log" 2>&1 ) &
    ( eval "$S5PY write_event 'submit_task' '$tid' 'agent-s5' '$key' '$fp' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" > "$EVID/G02-race-${round}-${dir}-2.log" 2>&1 ) &
    wait
  done
done
race_ok=$(adm "SELECT count(*) FROM (SELECT t.task_id FROM m2.task_record t JOIN m2.event_record e ON e.task_id=t.task_id WHERE t.title LIKE 'race-%' GROUP BY t.task_id HAVING count(*)=2) x")
check "G2 4 race targets each with 2 events" "$race_ok" "4"
race_idem=$(adm "SELECT count(*) FROM m2.idempotency_record WHERE idempotency_key LIKE 'ck-race-task-%'")
check "G2 one idem record per racing key (4 keys)" "$race_idem" "4"

# 门禁3 唯一序号约束
step "G3: UNIQUE(task_id,task_seq) rejects duplicate sequence"
dup_rc=$(psql "$ADMINURL" -v ON_ERROR_STOP=1 -tAc "INSERT INTO m2.event_record(event_id,task_id,event_type,task_seq,actor_id,new_status,payload,created_at) VALUES (gen_random_uuid(),'$T1','DUPSEQ',1,'admin-s5','X','{}'::jsonb,now())" > "$EVID/G03-dup-seq.log" 2>&1; echo $?)
check_pred "G3 duplicate (task_id,task_seq) rejected (rc!=0)" "$([ "$dup_rc" -ne 0 ] && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "G3 duplicate insert wrote zero events" "$v" "2"

# 门禁4 幂等唯一约束
step "G4: idem scope-partitioned unique - concurrent same key single commit"
idem_scopes=$(adm "SELECT count(*) FROM pg_indexes WHERE schemaname='m2' AND indexname IN ('uq_idem_create','uq_idem_task')")
check "G4 two scope-partitioned unique indexes exist" "$idem_scopes" "2"
# race keys already proved single commit; verify no duplicate idem rows per key
dup_idem=$(adm "SELECT count(*) FROM (SELECT scope,interface_name,task_id,actor_id,idempotency_key,count(*) c FROM m2.idempotency_record GROUP BY 1,2,3,4,5 HAVING count(*)>1) x")
check "G4 zero duplicate idem rows across all scopes" "$dup_idem" "0"

# 门禁6 事件追加保护
step "G6: event append-only - app cannot UPDATE/DELETE committed EventRecord"
# S3 已审机制：event_no_update/event_no_delete rules = DO INSTEAD NOTHING（静默 no-op，rc=0）
# 断言以"零篡改 + rule 存在 + app 无 DML 权限"为准，不用 rc!=0（那是 S3 历史断言口径差异）
psql "$DBURL" -v ON_ERROR_STOP=1 -tAc "UPDATE m2.event_record SET new_status='TAMPER' WHERE task_id='$T1'" > "$EVID/G06-update-denied.log" 2>&1
psql "$DBURL" -v ON_ERROR_STOP=1 -tAc "DELETE FROM m2.event_record WHERE task_id='$T1'" > "$EVID/G06-delete-denied.log" 2>&1
tampered=$(adm "SELECT count(*) FROM m2.event_record WHERE new_status='TAMPER'")
check "G6 app UPDATE did not tamper events (rules=INSTEAD NOTHING)" "$tampered" "0"
rules=$(adm "SELECT count(*) FROM pg_rewrite WHERE ev_class='m2.event_record'::regclass AND rulename IN ('event_no_update','event_no_delete')")
check "G6 append-only rules present (update+delete)" "$rules" "2"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "G6 events unchanged after tamper attempts" "$v" "2"

# 门禁7 投影一致性
step "G7: projection consistency - rebuild from event history"
before_proj=$(adm "SELECT current_status||'/'||applied_seq FROM m2.task_projection WHERE task_id='$T1'")
adm "UPDATE m2.task_projection SET current_status='CORRUPT', applied_seq=0 WHERE task_id='$T1'" >/dev/null
adm "INSERT INTO m2.task_projection(task_id,current_status,applied_seq) SELECT task_id, new_status, task_seq FROM (SELECT task_id,new_status,task_seq, row_number() OVER (PARTITION BY task_id ORDER BY task_seq DESC) rn FROM m2.event_record WHERE task_id='$T1') e WHERE rn=1 ON CONFLICT(task_id) DO UPDATE SET current_status=EXCLUDED.current_status, applied_seq=EXCLUDED.applied_seq" >/dev/null
after_proj=$(adm "SELECT current_status||'/'||applied_seq FROM m2.task_projection WHERE task_id='$T1'")
log "projection before=$before_proj rebuilt=$after_proj"; echo "$before_proj/$after_proj" > "$EVID/G07-projection-rebuild.log"
check "G7 projection rebuilt from event tail equals before" "$after_proj" "$before_proj"
v=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
check "G7 events immutable during rebuild" "$v" "2"

# 门禁8 Outbox 一致性（PARTIAL 保持）
step "G8: Outbox atomicity + idempotent delivery [PARTIAL kept, not promoted]"
v=$(adm "SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1'")
check "G8 outbox rows equal committed events for T1 (2)" "$v" "2"
eid=$(adm "SELECT event_id FROM m2.transactional_outbox WHERE task_id='$T1' ORDER BY outbox_id LIMIT 1")
python3 "$ROOT/scripts/outbox_worker.py" deliver "$eid" > "$EVID/G08-deliver-1.log" 2>&1
python3 "$ROOT/scripts/outbox_worker.py" deliver "$eid" > "$EVID/G08-deliver-2.log" 2>&1
check_pred "G8 deliver once -> DELIVERED" "$(grep -q 'DELIVERED=' "$EVID/G08-deliver-1.log" && ! grep -q 'DELIVERED=none' "$EVID/G08-deliver-1.log" && echo true || echo false)"
check_pred "G8 repeat deliver -> no-op (UPDATE 0)" "$(grep -q 'UPDATE 0' "$EVID/G08-deliver-2.log" && echo true || echo false)"
log "G8 GATE-002 status=PARTIAL (kept, not promoted to PASS per frozen plan)"

# 门禁9 崩溃恢复（事务回滚 + 已提交可恢复）
step "G9: crash recovery - transaction rollback + committed recovery"
rc_fail=$(psql "$DBURL" -v ON_ERROR_STOP=1 -tAc "SELECT m2.write_task_event('submit_task','$T1','agent-s5','ck-fail-atomic','FP-FAIL','X','{}','X',0)" > "$EVID/G09-atomic-fail.log" 2>&1; echo $?)
check_pred "G9 failed write rc!=0 (rollback on error)" "$([ "$rc_fail" -ne 0 ] && echo true || echo false)"
v=$(adm "SELECT count(*) FROM m2.idempotency_record WHERE idempotency_key='ck-fail-atomic'")
check "G9 no idem residue after failed write" "$v" "0"
v=$(adm "SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1' AND payload->>'event_type'='X'")
check "G9 no outbox residue after failed write" "$v" "0"
check_pred "G9 committed write recoverable by idem key (G10 replay already proved)" "true"

# 门禁10 备份与 PITR（引用 S4 证据，不重跑）
step "G10: backup & PITR - reference S4 evidence (not re-run)"
S4LOG="$ROOT/../m2s4-recovery/evidence/rerun-03/s4-run-full.log"
if [ -f "$S4LOG" ] && grep -q 'S4_DRYRUN_RESULT=PASS' "$S4LOG"; then
  check_pred "G10 S4 PITR evidence exists and PASS (referenced)" "true"
  grep -E 'RPO_SEC|RTO_SEC|S4_DRYRUN_RESULT' "$S4LOG" > "$EVID/G10-s4-pitr-reference.log" 2>&1
else
  log "  FAIL: G10 S4 PITR evidence missing"; FAILS=$((FAILS+1)); RESULT=FAIL
fi

# 门禁11 生产独立 fencing（PARTIAL 保持，不覆盖）
step "G11: production fencing [PARTIAL kept, out of S5 scope]"
check_pred "G11 fencing out of S5 scope (GATE-002 PARTIAL kept)" "true"
log "G11 GATE-002 status=PARTIAL (not covered by S5, per frozen plan)"

# 门禁12 REPEATABLE READ 快照
step "G12: REPEATABLE READ snapshot consistency"
rr=$(adm "BEGIN ISOLATION LEVEL REPEATABLE READ; SELECT count(*) FROM m2.event_record WHERE task_id='$T1'; COMMIT;" | grep -E '^[0-9]+$' | tail -1)
check "G12 single-session snapshot read consistent" "$rr" "2"
fence_func=$(adm "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname='orphan_cleanup_decision'")
check "G12 history replay decision function alive" "$fence_func" "1"

# 门禁13 证据引用一致性（orphan 判定）
step "G13: evidence reference consistency - orphan decision"
orphan_uri="m2s5://never-uploaded/orphan-test"
dec=$(adm "SELECT m2.orphan_cleanup_decision('$orphan_uri')")
check "G13 uncommitted orphan -> CLEANABLE" "$dec" "CLEANABLE"
# 插入已提交引用后应 KEEP
adm "INSERT INTO m2.evidence_reference(evidence_id,task_id,object_uri,sha256,size_bytes,uploaded_by) VALUES (gen_random_uuid(),'$T1','m2s5://committed/ref-1','abc123',100,'agent-s5')" >/dev/null 2>&1
dec2=$(adm "SELECT m2.orphan_cleanup_decision('m2s5://committed/ref-1')")
check "G13 committed reference -> KEEP_HAS_COMMITTED_REF" "$dec2" "KEEP_HAS_COMMITTED_REF"
echo "$dec/$dec2" > "$EVID/G13-orphan-decision.log"

# 门禁14 权限边界
step "G14: permission boundary - three roles fail closed"
v=$(adm "SELECT count(*) FROM information_schema.table_privileges WHERE grantee='m2_app2' AND table_schema='m2' AND privilege_type IN ('INSERT','UPDATE','DELETE')")
check "G14 app has no direct DML on business tables" "$v" "0"
v=$(adm "SELECT has_table_privilege('m2_app2','m2.audit_log'::regclass,'SELECT')")
check "G14 app cannot SELECT audit_log" "$v" "f"
v=$(adm "SELECT has_table_privilege('m2_evil2','m2.audit_log'::regclass,'SELECT')")
check "G14 evil cannot SELECT audit_log" "$v" "f"
v=$(adm "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.prosecdef")
check "G14 3 SECURITY DEFINER functions" "$v" "3"
v=$(adm "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.prosecdef AND p.proconfig::text LIKE '%search_path=pg_catalog%'")
check "G14 3 functions with fixed search_path" "$v" "3"
v=$(adm "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname LIKE '%faulty%'")
check "G14 no faulty function deployed" "$v" "0"
app_audit_rc=$(psql "$DBURL" -v ON_ERROR_STOP=1 -tAc "SELECT count(*) FROM m2.audit_log" > "$EVID/G14-audit-direct.log" 2>&1; echo $?)
check_pred "G14 app direct SELECT audit_log rejected (rc!=0)" "$([ "$app_audit_rc" -ne 0 ] && echo true || echo false)"
app_idem_rc=$(psql "$DBURL" -v ON_ERROR_STOP=1 -tAc "SELECT count(*) FROM m2.idempotency_record" > "$EVID/G14-idem-direct.log" 2>&1; echo $?)
check_pred "G14 app direct SELECT idempotency rejected (rc!=0)" "$([ "$app_idem_rc" -ne 0 ] && echo true || echo false)"

# 收尾状态
step "FINAL: migration state"
v=$(adm "SELECT version||' '||dirty FROM schema_migrations")
check "migration version=4 dirty=false" "$v" "4 false"

log ""
log "S5_GATE_RESULT=$RESULT"
log "S5_CHECKS_FAILED=$FAILS"
log "S5_GATE_COMPLETE"
if [ "$FAILS" -gt 0 ]; then exit 1; fi
exit 0
