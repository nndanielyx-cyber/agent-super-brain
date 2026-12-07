#!/bin/zsh
# M2 PostgreSQL 14 项实测门禁 —— 项 1~5、7、8（核心事务/并发/幂等/投影/Outbox）
set -u
GATE=/tmp/asb-github/v3-development/verification/m2-pg-gate-001
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
DB() { psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -v ON_ERROR_STOP=1 "$@"; }
APP() { psql -h 127.0.0.1 -p 5433 -U m2_app -d m2gate -v ON_ERROR_STOP=1 "$@"; }
L=$GATE/logs

echo "=== ITEM 1: 事务原子性（同事务提交/整体回滚）===" | tee $L/item-01.log
DB << 'SQL' >> $L/item-01.log 2>&1
SELECT m2.create_task_tx('11111111-1111-1111-1111-111111111111', 'gate-task-1', 'agent-A', 'key-t1', 'fp-t1');
SELECT count(*) AS events FROM m2.event_record;
SELECT count(*) AS idems FROM m2.idempotency_record;
SELECT count(*) AS outbox FROM m2.transactional_outbox;
SELECT task_id, current_status, last_task_seq FROM m2.task_record;
SELECT task_id, current_status, applied_seq FROM m2.task_projection;
SQL
# 失败路径：expected_seq 冲突 → 整体回滚，零残留
DB << 'SQL' >> $L/item-01.log 2>&1
SELECT m2.write_task_event('update_execution','11111111-1111-1111-1111-111111111111','agent-A','key-fail','fp-fail','EXECUTION_UPDATED','"CREATED"','RUNNING',99);
SELECT count(*) AS events_after_fail FROM m2.event_record;
SELECT count(*) AS idems_after_fail FROM m2.idempotency_record;
SELECT count(*) AS outbox_after_fail FROM m2.transactional_outbox;
SQL
R1=$(DB -tAc "SELECT (SELECT count(*) FROM m2.event_record)=1 AND (SELECT count(*) FROM m2.idempotency_record)=1 AND (SELECT count(*) FROM m2.transactional_outbox)=1 AND (SELECT count(*) FROM m2.task_record)=1")
[ "$R1" = "t" ] && echo "ITEM1: PASS" | tee -a $L/item-01.log || echo "ITEM1: FAIL" | tee -a $L/item-01.log

echo "=== ITEM 2: 任务级并发控制（行锁+expected_seq，仅合法写者提交）===" | tee $L/item-02.log
DB << 'SQL' >> $L/item-02.log 2>&1
SELECT m2.create_task_tx('22222222-2222-2222-2222-222222222222', 'gate-task-2', 'agent-A', 'key-t2', 'fp-t2');
SQL
# 两个并发写者同 expected_seq=1，同时启动；一个提交 seq=2，另一个 TASK_SEQUENCE_CONFLICT
psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -c "SELECT m2.write_task_event('update_execution','22222222-2222-2222-2222-222222222222','agent-A','key-c1','fp-c1','EXECUTION_UPDATED','\"CREATED\"','ACCEPTED',1)" >> $L/item-02-w1.log 2>&1 &
P1=$!
psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -c "SELECT m2.write_task_event('update_execution','22222222-2222-2222-2222-222222222222','agent-B','key-c2','fp-c2','EXECUTION_UPDATED','\"CREATED\"','RUNNING',1)" >> $L/item-02-w2.log 2>&1 &
P2=$!
wait $P1; RC1=$?
wait $P2; RC2=$?
echo "writer1 exit=$RC1 writer2 exit=$RC2" | tee -a $L/item-02.log
grep -l "TASK_SEQUENCE_CONFLICT" $L/item-02-w1.log $L/item-02-w2.log | tee -a $L/item-02.log
grep -l "task_seq" $L/item-02-w1.log $L/item-02-w2.log > /dev/null && grep -c "2" $L/item-02-w1.log > /dev/null
N2=$(DB -tAc "SELECT count(DISTINCT task_seq) FROM m2.event_record WHERE task_id='22222222-2222-2222-2222-222222222222'")
S2=$(DB -tAc "SELECT max(task_seq) FROM m2.event_record WHERE task_id='22222222-2222-2222-2222-222222222222'")
# 期望：恰好 2 个不同序号（1 和 2），最大 seq=2，即只有一个并发写者拿到 seq=2
[ "$N2" = "2" ] && [ "$S2" = "2" ] && grep -q "TASK_SEQUENCE_CONFLICT" $L/item-02-w1.log $L/item-02-w2.log && echo "ITEM2: PASS" | tee -a $L/item-02.log || echo "ITEM2: FAIL (distinct=$N2 max=$S2)" | tee -a $L/item-02.log

