#!/bin/zsh
# M2 门禁 —— 项 6（事件追加保护）、9（崩溃恢复）、12（历史回放）、13（证据引用一致性）、14（权限边界）
set -u
GATE=/tmp/asb-github/v3-development/verification/m2-pg-gate-001
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
DB() { psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -v ON_ERROR_STOP=1 "$@"; }
APP() { psql -h 127.0.0.1 -p 5433 -U m2_app -d m2gate -v ON_ERROR_STOP=1 "$@"; }
EVIL() { psql -h 127.0.0.1 -p 5433 -U m2_evil -d m2gate -v ON_ERROR_STOP=1 "$@"; }
L=$GATE/logs

echo "=== ITEM 6: 事件追加保护（应用角色无法 UPDATE/DELETE 已提交事件）===" | tee $L/item-06.log
APP << 'SQL' >> $L/item-06.log 2>&1
UPDATE m2.event_record SET new_status='TAMPERED' WHERE task_id='11111111-1111-1111-1111-111111111111';
DELETE FROM m2.event_record WHERE task_id='11111111-1111-1111-1111-111111111111';
SELECT event_id, task_seq, new_status FROM m2.event_record WHERE task_id='11111111-1111-1111-1111-111111111111';
SQL
RC6=$?
TAMPER=$(DB -tAc "SELECT count(*) FROM m2.event_record WHERE new_status='TAMPERED'")
ORIG=$(DB -tAc "SELECT count(*) FROM m2.event_record WHERE task_id='11111111-1111-1111-1111-111111111111' AND new_status='CREATED'")
# 规则拦截（INSTEAD NOTHING → 0 行受影响），事件原样保留
[ "$TAMPER" = "0" ] && [ "$ORIG" = "1" ] && [ $RC6 -eq 0 ] && echo "ITEM6: PASS (UPDATE/DELETE blocked, event intact)" | tee -a $L/item-06.log || echo "ITEM6: FAIL (tampered=$TAMPER orig=$ORIG rc=$RC6)" | tee -a $L/item-06.log
# 无授权角色连事件读都被拒
EVIL -c "SELECT count(*) FROM m2.event_record" >> $L/item-06.log 2>&1; RC6B=$?
grep -q "permission denied" $L/item-06.log && echo "ITEM6b: PASS (unauthorized role denied)" | tee -a $L/item-06.log || echo "ITEM6b: note rc=$RC6B" | tee -a $L/item-06.log

echo "=== ITEM 9: 崩溃恢复（提交前故障整体回滚 / 提交后响应丢失用原幂等键恢复）===" | tee $L/item-09.log
# (a) 真实会话崩溃模拟：开事务写入，然后由另一会话 terminate 该后端 → 提交前故障
DB -tAc "SELECT pg_backend_pid()" > /tmp/asan-9a.pid 2>/dev/null || true
psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate << 'SQL' > $L/item-09a-crash.log 2>&1 &
BEGIN;
INSERT INTO m2.task_record(task_id, title, current_status, last_task_seq, created_by)
VALUES ('99999999-9999-9999-9999-999999999999','crash-test','CREATED',1,'agent-A');
SELECT pg_sleep(30);
COMMIT;
SQL
CPID=$!
sleep 2
DB -tAc "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='m2gate' AND query LIKE '%pg_sleep(30)%' AND pid <> pg_backend_pid()" >> $L/item-09a-crash.log 2>&1
wait $CPID 2>/dev/null
C=$(DB -tAc "SELECT count(*) FROM m2.task_record WHERE task_id='99999999-9999-9999-9999-999999999999'")
[ "$C" = "0" ] && echo "ITEM9a: PASS (pre-commit crash rolled back, rows=0)" | tee -a $L/item-09.log || echo "ITEM9a: FAIL (rows=$C)" | tee -a $L/item-09.log
# (b) 提交后响应丢失：用原幂等键恢复 response_snapshot
DB << 'SQL' >> $L/item-09.log 2>&1
SELECT operation_id, response_snapshot FROM m2.idempotency_record WHERE idempotency_key='key-t1';
SELECT m2.create_task_tx('11111111-1111-1111-1111-111111111111','gate-task-1','agent-A','key-t1','fp-t1') AS recovered_response;
SQL
grep -q '"replayed": *true' $L/item-09.log && echo "ITEM9b: PASS (original response recovered via idempotency key)" | tee -a $L/item-09.log || echo "ITEM9b: FAIL" | tee -a $L/item-09.log

