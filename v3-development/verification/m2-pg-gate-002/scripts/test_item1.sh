#!/bin/bash
# 项 1 + 1b（H-PG-003）：事务原子性 = 序号冲突拒绝 + 部分写入后故障注入整体回滚
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
set_item_scope 1
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

T1=22222222-1111-1111-1111-111111111111
P -c "SELECT m2.create_task_tx('$T1','item1-base','agent-1','key-i1','fp-i1')" > $L/item1-setup.log 2>&1
assert "PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$T1'\" | grep -q 1" "setup: 基线任务创建成功"

# --- 项 1：序号冲突拒绝（expected=99 vs actual=1）---
P -c "SELECT m2.write_task_event('submit','$T1','agent-1','key-i1-bad','fp-x','TASK_SUBMITTED',NULL,'SUBMITTED',99)" > $L/item1-seqconflict.log 2>&1
assert "[ $? -ne 0 ]" "项1: expected=99 序号冲突被拒绝（命令非零退出）"
assert_log "$L/item1-seqconflict.log" "TASK_SEQUENCE_CONFLICT" "项1: 拒绝原因为 TASK_SEQUENCE_CONFLICT"
assert "[ \"\$(PQ \"SELECT last_task_seq FROM m2.task_record WHERE task_id='$T1'\")\" = 1 ]" "项1: 拒绝后任务序号未变（=1）"

# --- 项 1b（H-PG-003）：部分写入后故障注入 → 整体回滚 ---
# write_task_event_faulty 依次写入 event/task/projection/idempotency，最后在 Outbox 阶段 RAISE
P -c "SELECT m2.write_task_event_faulty('submit','$T1','agent-1','key-i1-fault','fp-fault','TASK_SUBMITTED',NULL,'SUBMITTED',1)" > $L/item1b-fault.log 2>&1
assert "[ $? -ne 0 ]" "项1b: 故障注入命令非零退出（注入点 Outbox 阶段）"
assert_log "$L/item1b-fault.log" "FAULT_INJECTED_AT_OUTBOX_STAGE" "项1b: 故障发生在 Outbox 写入阶段"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$T1' AND task_seq=2\")\" = 0 ]" "项1b: event_record 无 seq=2 残留"
assert "[ \"\$(PQ \"SELECT last_task_seq FROM m2.task_record WHERE task_id='$T1'\")\" = 1 ]" "项1b: task_record 回滚（last_task_seq=1）"
assert "[ \"\$(PQ \"SELECT applied_seq FROM m2.task_projection WHERE task_id='$T1'\")\" = 1 ]" "项1b: task_projection 回滚（applied_seq=1）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.idempotency_record WHERE actor_id='agent-1' AND idempotency_key='key-i1-fault'\")\" = 0 ]" "项1b: idempotency_record 无残留"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$T1' AND payload->>'event_type'='TASK_SUBMITTED'\")\" = 0 ]" "项1b: transactional_outbox 无故障事件残留（仅 setup 合法 TASK_CREATED）"
# 回滚干净后，同一 expected=1 的正常写入必须能成功（证明无脏状态）
P -c "SELECT m2.write_task_event('submit','$T1','agent-1','key-i1-ok','fp-ok','TASK_SUBMITTED',NULL,'SUBMITTED',1)" > $L/item1b-after.log 2>&1
assert "[ $? -eq 0 ] && PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$T1' AND task_seq=2\" | grep -q 1" "项1b: 回滚干净——同序号正常写入随后成功"

emit_item_status 1
finish "ITEM1"
