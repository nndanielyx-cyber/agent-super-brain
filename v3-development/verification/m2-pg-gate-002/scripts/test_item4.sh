#!/bin/bash
# 项 4 R2（H-PG-001-R2）：4a 与 4b 幂等键完全隔离；4b 用时间戳同步屏障保证两事务同时进入竞态窗口；
# 断言双向响应：恰一个 replayed=false（正常创建）+ 一个 replayed=true（冲突恢复）；4c/4d 保留。
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

TA=22222222-3333-aaaa-1111-111111111111
TB=22222222-3333-aaaa-2222-111111111111
TD=22222222-3333-bbbb-1111-111111111111
TE=22222222-3333-bbbb-2222-111111111111
TF=22222222-3333-cccc-1111-111111111111
KEY_A="key-create-seq-4a-001"; FP_A="fp-create-seq-4a"
KEY_RACE="key-create-race-4b-001"; FP_RACE="fp-create-race-4b"; ACTOR="agent-4"

# --- 4a：顺序创建+重放（键 KEY_A，与 4b 完全隔离）---
P -c "SELECT m2.create_task_tx('$TA','item4-base','$ACTOR','$KEY_A','$FP_A')" > $L/item4a-first.log 2>&1; RC_A1=$?
assert "[ $RC_A1 -eq 0 ] && grep -q '\"replayed\": *false' $L/item4a-first.log" "项4a: 首次创建成功（replayed=false）"
P -c "SELECT m2.create_task_tx('$TA','item4-base','$ACTOR','$KEY_A','$FP_A')" > $L/item4a-replay.log 2>&1
assert "grep -q '\"replayed\": *true' $L/item4a-replay.log" "项4a: 顺序同键重放 replayed=true（恢复原响应）"

