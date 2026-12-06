# -*- coding: utf-8 -*-
"""JCS — RFC 8785 (JSON Canonicalization Scheme) 最小实现。

范围：BrainHub v3 M1 指纹规范化（sha256-v2）的嵌套 JSON 序列化。
- 键排序：UTF-16 code unit 顺序（RFC 8785 §3.2.3）
- 数字：ES6 Number::toString 近似（整数直写；浮点最短往返；-0 → 0）
- 字符串：JSON 转义（ensure_ascii=False，保留非 ASCII 原字符）
- 拒收非有限数值（NaN / ±Infinity）
"""

import json
import math


class JcsError(ValueError):
    """输入不符合 RFC 8785 要求（如 NaN / Infinity）。"""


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
    if f.is_integer() and abs(f) < 1e21:
        return str(int(f))
    s = repr(f)  # Python repr 即最短往返十进制
    if "e" in s:
        mant, _, exp = s.partition("e")
        exp_i = int(exp)
        if "." in mant:
            mant = mant.rstrip("0").rstrip(".")
        sign = "+" if exp_i >= 0 else "-"
        return "%se%s%d" % (mant, sign, abs(exp_i))
    return s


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