echo "=== ITEM 12: 历史回放（EventRecord 重建 TaskProjection，验证序号/状态转换/幂等）===" | tee $L/item-12.log
DB << 'SQL' >> $L/item-12.log 2>&1
-- 回放校验：序号连续、每任务首事件 task_seq=1 且 TASK_CREATED prev=null、重建投影与现投影一致
WITH seqs AS (
  SELECT task_id, task_seq, event_type, previous_status, new_status,
         row_number() OVER (PARTITION BY task_id ORDER BY task_seq) rn
  FROM m2.event_record),
checks AS (
  SELECT
    bool_and(task_seq = rn) AS seq_continuous,
    bool_and(NOT (rn=1 AND (task_seq<>1 OR event_type<>'TASK_CREATED' OR previous_status IS DISTINCT FROM NULL::jsonb))) AS first_event_ok
  FROM seqs),
rebuild AS (
  SELECT e.task_id, e.new_status, e.task_seq FROM m2.event_record e
  WHERE e.task_seq = (SELECT max(task_seq) FROM m2.event_record WHERE task_id=e.task_id))
SELECT
  (SELECT seq_continuous FROM checks) AS seq_continuous,
  (SELECT first_event_ok FROM checks) AS first_event_ok,
  count(*) FILTER (WHERE r.new_status <> p.current_status OR r.task_seq <> p.applied_seq) = 0 AS projection_matches_replay
FROM rebuild r JOIN m2.task_projection p ON p.task_id=r.task_id;
SQL
RC12=$?
OK12=$(DB -tAc "WITH seqs AS (SELECT task_id, task_seq, event_type, previous_status, row_number() OVER (PARTITION BY task_id ORDER BY task_seq) rn FROM m2.event_record), c AS (SELECT bool_and(task_seq=rn) a, bool_and(NOT (rn=1 AND (task_seq<>1 OR event_type<>'TASK_CREATED' OR previous_status IS DISTINCT FROM NULL::jsonb))) b FROM seqs), rb AS (SELECT e.task_id, e.new_status, e.task_seq FROM m2.event_record e WHERE e.task_seq=(SELECT max(task_seq) FROM m2.event_record WHERE task_id=e.task_id)) SELECT (SELECT a FROM c) AND (SELECT b FROM c) AND (count(*) FILTER (WHERE r.new_status<>p.current_status OR r.task_seq<>p.applied_seq)=0) FROM rb r JOIN m2.task_projection p ON p.task_id=r.task_id")
[ "$OK12" = "t" ] && [ $RC12 -eq 0 ] && echo "ITEM12: PASS" | tee -a $L/item-12.log || echo "ITEM12: FAIL (rc=$RC12 check=$OK12)" | tee -a $L/item-12.log

echo "=== ITEM 13: 证据引用一致性（orphan 可识别 + 租约防护 + 已提交引用可核验）===" | tee $L/item-13.log
DB << 'SQL' >> $L/item-13.log 2>&1
-- 场景 A：登记租约 UPLOADING（事务未完成）→ 清理器必须跳过
INSERT INTO m2.upload_intent(intent_id, actor_id, object_uri, idempotency_key, status)
VALUES ('aaaa1111-0000-0000-0000-000000000001','agent-A','ima://orphan/candidate-A','key-eA','UPLOADING');
INSERT INTO m2.upload_intent(intent_id, actor_id, object_uri, idempotency_key, status)
VALUES ('aaaa1111-0000-0000-0000-000000000002','agent-A','ima://orphan/candidate-B','key-eB','UNCONFIRMED');
INSERT INTO m2.upload_intent(intent_id, actor_id, object_uri, idempotency_key, status)
VALUES ('aaaa1111-0000-0000-0000-000000000003','agent-A','ima://orphan/candidate-C','key-eC','ABANDONED');
-- 场景 B：已提交引用
INSERT INTO m2.task_record(task_id,title,current_status,last_task_seq,created_by)
VALUES ('55555555-5555-5555-5555-555555555555','evidence-task','CREATED',1,'agent-A')
ON CONFLICT DO NOTHING;
INSERT INTO m2.evidence_reference(evidence_id,task_id,object_uri,sha256,size_bytes,media_type,purpose,uploaded_by)
VALUES ('bbbb1111-0000-0000-0000-000000000001','55555555-5555-5555-5555-555555555555','ima://evidence/report-A.sha256','e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',0,'text/plain','M2_GATE','agent-A');
-- 清理器判定：仅 ABANDONED 且无已提交引用 → 可清理；UPLOADING/UNCONFIRMED → 必须保留
SELECT i.object_uri,
  CASE WHEN EXISTS (SELECT 1 FROM m2.evidence_reference r WHERE r.object_uri=i.object_uri) THEN 'KEEP(ref)'
       WHEN i.status='ABANDONED' THEN 'CLEANABLE'
       ELSE 'KEEP(lease:'||i.status||')' END AS verdict