# --- 4b R2：真并发竞态（键 KEY_RACE 全新；同步屏障）---
# 前置：确认竞态键在库中完全不存在（4a 污染问题修正）
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.idempotency_record WHERE actor_id='$ACTOR' AND idempotency_key='$KEY_RACE'\")\" = 0 ]" "项4b 前置: 竞态幂等键 KEY_RACE 不存在（与 4a 完全隔离）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TA','$TB')\")\" = 1 ]" "项4b 前置: 仅 4a 的 TA 存在"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TD','$TE')\")\" = 0 ]" "项4b 前置: 4b 两个 task_id（TD/TE）均不存在（与 4a 完全隔离）"
# 时间戳同步屏障：两进程自旋等待同一 epoch 再同时发射（保证竞态窗口重叠）
BARRIER=$(( $(date +%s) + 3 ))
runner() {
    local tid="$1" out="$2"
    (
        while [ "$(date +%s)" -lt "$BARRIER" ]; do sleep 0.05; done
        psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 \
          -c "SELECT m2.create_task_tx('$tid','item4-race','$ACTOR','$KEY_RACE','$FP_RACE')" > "$out" 2>&1
        echo $$ > "${out%.log}.done"
    ) &
}
echo "barrier_epoch=$BARRIER" > $L/item4b-barrier.txt
runner "$TD" "$L/item4b-A.log"
runner "$TE" "$L/item4b-B.log"
wait
assert_log "$L/item4b-barrier.txt" "barrier_epoch" "项4b: 同步屏障记录（两请求同一 epoch 并发发射）"
# 双向响应断言：恰一个 replayed=false（获胜创建）+ 一个 replayed=true（冲突恢复）
A_FALSE=$(grep -c '"replayed": *false' $L/item4b-A.log 2>/dev/null); A_FALSE=${A_FALSE:-0}
B_FALSE=$(grep -c '"replayed": *false' $L/item4b-B.log 2>/dev/null); B_FALSE=${B_FALSE:-0}
A_TRUE=$(grep -c '"replayed": *true' $L/item4b-A.log 2>/dev/null); A_TRUE=${A_TRUE:-0}
B_TRUE=$(grep -c '"replayed": *true' $L/item4b-B.log 2>/dev/null); B_TRUE=${B_TRUE:-0}
assert "[ $(( (A_FALSE==1 && B_TRUE==1) || (B_FALSE==1 && A_TRUE==1) )) -eq 1 ]" "项4b R2核心: 双向响应成立——恰一个 replayed=false（A:${A_FALSE}/B:${B_FALSE}）+ 一个 replayed=true（A:${A_TRUE}/B:${B_TRUE}）"
WIN=$([ $A_FALSE -eq 1 ] && echo "$TD" || echo "$TE")
LOSE=$([ "$WIN" = "$TD" ] && echo "$TE" || echo "$TD")
WIN_LOG=$([ "$WIN" = "$TA" ] && echo $L/item4b-A.log || echo $L/item4b-B.log)
LO_LOG=$([ "$LOSE" = "$TA" ] && echo $L/item4b-A.log || echo $L/item4b-B.log)
assert_log "$WIN_LOG" '"status": *"CREATED"' "项4b: 获胜请求正常返回 CREATED（完整创建响应）"
assert_log "$LO_LOG" "\"$WIN\"" "项4b: 落败请求恢复的响应指向获胜 task_id（同一原结果，非伪造）"
# 唯一性：恰 1 任务 / 1 首事件 / 1 条创建域幂等记录
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TA','$TB')\")\" = 1 ]" "项4b R2: 真并发下恰好 1 个任务被创建"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id IN ('$TD','$TE') AND event_type='TASK_CREATED'\")\" = 1 ]" "项4b R2: 恰好 1 条 TASK_CREATED 首事件"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.idempotency_record WHERE scope='create' AND actor_id='$ACTOR' AND idempotency_key='$KEY_RACE'\")\" = 1 ]" "项4b R2: scope='create' 幂等记录恰 1 条（并发下唯一约束生效）"
assert "[ \"\$(PQ \"SELECT response_snapshot->>'task_id' FROM m2.idempotency_record WHERE scope='create' AND idempotency_key='$KEY_RACE'\")\" = \"$WIN\" ]" "项4b R2: 原响应快照记录获胜 task_id"
# 落败方零残留
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$LOSE'\")\" = 0 ]" "项4b: 落败 task_id 无事件残留"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_projection WHERE task_id='$LOSE'\")\" = 0 ]" "项4b: 落败 task_id 无投影残留"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$LOSE'\")\" = 0 ]" "项4b: 落败 task_id 无 Outbox 残留"

# --- 4c：同竞态键不同指纹 → IDEMPOTENCY_KEY_REUSED ---
P -c "SELECT m2.create_task_tx('$TF','item4-fp','$ACTOR','$KEY_RACE','fp-DIFFERENT')" > $L/item4c.log 2>&1; RC4C=$?
assert "[ $RC4C -eq 0 ] && grep -q 'IDEMPOTENCY_KEY_REUSED' $L/item4c.log && ! grep -q '\"replayed\": *true' $L/item4c.log" "项4c: 同创建键不同指纹被拒绝（IDEMPOTENCY_KEY_REUSED）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$TF'\")\" = 0 ]" "项4c: 指纹不符的请求未创建任何任务"

# --- 4d：约束直插证据（应用角色绕过函数）---
psql -h 127.0.0.1 -p 5435 -U m2_app2 -d m2gate2 -v ON_ERROR_STOP=1 \
  -c "INSERT INTO m2.idempotency_record(operation_id,interface_name,task_id,scope,actor_id,idempotency_key,request_fingerprint,operation_status) VALUES (gen_random_uuid(),'create_task',NULL,'create','$ACTOR','$KEY_RACE','fp-direct','COMPLETED')" \
  > $L/item4d-dup.log 2>&1; RC4D=$?
assert "[ $RC4D -ne 0 ] && grep -q 'uq_idem_create' $L/item4d-dup.log" "项4d: 直插重复创建键被 uq_idem_create 拒绝（SQLSTATE 23505）"

finish "ITEM4"
