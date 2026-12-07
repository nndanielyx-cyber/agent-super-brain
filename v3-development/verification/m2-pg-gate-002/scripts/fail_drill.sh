#!/bin/bash
# fail_drill.sh — H-PG-002-R3 失败注入演练：验证总控的 FAIL 路径真实工作（非纸上规则）
# 方法：构造含「注入 FAIL 项 + 缺项」的假 results 文件，喂给 run_all.sh report 子模式
#       （与正常路径完全相同的汇总/计数/退出码逻辑），断言 OVERALL: FAIL 且 exit 1。
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs

# 假数据：14 项中 item2 注入 FAIL，item5/item7/item9 缺失（模拟脚本崩溃缺项），其余 PASS/PARTIAL
cat > "$L/faildrill-results.txt" << 'EOF'
ITEMSTATUS 1=PASS
ITEMSTATUS 2=FAIL
ITEMSTATUS 3=PASS
ITEMSTATUS 4=PASS
ITEMSTATUS 6=PASS
ITEMSTATUS 8=PARTIAL
ITEMSTATUS 10=PASS
ITEMSTATUS 11=PARTIAL
ITEMSTATUS 12=PASS
ITEMSTATUS 13=PASS
ITEMSTATUS 14=PASS
EOF

bash "$GATE/scripts/run_all.sh" report "$L/faildrill-results.txt" > "$L/GATE-002-R3-FAILDRILL.log" 2>&1
RC=$?
echo "drill exit code: $RC" | tee -a "$L/GATE-002-R3-FAILDRILL.log"
if [ "$RC" -eq 1 ] && grep -q "GATE-002 OVERALL: FAIL" "$L/GATE-002-R3-FAILDRILL.log" \
   && grep -q "missing item statuses: 5 7 9" "$L/GATE-002-R3-FAILDRILL.log"; then
    echo "FAILDRILL: PASS — 注入 FAIL 与缺项均被如实识别，OVERALL: FAIL + exit 1（总控失败路径真实生效）"
    exit 0
fi
echo "FAILDRILL: FAIL — 总控未正确进入 FAIL 路径（exit=${RC}），见 $L/GATE-002-R3-FAILDRILL.log"
exit 1
