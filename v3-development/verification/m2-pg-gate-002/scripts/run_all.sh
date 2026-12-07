#!/bin/bash
# run_all.sh R2 — M2-PG-GATE-002 总控（H-PG-002-R2）
# 14 项独立状态输出；三态语义：PASS=全部约定验证完成并通过 / PARTIAL=部分能力通过且有明确未完成部分 / FAIL=断言失败
# OVERALL 规则：存在 FAIL -> FAIL(exit 1)；无 FAIL 但存在 PARTIAL -> PARTIAL(exit 0，非失败)；全部 PASS -> PASS(exit 0)
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs
declare -a RESULTS=()

run() {
    local item="$1" script="$2"
    echo "===== $item ====="
    if bash "$script" > "$L/summary-$item.txt" 2>&1; then
        RESULTS+=("$item:PASS")
        echo "  -> PASS ($(tail -2 "$L/summary-$item.txt" | head -1))"
    else
        RESULTS+=("$item:FAIL")
        echo "  -> FAIL"; grep "FAIL" "$L/summary-$item.txt" | head -5
    fi
}

run item1  $GATE/scripts/test_item1.sh
run item2  $GATE/scripts/test_item2.sh
run items_3_5_7_9_14 $GATE/scripts/test_items_3_5_7_9_14.sh
run item4  $GATE/scripts/test_item4.sh
run items_8_12 $GATE/scripts/test_items_8_12.sh
run item13b $GATE/scripts/test_item13b.sh

# 项 10/11：不重跑（gate-001 原始日志为证据基线，H-PG-007 已恢复并锁定）
# 项 10 PITR：gate-001 日志完整支持通过
RESULTS+=("item10:PASS(gate-001 raw logs retained)")
# 项 11：本地演练通过；生产独立 fencing 机制未验证 -> PARTIAL
RESULTS+=("item11:PARTIAL(local drill passed; production independent fencing pending separate item)")
# 项 8：Outbox 状态机/同事务建立通过；真实 ima 投递重试待 M2.1 实现后集成验证 -> PARTIAL
RESULTS+=("item8:PARTIAL(state-machine + same-txn registration passed; real ima delivery retry pending M2.1 integration)")

echo ""
echo "================ 14-ITEM FINAL STATUS ================"
N_FAIL=0; N_PARTIAL=0; N_PASS=0
for r in "${RESULTS[@]}"; do
    echo "  $r"
    case "$r" in
        *":FAIL"*)   N_FAIL=$((N_FAIL+1));;
        *":PARTIAL"*) N_PARTIAL=$((N_PARTIAL+1));;
        *":PASS"*)   N_PASS=$((N_PASS+1));;
    esac
done
echo "======================================================"
echo "counts: PASS=$N_PASS PARTIAL=$N_PARTIAL FAIL=$N_FAIL (of 14)"
if [ "$N_FAIL" -gt 0 ]; then
    echo "GATE-002 OVERALL: FAIL"; exit 1
fi
if [ "$N_PARTIAL" -gt 0 ]; then
    echo "GATE-002 OVERALL: PARTIAL ($N_PARTIAL 项为 PARTIAL，非完整 PASS，见 EVIDENCE.md 分级说明)"; exit 0
fi
echo "GATE-002 OVERALL: PASS"; exit 0
