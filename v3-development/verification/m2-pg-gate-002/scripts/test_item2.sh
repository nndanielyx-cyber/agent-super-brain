#!/bin/bash
# 项 2 + 2b（H-PG-005）：确定性行锁等待证据（pg_stat_activity / pg_locks 实测）+ 过期请求锁后拒绝
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts
source $S/lib.sh
set_item_scope 2
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

T2=22222222-2222-1111-1111-111111111111
P -c "SELECT m2.create_task_tx('$T2','item2-base','agent-2','key-i2','fp-i2')" > $L/item2-setup.log 2>&1
assert "PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$T2'\" | grep -q 1" "setup: 基线任务创建成功"

# --- 2b：写者 A 显式持 TaskRecord 行锁并挂住 8 秒 ---
( P -c "BEGIN; SELECT last_task_seq FROM m2.task_record WHERE task_id='$T2' FOR UPDATE; SELECT pg_sleep(8); ROLLBACK;" \
  > $L/item2-writerA.log 2>&1 ) &
A_PID=$!
sleep 2
# 写者 B：同任务写事件（expected_task_seq=0，任务实际 seq=1 → 过期），此刻必须阻塞在 A 的事务锁上
( P -c "SELECT m2.write_task_event('submit','$T2','agent-2','key-i2-lock','fp-lock','TASK_SUBMITTED',NULL,'SUBMITTED',0)" \
  > $L/item2-writerB.log 2>&1; echo $? > $L/item2-writerB.exit ) &
B_PID=$!
sleep 3
# B 尚未结束（被阻塞）即为锁等待证据之一
B_RUNNING=$(kill -0 $B_PID 2>/dev/null && echo yes || echo no)
# 确定性证据 1：pg_stat_activity 中 B 的 wait_event_type=Lock / wait_event=transactionid
PQ "SELECT DISTINCT wait_event_type || '/' || wait_event FROM pg_stat_activity
    WHERE datname='m2gate2' AND wait_event_type='Lock' AND query LIKE '%write_task_event%'" \
  > $L/item2-lockwait-activity.txt 2>&1
assert_log "$L/item2-lockwait-activity.txt" "Lock/transactionid" "项2b: pg_stat_activity 实测 B 等待 A 的事务锁（Lock/transactionid）"
# 确定性证据 2：pg_locks 中 B 存在 granted=false 的行锁请求
PQ "SELECT count(*) FROM pg_locks WHERE NOT granted AND locktype='transactionid'" > $L/item2-lockwait-pglocks.txt 2>&1
assert "[ \"\$(cat $L/item2-lockwait-pglocks.txt)\" -ge 1 ]" "项2b: pg_locks 实测存在未授予的锁请求（granted=false）"
assert "[ \"$B_RUNNING\" = \"yes\" ]" "项2b: B 在 A 持锁期间确实处于阻塞状态（进程未结束）"

# 释放 A（pg_sleep 到期自然结束），B 获锁后按最新序号校验 → 过期 expected=1 应被拒绝
wait $A_PID 2>/dev/null
wait $B_PID 2>/dev/null
assert "[ \"\$(cat $L/item2-writerB.exit)\" -ne 0 ]" "项2b: B 获锁后因序号过期被拒绝（expected=1 vs actual=1→冲突）"
assert_log "$L/item2-writerB.log" "TASK_SEQUENCE_CONFLICT" "项2b: B 拒绝原因为 TASK_SEQUENCE_CONFLICT（锁内重读序号生效）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.event_record WHERE task_id='$T2'\")\" = 1 ]" "项2b: 该任务仍只有 1 条事件（B 未写入）"

emit_item_status 2
finish "ITEM2"