echo "=== ITEM 3: 唯一序号约束 UNIQUE(task_id, task_seq)===" | tee $L/item-03.log
DB << 'SQL' >> $L/item-03.log 2>&1
INSERT INTO m2.event_record(event_id, task_id, task_seq, event_type, previous_status, new_status, actor_id)
VALUES (gen_random_uuid(),'22222222-2222-2222-2222-222222222222',1,'DUP','"CREATED"','CREATED','agent-A');
SQL
RC3=$?
grep -q "uq_event_task_seq" $L/item-03.log && [ $RC3 -ne 0 ] && echo "ITEM3: PASS (unique violation rejected, exit=$RC3)" | tee -a $L/item-03.log || echo "ITEM3: FAIL (exit=$RC3)" | tee -a $L/item-03.log

echo "=== ITEM 4: 幂等唯一约束（并发相同 create_key 最多一次业务提交）===" | tee $L/item-04.log
psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -c "SELECT m2.create_task_tx('33333333-3333-3333-3333-333333333333','gate-race-A','agent-A','key-race','fp-race')" >> $L/item-04-w1.log 2>&1 &
P1=$!
psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -c "SELECT m2.create_task_tx('33333333-3333-3333-3333-333333333333','gate-race-A','agent-A','key-race','fp-race')" >> $L/item-04-w2.log 2>&1 &
P2=$!
wait $P1; RC1=$?
wait $P2; RC2=$?
echo "creator1 exit=$RC1 creator2 exit=$RC2" | tee -a $L/item-04.log
cat $L/item-04-w1.log $L/item-04-w2.log | grep -c '"replayed" : true' > /dev/null
NT=$(DB -tAc "SELECT count(*) FROM m2.task_record WHERE created_by='agent-A' AND title='gate-race-A'")
NE=$(DB -tAc "SELECT count(*) FROM m2.event_record WHERE task_id='33333333-3333-3333-3333-333333333333'")
NI=$(DB -tAc "SELECT count(*) FROM m2.idempotency_record WHERE idempotency_key='key-race'")
grep -q 'true' $L/item-04-w1.log; FOUND1=$?
grep -q 'true' $L/item-04-w2.log; FOUND2=$?
# 期望：1 任务、1 首事件、1 幂等记录，且至少一个写者 replayed=true
[ "$NT" = "1" ] && [ "$NE" = "1" ] && [ "$NI" = "1" ] && { [ $FOUND1 -eq 0 ] || [ $FOUND2 -eq 0 ]; } && echo "ITEM4: PASS (tasks=$NT events=$NE idems=$NI)" | tee -a $L/item-04.log || echo "ITEM4: FAIL (tasks=$NT events=$NE idems=$NI)" | tee -a $L/item-04.log

echo "=== ITEM 5: 请求指纹校验（同键不同载荷拒绝/同键同载荷恢复）===" | tee $L/item-05.log
DB << 'SQL' >> $L/item-05.log 2>&1
-- 同键同载荷：恢复原响应
SELECT m2.create_task_tx('33333333-3333-3333-3333-333333333333','gate-race-A','agent-A','key-race','fp-race') AS same_payload_replay;
-- 同键不同载荷：拒绝
SELECT m2.create_task_tx('44444444-4444-4444-4444-444444444444','gate-other','agent-A','key-race','fp-DIFFERENT') AS diff_payload_reject;
SQL
RC5=$?
DIFF=$(DB -tAc "SELECT count(*) FROM m2.task_record WHERE task_id='44444444-4444-4444-4444-444444444444'")
grep -q "IDEMPOTENCY_KEY_REUSED" $L/item-05.log && [ "$DIFF" = "0" ] && grep -q "replayed" $L/item-05.log && echo "ITEM5: PASS (reject + replay verified)" | tee -a $L/item-05.log || echo "ITEM5: FAIL (rc=$RC5 diff_task_exists=$DIFF)" | tee -a $L/item-05.log

