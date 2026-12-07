#!/bin/bash
# 项 3/5/7/9/14 在 002 库重跑核心断言（架构要求：自测汇总不作为独立证据，此处提供可复跑脚本）
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }
AP() { psql -h 127.0.0.1 -p 5435 -U m2_app2 -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }

T3=22222222-4444-1111-1111-111111111111
P -c "SELECT m2.create_task_tx('$T3','item3-5-7-9','agent-3','key-i3','fp-i3')" > $L/item3-setup.log 2>&1
P -c "SELECT m2.write_task_event('submit','$T3','agent-3','key-i3-s1','fp-i3-s1','TASK_SUBMITTED',NULL,'SUBMITTED',1)" > $L/item3-step.log 2>&1; RCSET=$?
assert "[ $RCSET -eq 0 ]" "setup: 基线任务+首事件写入"

set_item_scope 3
# --- 项 3：UNIQUE(task_id, task_seq) ---
AP -c "INSERT INTO m2.event_record(event_id,task_id,task_seq,event_type,new_status,actor_id) VALUES (gen_random_uuid(),'$T3',1,'DUPLICATE','SUBMITTED','agent-3')" > $L/item3-dup.log 2>&1; RC3=$?
assert "[ $RC3 -ne 0 ] && grep -q 'uq_event_task_seq' $L/item3-dup.log" "项3: 直插重复 (task_id,task_seq) 被 UNIQUE 约束拒绝"

set_item_scope 5
# --- 项 5：请求指纹校验（同接口同任务同键、不同指纹）---
P -c "SELECT m2.write_task_event('submit','$T3','agent-3','key-i3-s1','fp-DIFFERENT','TASK_APPROVED','\"SUBMITTED\"','APPROVED',2)" > $L/item5.log 2>&1
assert "grep -q 'IDEMPOTENCY_KEY_REUSED' $L/item5.log && ! grep -q '\"replayed\": *true' $L/item5.log" "项5: 同幂等键不同指纹拒绝（IDEMPOTENCY_KEY_REUSED）"

set_item_scope 7
# --- 项 7：投影一致性 = 事件历史末端 ---
PROJ=$(PQ "SELECT current_status||'@'||applied_seq FROM m2.task_projection WHERE task_id='$T3'")
TAIL=$(PQ "SELECT new_status||'@'||task_seq FROM m2.event_record WHERE task_id='$T3' ORDER BY task_seq DESC LIMIT 1")
assert "[ \"$PROJ\" = \"$TAIL\" ]" "项7: task_projection 与事件历史末端一致 ($PROJ)"

set_item_scope 9
# --- 项 9：真实事务终止（会话级故障）→ 全部回滚 ---
( P -c "BEGIN; INSERT INTO m2.event_record(event_id,task_id,task_seq,event_type,new_status,actor_id) VALUES (gen_random_uuid(),'$T3',2,'GHOST','APPROVED','agent-3'); SELECT pg_sleep(30);" > $L/item9-ghost.log 2>&1 ) &
GHOST=$!
sleep 3
BEFORE=$(PQ "SELECT count(*) FROM m2.event_record WHERE task_id='$T3'")
PID=$(PQ "SELECT pid FROM pg_stat_activity WHERE datname='m2gate2' AND query LIKE '%GHOST%' LIMIT 1")
PQ "SELECT pg_terminate_backend($PID)" > $L/item9-terminate.log 2>&1
wait $GHOST 2>/dev/null
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$T3'\")\" = \"$BEFORE\" ]" "项9: 会话被强制终止后未提交写入全部回滚（无 GHOST 事件残留）"

set_item_scope "6 14"
# --- 项 14：权限边界（应用角色提权全部拒绝）；项 6 事件追加保护由同段 UPDATE/DELETE 拦截断言支撑 ---
AP -c "CREATE TABLE m2.evil(x int)" > $L/item14-ddl.log 2>&1; RC14A=$?
assert "[ $RC14A -ne 0 ]" "项14: m2_app2 DDL 被拒绝"
AP -c "SELECT * FROM m2.audit_log" > $L/item14-audit.log 2>&1; RC14B=$?
assert "[ $RC14B -ne 0 ]" "项14: m2_app2 读审计表被拒绝"
AP -c "UPDATE m2.event_record SET actor_id='tamper' WHERE task_id='$T3'" > $L/item14-update.log 2>&1
AP -c "DELETE FROM m2.event_record WHERE task_id='$T3'" > $L/item14-delete.log 2>&1
assert "[ \"\$(PQ \"SELECT DISTINCT actor_id FROM m2.event_record WHERE task_id='$T3' ORDER BY 1\")\" = \"agent-3\" ]" "项14: UPDATE/DELETE 事件被追加保护拦截（历史零篡改）"

emit_item_status 3
emit_item_status 5
emit_item_status 6
emit_item_status 7
emit_item_status 9
emit_item_status 14
finish "ITEMS_3_5_7_9_14"
