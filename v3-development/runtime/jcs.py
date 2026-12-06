# -*- coding: utf-8 -*-
"""JCS — RFC 8785 (JSON Canonicalization Scheme) 实现。

范围：BrainHub v3 M1 指纹规范化（sha256-v2）的嵌套 JSON 序列化。
- 键排序：UTF-16 code unit 顺序（RFC 8785 §3.2.3）
- 数字：ECMAScript Number::toString（最短往返 + 十进制/指数格式规则），
  十进制区间为 -6 < n ≤ 21（n 为小数点位置），区间外用科学计数法
- 字符串：JSON 转义（ensure_ascii=False，保留非 ASCII 原字符）
- 拒收非有限数值（NaN / ±Infinity）
"""

import json
import math


class JcsError(ValueError):
    """输入不符合 RFC 8785 要求（如 NaN / Infinity）。"""


def _shortest_digits(f):
    """返回 ((digits, n), sign)：value = 0.<digits> × 10^n，digits 无前导/尾随零。

    Python repr(float) 即最短往返十进制（与 ECMAScript Ryū 同为最短表示），
    据此提取数字串与小数点位置 n。
    """
    s = repr(f)
    sign = s.startswith("-")
    if sign:
        s = s[1:]
    if "e" in s or "E" in s:
        mant, _, exp_s = s.replace("E", "e").partition("e")
        exp = int(exp_s)
    else:
        mant, exp = s, 0
    intpart, _, fracpart = mant.partition(".")
    p = len(intpart)                                    # 小数点在数字串中的位置
    digits = intpart + fracpart
    lead = len(digits) - len(digits.lstrip("0"))        # 前导零个数
    d = digits.strip("0")
    n = p - lead + exp
    if not d:                                           # 值为 0
        return ("0", 1), sign
    return (d, n), sign


def _format_number(f):
    (d, n), sign = _shortest_digits(f)
    if -6 < n <= 21:
        if n <= 0:
            body = "0." + "0" * (-n) + d
        elif n >= len(d):
            body = d + "0" * (n - len(d))
        else:
            body = d[:n] + "." + d[n:]
    else:
        mant = d[0] + ("." + d[1:] if len(d) > 1 else "")
        body = "%se%s%d" % (mant, "+" if n - 1 >= 0 else "-", abs(n - 1))
    # 负号必须在最外层恢复（H-026：此前被丢弃，-1.5 会序列化成 1.5）
    return ("-" + body) if sign else body


def _es6_number(x):
    if isinstance(x, bool):
        raise JcsError("bool is not a number")
    if isinstance(x, int):
        return str(x)
    f = float(x)
    if math.isnan(f) or math.isinf(f):
        raise JcsError("non-finite number is forbidden by RFC 8785")
    if f == 0:
        return "0"  # 覆盖 -0.0 → 0
    return _format_number(f)


def _string(s):
    return json.dumps(s, ensure_ascii=False)


def jcs(obj):
    if obj is True:
        return "true"
    if obj is False:
        return "false"
    if obj is None:
        return "null"
    if isinstance(obj, str):
        return _string(obj)
    if isinstance(obj, (int, float)):
        return _es6_number(obj)
    if isinstance(obj, list):
        return "[" + ",".join(jcs(v) for v in obj) + "]"
    if isinstance(obj, dict):
        keys = sorted(obj.keys(), key=lambda k: k.encode("utf-16-be"))
        return "{" + ",".join(_string(k) + ":" + jcs(obj[k]) for k in keys) + "}"
    raise JcsError("unsupported type: %r" % type(obj).__name__)