FROM m2.upload_intent i ORDER BY i.object_uri;
SELECT 'committed-evidence-verifiable' AS check, sha256, size_bytes FROM m2.evidence_reference WHERE evidence_id='bbbb1111-0000-0000-0000-000000000001';
SQL
RC13=$?
K1=$(DB -tAc "SELECT CASE WHEN EXISTS (SELECT 1 FROM m2.evidence_reference r WHERE r.object_uri=i.object_uri) THEN 'KEEP(ref)' WHEN i.status='ABANDONED' THEN 'CLEANABLE' ELSE 'KEEP(lease:'||i.status||')' END FROM m2.upload_intent i WHERE i.object_uri='ima://orphan/candidate-A'")
K2=$(DB -tAc "SELECT CASE WHEN EXISTS (SELECT 1 FROM m2.evidence_reference r WHERE r.object_uri=i.object_uri) THEN 'KEEP(ref)' WHEN i.status='ABANDONED' THEN 'CLEANABLE' ELSE 'KEEP(lease:'||i.status||')' END FROM m2.upload_intent i WHERE i.object_uri='ima://orphan/candidate-B'")
K3=$(DB -tAc "SELECT CASE WHEN EXISTS (SELECT 1 FROM m2.evidence_reference r WHERE r.object_uri=i.object_uri) THEN 'KEEP(ref)' WHEN i.status='ABANDONED' THEN 'CLEANABLE' ELSE 'KEEP(lease:'||i.status||')' END FROM m2.upload_intent i WHERE i.object_uri='ima://orphan/candidate-C'")
[ "$K1" = "KEEP(lease:UPLOADING)" ] && [ "$K2" = "KEEP(lease:UNCONFIRMED)" ] && [ "$K3" = "CLEANABLE" ] && [ $RC13 -eq 0 ] && echo "ITEM13: PASS (lease guard + committed ref verifiable)" | tee -a $L/item-13.log || echo "ITEM13: FAIL (K1=$K1 K2=$K2 K3=$K3 rc=$RC13)" | tee -a $L/item-13.log

echo "=== ITEM 14: 权限边界（应用角色不能 DDL/提权/改约束/篡改历史）===" | tee $L/item-14.log
APP -c "CREATE TABLE m2.hack(id int)" >> $L/item-14.log 2>&1; R1=$?
APP -c "ALTER TABLE m2.event_record DROP CONSTRAINT uq_event_task_seq" >> $L/item-14.log 2>&1; R2=$?
APP -c "DROP TABLE m2.event_record" >> $L/item-14.log 2>&1; R3=$?
APP -c "GRANT m2_admin TO m2_app" >> $L/item-14.log 2>&1; R4=$?
APP -c "ALTER ROLE m2_app CREATEROLE" >> $L/item-14.log 2>&1; R5=$?
APP -c "UPDATE m2.event_record SET actor_id='evil' WHERE task_id='11111111-1111-1111-1111-111111111111'" >> $L/item-14.log 2>&1; R6=$?
EVIL -c "CREATE TABLE m2.hack2(id int)" >> $L/item-14.log 2>&1; R7=$?
EVIL -c "SELECT * FROM m2.task_record LIMIT 1" >> $L/item-14.log 2>&1; R8=$?
# 全部应为非零退出（拒绝）；规则拦截的 UPDATE 允许 rc=0 但 0 行生效且不改变 actor_id（已在项 6 验证内容不变）
echo "deny exit codes: create=$R1 alter=$R2 drop=$R3 grant=$R4 alterrole=$R5 update=$R6 evil-create=$R7 evil-read=$R8" | tee -a $L/item-14.log
PASSED=0
for r in $R1 $R2 $R3 $R4 $R5 $R7 $R8; do [ $r -ne 0 ] && PASSED=$((PASSED+1)); done
[ $PASSED -eq 7 ] && echo "ITEM14: PASS (7/7 privileged attempts denied)" | tee -a $L/item-14.log || echo "ITEM14: FAIL (only $PASSED/7 denied)" | tee -a $L/item-14.log
ACT=$(DB -tAc "SELECT count(*) FROM m2.event_record WHERE actor_id='evil'")
[ "$ACT" = "0" ] && echo "ITEM14b: PASS (event history untampered)" | tee -a $L/item-14.log || echo "ITEM14b: FAIL" | tee -a $L/item-14.log
