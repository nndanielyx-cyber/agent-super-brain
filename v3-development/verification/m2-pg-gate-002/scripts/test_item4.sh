#!/bin/bash
# 项 4（H-PG-001）：create_task 并发幂等——不同 task_id + 同创建幂等键 + 同指纹
#   4a 顺序重放 / 4b 并发竞态（唯一约束真正生效+冲突恢复）/ 4c 同键不同指纹拒绝 / 4d 约束直插证据
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

TA=22222222-3333-aaaa-1111-111111111111   # 候选 A 的 task_id
TB=22222222-3333-aaaa-2222-111111111111   # 候选 B 的 task_id（不同）
KEY="key-create-race-001"; FP="fp-create-race-001"; ACTOR="agent-4"

# --- 4a：顺序重放（同 task_id 同键第二次调用命中幂等记录恢复原响应）---
P -c "SELECT m2.create_task_tx('$TA','item4-base','$ACTOR','$KEY','$FP')" > $L/item4a-first.log 2>&1
assert "[ $? -eq 0 ] && grep -q '\"status\": *\"CREATED\"' $L/item4a-first.log" "项4a: 首次创建成功"
P -c "SELECT m2.create_task_tx('$TA','item4-base','$ACTOR','$KEY','$FP')" > $L/item4a-replay.log 2>&1
assert "[ $? -eq 0 ] && grep -q '\"replayed\": *true' $L/item4a-replay.log" "项4a: 顺序同键重放返回 replayed=true（恢复原响应，不重复创建）"

# --- 4b：并发竞态——两个不同 task_id、同创建幂等键、同指纹，同时发起 ---
( P -c "SELECT m2.create_task_tx('$TA','item4-raceA','$ACTOR','$KEY','$FP')" > $L/item4b-A.log 2>&1 ) &
PA=$!
( P -c "SELECT m2.create_task_tx('$TB','item4-raceB','$ACTOR','$KEY','$FP')" > $L/item4b-B.log 2>&1 ) &
PB=$!
wait $PA; wait $PB
# 恰好 1 个任务获胜创建（TA 或 TB 二选一存在于 task_record）
WIN=$(PQ "SELECT CASE WHEN EXISTS(SELECT 1 FROM m2.task_record WHERE task_id='$TA') THEN '$TA' ELSE '$TB' END")
LOSE=$([ "$WIN" = "$TA" ] && echo "$TB" || echo "$TA")
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TA','$TB')\")\" = 1 ]" "项4b: 两个不同 task_id 并发同创建键——恰好 1 个任务被创建"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id IN ('$TA','$TB') AND event_type='TASK_CREATED'\")\" = 1 ]" "项4b: 全部候选中恰好 1 条 TASK_CREATED 首事件"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.idempotency_record WHERE scope='create' AND actor_id='$ACTOR' AND idempotency_key='$KEY'\")\" = 1 ]" "项4b: scope='create' 幂等记录恰 1 条（uq_idem_create 生效）"
assert "[ \"\$(PQ \"SELECT response_snapshot->>'task_id' FROM m2.idempotency_record WHERE scope='create' AND idempotency_key='$KEY'\")\" = \"$WIN\" ]" "项4b: 原响应快照记录的是获胜 task_id"
# 落败请求必须恢复同一原响应（replayed=true 且 response.task_id=获胜者）
LO_LOG=$([ "$LOSE" = "$TA" ] && echo $L/item4b-A.log || echo $L/item4b-B.log)
WIN_LOG=$([ "$WIN"  = "$TA" ] && echo $L/item4b-A.log || echo $L/item4b-B.log)
assert_log "$LO_LOG" '"replayed": *true' "项4b: 落败请求返回 replayed=true（走 H-D6-001 冲突恢复路径）"
assert_log "$LO_LOG" "\"$WIN\"" "项4b: 落败请求恢复的响应指向获胜 task_id（同一原结果）"
assert_log "$WIN_LOG" '"status": *"CREATED"' "项4b: 获胜请求正常返回 CREATED"
# 落败 task_id 无任何残留
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$LOSE'\")\" = 0 ]" "项4b: 落败 task_id 无事件残留"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_projection WHERE task_id='$LOSE'\")\" = 0 ]" "项4b: 落败 task_id 无投影残留"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$LOSE'\")\" = 0 ]" "项4b: 落败 task_id 无 Outbox 残留"

# --- 4c：同键不同指纹 → IDEMPOTENCY_KEY_REUSED ---
TC=22222222-3333-aaaa-3333-111111111111
P -c "SELECT m2.create_task_tx('$TC','item4-fp','$ACTOR','$KEY','fp-DIFFERENT')" > $L/item4c.log 2>&1; RC4C=$?
assert "[ $RC4C -eq 0 ] && grep -q 'IDEMPOTENCY_KEY_REUSED' $L/item4c.log && ! grep -q '\"replayed\": *true' $L/item4c.log" "项4c: 同创建键不同指纹被拒绝（IDEMPOTENCY_KEY_REUSED，不恢复不创建）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$TC'\")\" = 0 ]" "项4c: 指纹不符的请求未创建任何任务"

# --- 4d：约束直插证据——以应用角色绕过函数直插重复 scope='create' 行必须被索引拒绝 ---
psql -h 127.0.0.1 -p 5435 -U m2_app2 -d m2gate2 -v ON_ERROR_STOP=1 \
  -c "INSERT INTO m2.idempotency_record(operation_id,interface_name,task_id,scope,actor_id,idempotency_key,request_fingerprint,operation_status) VALUES (gen_random_uuid(),'create_task',NULL,'create','$ACTOR','$KEY','fp-direct','COMPLETED')" \
  > $L/item4d-dup.log 2>&1; RC4D=$?
assert "[ $RC4D -ne 0 ] && grep -q 'uq_idem_create' $L/item4d-dup.log" "项4d: 直插重复创建键被 uq_idem_create 拒绝（SQLSTATE 23505，约束独立于应用函数生效）"

finish "ITEM4"
