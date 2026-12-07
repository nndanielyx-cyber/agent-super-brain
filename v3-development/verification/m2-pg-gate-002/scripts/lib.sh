# lib.sh — R3：统一断言与退出码控制 + 项级作用域归因 + 14 项独立状态输出
# 用法：脚本 source 本文件；断言前 set_item_scope <项号（可多值，空格分隔）>；
#       断言用 assert <命令> <描述> / assert_log <日志> <模式> <描述>；
#       结尾 emit_item_status <项号> [默认态(默认PASS)]，再调 finish <项名>。
FAIL_COUNT=0
PASS_COUNT=0
CURRENT_ITEM=""
ITEMFAIL_LIST=" "   # 失败项列表，token 以空格分隔、首尾留空格便于整词匹配

set_item_scope() { CURRENT_ITEM="$1"; }

_record_fail() {
    local t
    for t in $CURRENT_ITEM; do
        case " $ITEMFAIL_LIST " in
            *" $t "*) ;;
            *) ITEMFAIL_LIST="$ITEMFAIL_LIST$t ";;
        esac
    done
}

item_failed() { # item_failed <项号> -> 0 表示该项存在失败断言
    case " $ITEMFAIL_LIST " in
        *" $1 "*) return 0;;
        *) return 1;;
    esac
}

assert() { # assert <shell命令（测试条件，返回0为真）> <描述>
    local cond="$1" desc="$2"
    if eval "$cond" >/dev/null 2>&1; then
        echo "  PASS: $desc"; PASS_COUNT=$((PASS_COUNT+1))
    else
        echo "  FAIL: $desc"; FAIL_COUNT=$((FAIL_COUNT+1)); _record_fail
    fi
}

assert_log() { # assert_log <日志文件> <grep模式> <描述>
    local log="$1" pat="$2" desc="$3"
    if grep -q "$pat" "$log" 2>/dev/null; then
        echo "  PASS: $desc"; PASS_COUNT=$((PASS_COUNT+1))
    else
        echo "  FAIL: $desc"; FAIL_COUNT=$((FAIL_COUNT+1)); _record_fail
    fi
}

emit_item_status() { # emit_item_status <项号> [默认态]：该项有失败断言则 FAIL，否则默认态（PASS 或 PARTIAL）
    local n="$1" def="${2:-PASS}" st
    if item_failed "$n"; then st=FAIL; else st="$def"; fi
    echo "ITEMSTATUS $n=$st"
}

finish() { # finish <项标签>
    local item="$1"
    echo "SUMMARY[$item]: pass=$PASS_COUNT fail=$FAIL_COUNT"
    if [ "$FAIL_COUNT" -gt 0 ]; then
        echo "OVERALL[$item]: FAIL"; exit 1
    fi
    echo "OVERALL[$item]: PASS"; exit 0
}
