#!/bin/bash
# 项 4 R3（H-PG-001-R3）：4a 顺序创建+重放与 4b 完全隔离；4b 真并发竞态全部基于 TD/TE 断言；
# 日志路由固定映射（A 进程=TD、B 进程=TE，不再动态猜测）；竞态循环至两个方向均观测到并逐轮归档。
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
set_item_scope 4
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

TA=22222222-3333-aaaa-1111-111111111111
TB=22222222-3333-aaaa-2222-111111111111
TF=22222222-3333-cccc-1111-111111111111
KEY_A="key-create-seq-4a-001"; FP_A="fp-create-seq-4a"; ACTOR="agent-4"

# --- 4a：顺序创建+重放（键 KEY_A，与 4b 完全隔离）---
P -c "SELECT m2.create_task_tx('$TA','item4-base','$ACTOR','$KEY_A','$FP_A')" > $L/item4a-first.log 2>&1; RC_A1=$?
assert "[ $RC_A1 -eq 0 ] && grep -q '\"replayed\": *false' $L/item4a-first.log" "项4a: 首次创建成功（replayed=false）"
P -c "SELECT m2.create_task_tx('$TA','item4-base','$ACTOR','$KEY_A','$FP_A')" > $L/item4a-replay.log 2>&1
assert "grep -q '\"replayed\": *true' $L/item4a-replay.log" "项4a: 顺序同键重放 replayed=true（恢复原响应）"

# --- 4b R3：真并发竞态（每轮全新键+全新 task_id；同步屏障；双向方向覆盖）---
# 前置：4a 隔离状态确认
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TA','$TB')\")\" = 1 ]" "项4b 前置: 仅 4a 的 TA 存在（TB 不存在，4a 数据不影响 4b 断言对象）"

# 单轮竞态：$1=轮次。进程 A 固定用 task_id TD<R>，进程 B 固定用 TE<R>（固定映射，落败/获胜日志不再猜测）
race_round() {
    local R="$1"
    local TDR="22222222-3333-bbbb-${R}111-111111111111"
    local TER="22222222-3333-bbbb-${R}222-111111111111"
    local KEY_R="key-create-race-4b-r${R}"
    local LOGA="$L/item4b-r${R}-A.log" LOGB="$L/item4b-r${R}-B.log"

    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.idempotency_record WHERE actor_id='$ACTOR' AND idempotency_key='$KEY_R'\")\" = 0 ]" "项4b r$R 前置: 竞态键 $KEY_R 不存在（全新隔离）"
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TDR','$TER')\")\" = 0 ]" "项4b r$R 前置: 本轮两个 task_id（TD/TE）均不存在"

    local BARRIER=$(( $(date +%s) + 3 ))
    echo "barrier_epoch=$BARRIER round=$R TD=$TDR TE=$TER" > "$L/item4b-r${R}-barrier.txt"
    local pids=()
    (
        while [ "$(date +%s)" -lt "$BARRIER" ]; do sleep 0.05; done
        psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 \
          -c "SELECT m2.create_task_tx('$TDR','item4-race','$ACTOR','$KEY_R','fp-race-r$R')" > "$LOGA" 2>&1
    ) & pids+=($!)
    (
        while [ "$(date +%s)" -lt "$BARRIER" ]; do sleep 0.05; done
        psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 \
          -c "SELECT m2.create_task_tx('$TER','item4-race','$ACTOR','$KEY_R','fp-race-r$R')" > "$LOGB" 2>&1
    ) & pids+=($!)
    wait "${pids[@]}" 2>/dev/null

    # 双向响应断言：恰一个 replayed=false（获胜创建）+ 一个 replayed=true（冲突恢复）
    local A_FALSE B_FALSE A_TRUE B_TRUE
    A_FALSE=$(grep -c '"replayed": *false' "$LOGA" 2>/dev/null); A_FALSE=${A_FALSE:-0}
    B_FALSE=$(grep -c '"replayed": *false' "$LOGB" 2>/dev/null); B_FALSE=${B_FALSE:-0}
    A_TRUE=$(grep -c '"replayed": *true' "$LOGA" 2>/dev/null); A_TRUE=${A_TRUE:-0}
    B_TRUE=$(grep -c '"replayed": *true' "$LOGB" 2>/dev/null); B_TRUE=${B_TRUE:-0}
    assert "[ $(( (A_FALSE==1 && B_TRUE==1) || (B_FALSE==1 && A_TRUE==1) )) -eq 1 ]" "项4b r$R: 双向响应成立——恰一个 replayed=false（A:${A_FALSE}/B:${B_FALSE}）+ 一个 replayed=true（A:${A_TRUE}/B:${B_TRUE}）"

    # 固定映射路由：A 进程日志 ↔ TDR，B 进程日志 ↔ TER。获胜方 = replayed=false 所在进程的 task_id
    local WIN LOSE WIN_LOG LO_LOG
    if [ "$A_FALSE" = "1" ]; then
        WIN="$TDR"; LOSE="$TER"; WIN_LOG="$LOGA"; LO_LOG="$LOGB"
        echo "r$R direction: TD-wins (A created, B recovered)"
    else
        WIN="$TER"; LOSE="$TDR"; WIN_LOG="$LOGB"; LO_LOG="$LOGA"
        echo "r$R direction: TE-wins (B created, A recovered)"
    fi
    assert_log "$WIN_LOG" '"status": *"CREATED"' "项4b r$R: 获胜请求（task_id=${WIN}）正常返回 CREATED（完整创建响应）"
    assert_log "$LO_LOG" '"replayed": *true' "项4b r$R: 落败请求（task_id=${LOSE}）日志确有 replayed=true（冲突恢复路径）"
    assert_log "$LO_LOG" "$WIN" "项4b r$R: 落败请求恢复的响应指向获胜 task_id=${WIN}（同一原结果，非伪造）"

    # 唯一性：全部基于本轮 TD/TE（不再被 4a 数据代答）
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id IN ('$TDR','$TER')\")\" = 1 ]" "项4b r$R: 真并发下本轮恰好 1 个任务被创建（TD/TE 计数）"
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id IN ('$TDR','$TER') AND event_type='TASK_CREATED'\")\" = 1 ]" "项4b r$R: 恰好 1 条 TASK_CREATED 首事件"
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.idempotency_record WHERE scope='create' AND actor_id='$ACTOR' AND idempotency_key='$KEY_R'\")\" = 1 ]" "项4b r$R: scope='create' 幂等记录恰 1 条（并发下唯一约束生效）"
    assert "[ \"\$(PQ \"SELECT response_snapshot->>'task_id' FROM m2.idempotency_record WHERE scope='create' AND idempotency_key='$KEY_R'\")\" = \"$WIN\" ]" "项4b r$R: 原响应快照记录获胜 task_id"
    # 落败方零残留
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$LOSE'\")\" = 0 ]" "项4b r$R: 落败 task_id=$LOSE 无事件残留"
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_projection WHERE task_id='$LOSE'\")\" = 0 ]" "项4b r$R: 落败 task_id 无投影残留"
    assert "[ \"\$(PQ \"SELECT count(*) FROM m2.transactional_outbox WHERE task_id='$LOSE'\")\" = 0 ]" "项4b r$R: 落败 task_id 无 Outbox 残留"

    # 返回本轮方向：0=TD 胜（A），1=TE 胜（B）
    [ "$A_FALSE" = "1" ] && return 0 || return 1
}

