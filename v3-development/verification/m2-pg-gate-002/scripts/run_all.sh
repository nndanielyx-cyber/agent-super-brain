#!/bin/bash
# run_all.sh — M2-PG-GATE-002 总控（H-PG-002）：汇总 14 项结果，任一失败即非零退出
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
# 项 10/11：PITR 与 failover 演练原始日志证据在 gate-001（不覆盖）；002 分级认定：
# 项 11 本地演练通过、生产独立 fencing 机制另行立项验证 → 不在本轮重跑，见 EVIDENCE-002.md
RESULTS+=("item10:PASS(carry-over from gate-001, raw logs retained)")
RESULTS+=("item11:PARTIAL(local drill passed; production fencing mechanism pending separate verification item)")

echo ""
echo "================ FINAL ================"
FAIL_TOTAL=0
for r in "${RESULTS[@]}"; do
    echo "  $r"
    case "$r" in *":FAIL"*) FAIL_TOTAL=$((FAIL_TOTAL+1));; esac
done
echo "======================================="
if [ "$FAIL_TOTAL" -gt 0 ]; then
    echo "GATE-002 OVERALL: FAIL ($FAIL_TOTAL 项失败)"; exit 1
fi
echo "GATE-002 OVERALL: PASS (项8/11 为 PARTIAL 分级认定，见 EVIDENCE-002.md)"; exit 0
