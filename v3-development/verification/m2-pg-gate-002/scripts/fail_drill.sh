#!/bin/bash
# fail_drill.sh R4 — H-PG-002-R4：总控输入完整性与唯一性校验的四类失败注入演练
# 全部喂给 run_all.sh report 子模式（与正常路径完全相同的汇总逻辑），逐场景断言预期行为：
#   场景1 正常 14 项          -> 按真实三态汇总（12 PASS + 2 PARTIAL -> OVERALL: PARTIAL, exit 0）
#   场景2 重复 item4（同态）   -> FAIL(DUP)，OVERALL: FAIL + exit 1
#   场景3 出现 item15（未知项）-> FAIL(UNKNOWN_ITEM)，OVERALL: FAIL + exit 1
#   场景4 item4 同时 PASS+FAIL -> FAIL(DUP+CONFLICT)（冲突状态不采纳任何一条），exit 1
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs
OUT="$L/GATE-002-R4-FAILDRILL.log"
: > "$OUT"
FAILS=0

run_scenario() { # run_scenario <标签> <results文件>：输出归档到 OUT，返回实际 exit 码
    local label="$1" f="$2"
    echo "########## SCENARIO $label (file=$f) ##########" >> "$OUT"
    bash "$GATE/scripts/run_all.sh" report "$f" >> "$OUT" 2>&1
    echo "actual_exit=$?" >> "$OUT"
}

# --- 基准数据：正常 14 项（真实三态 12 PASS + 项8/11 PARTIAL）---
cat > "$L/r4drill-s1.txt" << 'EOF'
ITEMSTATUS 1=PASS
ITEMSTATUS 2=PASS
ITEMSTATUS 3=PASS
ITEMSTATUS 4=PASS
ITEMSTATUS 5=PASS
ITEMSTATUS 6=PASS
ITEMSTATUS 7=PASS
ITEMSTATUS 8=PARTIAL
ITEMSTATUS 9=PASS
ITEMSTATUS 10=PASS
ITEMSTATUS 11=PARTIAL
ITEMSTATUS 12=PASS
ITEMSTATUS 13=PASS
ITEMSTATUS 14=PASS
EOF

# --- 场景 1：正常 14 项 ---
run_scenario "1-normal-14" "$L/r4drill-s1.txt"
S1_RC=$(sed -n '/SCENARIO 1-normal-14/,/SCENARIO 2/p' "$OUT" | grep '^actual_exit=' | tail -1 | cut -d= -f2)
sed -n '/SCENARIO 1-normal-14/,/SCENARIO 2/p' "$OUT" | grep -q "OVERALL: PARTIAL" && [ "$S1_RC" = "0" ] \
    && echo "S1 PASS: 正常 14 项按真实三态汇总（OVERALL: PARTIAL, exit 0）" || { echo "S1 FAIL"; FAILS=$((FAILS+1)); }

# --- 场景 2：重复 item4（同态重复，raw=15 条）---
sed 's/^ITEMSTATUS 4=PASS$/ITEMSTATUS 4=PASS\nITEMSTATUS 4=PASS/' "$L/r4drill-s1.txt" > "$L/r4drill-s2.txt"
run_scenario "2-dup-item4" "$L/r4drill-s2.txt"
S2_RC=$(sed -n '/SCENARIO 2-dup-item4/,/SCENARIO 3/p' "$OUT" | grep '^actual_exit=' | tail -1 | cut -d= -f2)
sed -n '/SCENARIO 2-dup-item4/,/SCENARIO 3/p' "$OUT" | grep -q "FAIL(DUP x2 same-state)" && [ "$S2_RC" = "1" ] \
    && sed -n '/SCENARIO 2-dup-item4/,/SCENARIO 3/p' "$OUT" | grep -q "raw record count 15 != 14" \
    && echo "S2 PASS: 重复 item4 -> FAIL(DUP)，raw=15 违规识别，exit 1" || { echo "S2 FAIL"; FAILS=$((FAILS+1)); }

# --- 场景 3：出现未知项号 item15 ---
cat "$L/r4drill-s1.txt" > "$L/r4drill-s3.txt"; echo "ITEMSTATUS 15=PASS" >> "$L/r4drill-s3.txt"
run_scenario "3-unknown-item15" "$L/r4drill-s3.txt"
S3_RC=$(sed -n '/SCENARIO 3-unknown-item15/,/SCENARIO 4/p' "$OUT" | grep '^actual_exit=' | tail -1 | cut -d= -f2)
sed -n '/SCENARIO 3-unknown-item15/,/SCENARIO 4/p' "$OUT" | grep -q "FAIL(UNKNOWN_ITEM)" && [ "$S3_RC" = "1" ] \
    && echo "S3 PASS: 未知项 item15 -> FAIL(UNKNOWN_ITEM)，exit 1" || { echo "S3 FAIL"; FAILS=$((FAILS+1)); }

# --- 场景 4：item4 同时 PASS 与 FAIL（状态冲突）---
sed 's/^ITEMSTATUS 4=PASS$/ITEMSTATUS 4=PASS\nITEMSTATUS 4=FAIL/' "$L/r4drill-s1.txt" > "$L/r4drill-s4.txt"
run_scenario "4-conflict-item4" "$L/r4drill-s4.txt"
S4_RC=$(sed -n '/SCENARIO 4-conflict-item4/,$p' "$OUT" | grep '^actual_exit=' | tail -1 | cut -d= -f2)
sed -n '/SCENARIO 4-conflict-item4/,$p' "$OUT" | grep -q "FAIL(DUP x2 CONFLICT states:" && sed -n '/SCENARIO 4-conflict-item4/,$p' "$OUT" | grep -q "PASS" && sed -n '/SCENARIO 4-conflict-item4/,$p' "$OUT" | grep -q "FAIL" && [ "$S4_RC" = "1" ] \
    && echo "S4 PASS: item4 状态冲突 -> FAIL(DUP+CONFLICT)（未采纳首条也未采纳末条），exit 1" || { echo "S4 FAIL"; FAILS=$((FAILS+1)); }

echo "FAILDRILL SUMMARY: $FAILS scenario failures (0 = all four scenarios behaved as specified)" >> "$OUT"
if [ "$FAILS" -eq 0 ]; then
    echo "R4-FAILDRILL: PASS — 四类场景全部符合预期（总控输入完整性校验真实生效）"
    exit 0
fi
echo "R4-FAILDRILL: FAIL — $FAILS 个场景未达预期，见 $OUT"
exit 1