DIR_TD=false; DIR_TE=false; R=0
while [ "$DIR_TD" = false ] || [ "$DIR_TE" = false ]; do
    R=$((R+1))
    if [ "$R" -gt 8 ]; then break; fi   # 上限保护：8 轮仍未覆盖双向则由下方断言如实 FAIL
    if race_round "$R"; then DIR_TD=true; else DIR_TE=true; fi
done
assert "[ $R -ge 2 ] && [ \"$DIR_TD\" = true ] && [ \"$DIR_TE\" = true ]" "项4b R3核心: 两个竞态方向均已观测并逐轮归档（共 $R 轮：TD-wins 与 TE-wins 各至少 1 轮，日志 item4b-r1..r$R-A/B.log）"

# --- 4c：同竞态键不同指纹 → IDEMPOTENCY_KEY_REUSED（用 r1 轮的键）---
P -c "SELECT m2.create_task_tx('$TF','item4-fp','$ACTOR','key-create-race-4b-r1','fp-DIFFERENT')" > $L/item4c.log 2>&1; RC4C=$?
assert "[ $RC4C -eq 0 ] && grep -q 'IDEMPOTENCY_KEY_REUSED' $L/item4c.log && ! grep -q '\"replayed\": *true' $L/item4c.log" "项4c: 同创建键不同指纹被拒绝（IDEMPOTENCY_KEY_REUSED）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$TF'\")\" = 0 ]" "项4c: 指纹不符的请求未创建任何任务"

# --- 4d：约束直插证据（应用角色绕过函数）---
psql -h 127.0.0.1 -p 5435 -U m2_app2 -d m2gate2 -v ON_ERROR_STOP=1 \
  -c "INSERT INTO m2.idempotency_record(operation_id,interface_name,task_id,scope,actor_id,idempotency_key,request_fingerprint,operation_status) VALUES (gen_random_uuid(),'create_task',NULL,'create','$ACTOR','key-create-race-4b-r1','fp-direct','COMPLETED')" \
  > $L/item4d-dup.log 2>&1; RC4D=$?
assert "[ $RC4D -ne 0 ] && grep -q 'uq_idem_create' $L/item4d-dup.log" "项4d: 直插重复创建键被 uq_idem_create 拒绝（SQLSTATE 23505）"

emit_item_status 4
finish "ITEM4"