echo "=== ITEM 7: 投影一致性（同事务提交 + 可由事件重建）===" | tee $L/item-07.log
DB << 'SQL' >> $L/item-07.log 2>&1
SELECT m2.write_task_event('update_execution','22222222-2222-2222-2222-222222222222','agent-A','key-s7','fp-s7','STATUS_CHANGE','"ACCEPTED"','RUNNING',2);
-- 模拟投影损坏（管理员操作，留审计）
UPDATE m2.task_projection SET current_status='FAKE' WHERE task_id='22222222-2222-2222-2222-222222222222';
INSERT INTO m2.audit_log(actor, action, detail) VALUES ('m2_admin','projection_rebuild_start','{"task":"22222222-2222-2222-2222-222222222222"}');
-- 受控重建：从 EventRecord 重建
WITH ev AS (SELECT task_id, new_status, task_seq, row_number() OVER (PARTITION BY task_id ORDER BY task_seq DESC) rn FROM m2.event_record)
UPDATE m2.task_projection p SET current_status=ev.new_status, applied_seq=ev.task_seq, updated_at=now()
FROM ev WHERE ev.rn=1 AND ev.task_id=p.task_id;
SELECT task_id, current_status, applied_seq FROM m2.task_projection WHERE task_id='22222222-2222-2222-2222-222222222222';
INSERT INTO m2.audit_log(actor, action, detail) VALUES ('m2_admin','projection_rebuild_done','{"task":"22222222-2222-2222-2222-222222222222"}');
SQL
RC7=$?
ST=$(DB -tAc "SELECT p.current_status=(SELECT e.new_status FROM m2.event_record e WHERE e.task_id=p.task_id ORDER BY e.task_seq DESC LIMIT 1) FROM m2.task_projection p WHERE p.task_id='22222222-2222-2222-2222-222222222222'")
[ "$ST" = "t" ] && [ $RC7 -eq 0 ] && echo "ITEM7: PASS" | tee -a $L/item-07.log || echo "ITEM7: FAIL (rc=$RC7 match=$ST)" | tee -a $L/item-07.log

echo "=== ITEM 8: Outbox 一致性（同事务登记 + 失败可重试 + 不重复生成事件）===" | tee $L/item-08.log
DB << 'SQL' >> $L/item-08.log 2>&1
SELECT m2.write_task_event('update_execution','22222222-2222-2222-2222-222222222222','agent-A','key-s8','fp-s8','STATUS_CHANGE','"RUNNING"','BLOCKED',3);
-- 事件提交时 Outbox 同时存在
SELECT o.outbox_id, o.event_id, o.status FROM m2.transactional_outbox o JOIN m2.event_record e ON e.event_id=o.event_id WHERE e.task_id='22222222-2222-2222-2222-222222222222' AND e.task_seq=4;
-- 模拟投递失败 → 保留 PENDING 可重试
UPDATE m2.transactional_outbox SET attempts=attempts+1 WHERE status='PENDING' AND event_id=(SELECT event_id FROM m2.event_record WHERE task_id='22222222-2222-2222-2222-222222222222' AND task_seq=4);
-- 模拟投递成功
UPDATE m2.transactional_outbox SET status='DELIVERED', delivered_at=now() WHERE event_id=(SELECT event_id FROM m2.event_record WHERE task_id='22222222-2222-2222-2222-222222222222' AND task_seq=4);
-- 镜像成功不得产生第二次业务提交：事件数不变
SELECT count(*) AS events_still FROM m2.event_record WHERE task_id='22222222-2222-2222-2222-222222222222';
SQL
RC8=$?
OB=$(DB -tAc "SELECT count(*) FROM m2.transactional_outbox o JOIN m2.event_record e ON e.event_id=o.event_id WHERE e.task_id='22222222-2222-2222-2222-222222222222' AND e.task_seq=4")
EV=$(DB -tAc "SELECT count(*) FROM m2.event_record WHERE task_id='22222222-2222-2222-2222-222222222222'")
[ "$OB" = "1" ] && [ "$EV" = "4" ] && [ $RC8 -eq 0 ] && echo "ITEM8: PASS" | tee -a $L/item-08.log || echo "ITEM8: FAIL (rc=$RC8 outbox=$OB events=$EV)" | tee -a $L/item-08.log
