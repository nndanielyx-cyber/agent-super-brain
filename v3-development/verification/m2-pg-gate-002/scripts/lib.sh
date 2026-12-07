# lib.sh — H-PG-002 修复：统一断言与退出码控制
# 用法：脚本 source 本文件，断言用 assert <命令> <描述>；结尾调 finish <项名>。
FAIL_COUNT=0
PASS_COUNT=0

assert() { # assert <shell命令（测试条件，返回0为真）> <描述>
    local cond="$1" desc="$2"
    if eval "$cond" >/dev/null 2>&1; then
        echo "  PASS: $desc"; PASS_COUNT=$((PASS_COUNT+1))
    else
        echo "  FAIL: $desc"; FAIL_COUNT=$((FAIL_COUNT+1))
    fi
}

assert_log() { # assert_log <日志文件> <grep模式> <描述>
    local log="$1" pat="$2" desc="$3"
    if grep -q "$pat" "$log" 2>/dev/null; then
        echo "  PASS: $desc"; PASS_COUNT=$((PASS_COUNT+1))
    else
        echo "  FAIL: $desc"; FAIL_COUNT=$((FAIL_COUNT+1))
    fi
}

finish() { # finish <项标签>
    local item="$1"
    echo "SUMMARY[$item]: pass=$PASS_COUNT fail=$FAIL_COUNT"
    if [ "$FAIL_COUNT" -gt 0 ]; then
        echo "OVERALL[$item]: FAIL"; exit 1
    fi
    echo "OVERALL[$item]: PASS"; exit 0
}
