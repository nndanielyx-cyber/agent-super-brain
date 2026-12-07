#!/bin/bash
# run_all.sh R3 — M2-PG-GATE-002 总控（H-PG-002-R3）
# 14 项逐项独立三态输出：每个测试脚本通过 lib.sh 的 emit_item_status 输出 ITEMP 行，
# 总控逐行解析、不允许测试组冒充项状态；项 10/11 以 gate-001 证据基线单列。
# 三态语义：PASS=全部约定验证完成并通过 / PARTIAL=部分能力通过且有明确未完成部分 / FAIL=断言失败
# OVERALL 规则：存在 FAIL -> FAIL(exit 1)；无 FAIL 但存在 PARTIAL -> PARTIAL(exit 0)；全部 PASS -> PASS(exit 0)
# 计数纪律：逐项状态数必须恰为 14，缺项/多项按 FAIL 处理并 OVERALL FAIL。
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs
RESULTS_FILE="$L/results-R3.txt"

report() { # report <results文件（ITEMSTATUS 行）> —— 独立可复用（失败注入演练喂假数据走同一路径）
    local f="$1"
    local ALL="1 2 3 4 5 6 7 8 9 10 11 12 13 14"
    local n st N_PASS=0 N_PARTIAL=0 N_FAIL=0 MISSING=""
    echo "================ 14-ITEM FINAL STATUS (per-item) ================"
    for n in $ALL; do
        st=$(grep "^ITEMSTATUS $n=" "$f" 2>/dev/null | head -1 | cut -d= -f2)
        if [ -z "$st" ]; then
            st="FAIL(MISSING)"; MISSING="$MISSING $n"
        fi
        printf '  item%-3s %s\n' "$n" "$st"
        case "$st" in
            PASS)          N_PASS=$((N_PASS+1));;
            PARTIAL)       N_PARTIAL=$((N_PARTIAL+1));;
            FAIL*)         N_FAIL=$((N_FAIL+1));;
            *)             N_FAIL=$((N_FAIL+1));;   # 未知态一律按 FAIL 计
        esac
    done
    echo "================================================================="
    echo "counts: PASS=$N_PASS PARTIAL=$N_PARTIAL FAIL=$N_FAIL (must sum to 14)"
    if [ -n "$MISSING" ]; then
        echo "missing item statuses:$MISSING (treated as FAIL)"
    fi
    if [ $((N_PASS + N_PARTIAL + N_FAIL)) -ne 14 ]; then
        echo "GATE-002 OVERALL: FAIL (item count != 14)"; exit 1
    fi
    if [ "$N_FAIL" -gt 0 ]; then
        echo "GATE-002 OVERALL: FAIL"; exit 1
    fi
    if [ "$N_PARTIAL" -gt 0 ]; then
        echo "GATE-002 OVERALL: PARTIAL ($N_PARTIAL 项为 PARTIAL，非完整 PASS，见 EVIDENCE.md 分级说明)"; exit 0
    fi
    echo "GATE-002 OVERALL: PASS"; exit 0
}

# 子模式：report <file> —— 只做汇总，供失败注入演练复用同一路径
if [ "${1:-}" = "report" ]; then
    report "$2"
    exit $?
fi

run() { # run <脚本>：跑脚本并提取其 ITEMP 行（脚本崩溃时缺项由 report 如实标 FAIL）
    local script="$1"
    local name; name=$(basename "$script" .sh)
    echo "===== $name ====="
    if bash "$script" > "$L/summary-$name.txt" 2>&1; then
        echo "  -> script exit 0 ($(grep -c '^  PASS:' "$L/summary-$name.txt" 2>/dev/null || echo 0) assertions passed)"
    else
        echo "  -> script exit NONZERO (detail: logs/summary-$name.txt)"
    fi
    grep '^ITEMSTATUS ' "$L/summary-$name.txt" 2>/dev/null >> "$RESULTS_FILE" || true
}

rm -f "$RESULTS_FILE"
run $GATE/scripts/test_item1.sh
run $GATE/scripts/test_item2.sh
run $GATE/scripts/test_items_3_5_7_9_14.sh
run $GATE/scripts/test_item4.sh
run $GATE/scripts/test_items_8_12.sh
run $GATE/scripts/test_item13b.sh

# 项 10（PITR）/ 项 11（fencing）：不重跑，gate-001 原始日志为证据基线（H-PG-007 已恢复锁定）
echo "ITEMSTATUS 10=PASS" >> "$RESULTS_FILE"   # gate-001 raw logs: recovery stopping before commit of txn 817
echo "ITEMSTATUS 11=PARTIAL" >> "$RESULTS_FILE" # local drill passed; production independent fencing pending separate item

report "$RESULTS_FILE"
exit $?
