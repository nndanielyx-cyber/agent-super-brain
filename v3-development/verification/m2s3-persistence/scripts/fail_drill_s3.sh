#!/usr/bin/env bash
# S3 失败注入演练：证明统一事务写入在异常路径 fail closed、无部分提交。
# 场景：
#   1. stale_seq      : 错误 expected_task_seq -> 拒绝且零事件追加
#   2. fp_mismatch    : 同幂等键不同指纹 -> 拒绝且零事件追加
#   3. audit_bypass   : app 直读 audit_log -> 拒绝
#   4. idem_direct    : app 直读/直写幂等表 -> 拒绝（只能经受控函数）
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EVID="${S3_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
PGH=127.0.0.1 PGP=5437 DB=m2s3
APPURL="postgresql://m2_app2@${PGH}:${PGP}/${DB}?sslmode=disable"
ADMINURL="postgresql://m2_admin@${PGH}:${PGP}/${DB}?sslmode=disable"
S3PY="S3_DB=$DB python3 $ROOT/lib/m2_client.py"
RESULT=PASS FAILS=0

log() { echo "$@" | tee -a "$EVID/fail-drill-s3-summary.log"; }
adm() { psql "$ADMINURL" -Atc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
check_drill() {
    local name="$1" truth="$2"
    if [ "$truth" = "true" ]; then log "  PASS: $name"
    else log "  FAIL: $name"; FAILS=$((FAILS+1)); RESULT=FAIL; fi
}

T=eeee9999-0000-1111-2222-333344445555
log "=== S3 FAIL-DRILL RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z') ==="

# 准备干净任务
base_events=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T'")
if [ "${base_events}" = "0" ]; then
  eval "$S3PY create_task '$T' 'faildrill' 'agent-s3' 'ck-fd-create' 'FP-FD-CREATE'" > "$EVID/fd-setup.log" 2>&1
fi
ev0=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T'")
log "SETUP events_before=$ev0"

# 场景 1：stale expected_task_seq
log "--- INJECT 1/4: stale expected_task_seq ---"
o1=$(eval "$S3PY write_event 'submit_task' '$T' 'agent-s3' 'ck-fd-stale' 'FP-FD' 'X' '{}' 'X' 99" 2>&1)
echo "$o1" > "$EVID/fd-1-stale.log"
ev1=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T'")
check_drill "stale seq rejected (TASK_SEQUENCE_CONFLICT)" "$(echo "$o1" | grep -q 'TASK_SEQUENCE_CONFLICT' && echo true || echo false)"
check_drill "stale seq appended zero events" "$([ "$ev1" = "$ev0" ] && echo true || echo false)"

# 场景 2：同幂等键不同指纹（先成功写一次）
log "--- INJECT 2/4: fingerprint mismatch ---"
eval "$S3PY write_event 'submit_task' '$T' 'agent-s3' 'ck-fd-fp' 'FP-ORIGINAL' 'SUBMIT' '{}' 'SUBMITTED' 1" > "$EVID/fd-2-setup.log" 2>&1
ev2a=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T'")
o2=$(eval "$S3PY write_event 'submit_task' '$T' 'agent-s3' 'ck-fd-fp' 'FP-TAMPERED' 'X' '{}' 'X' 1" 2>&1)
echo "$o2" > "$EVID/fd-2-mismatch.log"
ev2b=$(adm "SELECT count(*) FROM m2.event_record WHERE task_id='$T'")
check_drill "fingerprint mismatch rejected" "$(echo "$o2" | grep -q 'IDEMPOTENCY_KEY_REUSED' && echo true || echo false)"
check_drill "fingerprint mismatch appended zero events" "$([ "$ev2b" = "$ev2a" ] && echo true || echo false)"

# 场景 3：app 直读 audit_log
log "--- INJECT 3/4: app direct SELECT audit_log ---"
psql "$APPURL" -v ON_ERROR_STOP=1 -tAc "SELECT count(*) FROM m2.audit_log" > "$EVID/fd-3-audit.log" 2>&1
rc3=$?
check_drill "app SELECT audit_log rejected" "$([ "$rc3" -ne 0 ] && echo true || echo false)"

# 场景 4：app 直读幂等表
log "--- INJECT 4/4: app direct SELECT idempotency_record ---"
psql "$APPURL" -v ON_ERROR_STOP=1 -tAc "SELECT count(*) FROM m2.idempotency_record" > "$EVID/fd-4-idem.log" 2>&1
rc4=$?
check_drill "app direct SELECT idempotency rejected" "$([ "$rc4" -ne 0 ] && echo true || echo false)"

log "FAIL_DRILL_S3_RESULT=$RESULT"
log "FAIL_DRILL_S3_CHECKS_FAILED=$FAILS"
if [ "$FAILS" -gt 0 ]; then exit 1; fi
exit 0
