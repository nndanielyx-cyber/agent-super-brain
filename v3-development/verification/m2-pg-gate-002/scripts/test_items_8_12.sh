#!/bin/bash
# 项 8：TransactionalOutbox 一致性（状态机逻辑）+ 项 12：replay REPEATABLE READ 快照
# 分级说明见 EVIDENCE-002.md：项 8 = 状态机逻辑 PASS，真实 ima 投递重试待 M2.1 实现后集成验证（PARTIAL）
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

T8=22222222-5555-1111-1111-111111111111
P -c "SELECT m2.create_task_tx('$T8','item8-12','agent-8','key-i8','fp-i8')" > $L/item8-setup.log 2>&1; RC8=$?
assert "[ $RC8 -eq 0 ]" "setup: 任务创建"

set_item_scope 8
EV=$(PQ "SELECT event_id FROM m2.event_record WHERE task_id='$T8' ORDER BY task_seq LIMIT 1")
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.transactional_outbox WHERE event_id='$EV' AND status='PENDING'\")\" = 1 ]" "项8: Outbox 记录与权威事件同事务建立（PENDING）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record e LEFT JOIN m2.transactional_outbox o ON o.event_id=e.event_id WHERE e.task_id='$T8' AND o.outbox_id IS NULL\")\" = 0 ]" "项8: 每条权威事件均有对应 Outbox 记录（无遗漏）"
PQ "UPDATE m2.transactional_outbox SET status='SENT', delivered_at=now(), attempts=attempts+1 WHERE event_id='$EV'" > $L/item8-sent.log 2>&1
assert "[ \"\$(PQ \"SELECT status FROM m2.transactional_outbox WHERE event_id='$EV'\")\" = \"SENT\" ]" "项8: Outbox 状态机 PENDING→SENT 可转移（真实投递重试见 EVIDENCE-002 分级说明）"

# --- 项 12：replay 快照——单会话 REPEATABLE READ 只读事务用 pg_sleep 保持快照，
#     同期第二会话提交新事件；快照内两次读数必须一致（=2），事务结束后总数=3 ---
set_item_scope 12
P -c "SELECT m2.write_task_event('approve','$T8','agent-8','key-i8-ap','fp-i8-ap','TASK_APPROVED','\"CREATED\"','APPROVED',1)" > $L/item12-ev2.log 2>&1; RC12=$?
assert "[ $RC12 -eq 0 ]" "项12 setup: 第二条事件写入成功"
# 快照会话：BEGIN RR READ ONLY → count(1) → pg_sleep(6)（保持快照）→ count(2) → COMMIT
( psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 > $L/item12-snapshot.log 2>&1 << 'SQL'
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT 'SNAP1=' || count(*) FROM m2.event_record WHERE task_id='22222222-5555-1111-1111-111111111111';
SELECT pg_sleep(6);
SELECT 'SNAP2=' || count(*) FROM m2.event_record WHERE task_id='22222222-5555-1111-1111-111111111111';
COMMIT;
SQL
) &
SNAP_PID=$!
sleep 2
# 快照保持期间，第二会话提交第三条事件
P -c "SELECT m2.write_task_event('reject','$T8','agent-8','key-i8-rj','fp-i8-rj','TASK_REJECTED','\"APPROVED\"','REJECTED',2)" > $L/item12-concurrent.log 2>&1
CONCURRENT_RC=$?
wait $SNAP_PID
assert "[ $CONCURRENT_RC -eq 0 ]" "项12: 快照保持期间并发提交成功（事件总数=3）"
assert_log "$L/item12-snapshot.log" "SNAP1=2" "项12: 快照开启时可见 2 条事件"
assert_log "$L/item12-snapshot.log" "SNAP2=2" "项12: 并发提交后同一快照内读数仍为 2（跨语句快照一致，非 READ COMMITTED 各自快照）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$T8'\")\" = \"3\" ]" "项12: 事务结束后新事件可见（总数=3，REPEATABLE READ 语义正确）"

emit_item_status 8 PARTIAL   # 默认 PARTIAL：真实 ima 投递重试待 M2.1 集成验证；段内断言失败则 FAIL
emit_item_status 12
finish "ITEMS_8_12"
