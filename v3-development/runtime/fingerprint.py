# -*- coding: utf-8 -*-
"""sha256-v2 行指纹规范化（IC-001 §5，v0.9 已冻结）。

规则要点：
- 固定 10 字段清单，外层按 Unicode 码点顺序排序；
- 嵌套结构（capabilities / rule_content）先 NFC 预处理，再 RFC 8785 JCS 序列化，
  结果作为标量值参与转义；
- 标量值转义：\\ → \\\\ 、LF → \\n 、CR → \\r 、= → \\= 、NUL → \\0；
- 外层标量数字：十进制无前导零（sequence）；
- 逐字段 schema 校验先行，必填缺失整批拒收（本模块只做指纹计算，schema 校验在 ledger.py）；
- 指纹字段写 `sha256-v2:<hex小写>`。
"""

import hashlib
import unicodedata

from jcs import jcs, JcsError

FINGERPRINT_SPEC_VERSION = "sha256-v2"

# 外层字段：Unicode 码点顺序（sorted 即码点序，不做区域设置/大小写折叠）
FIELDS = [
    "batch_id", "capabilities", "effective_at", "identity_id",
    "record_type", "rule_content", "rule_version", "sequence",
    "source_task_id", "state",
]


def nfc(s):
    return unicodedata.normalize("NFC", s)


def nfc_deep(obj):
    """对结构内全部字符串（含对象键）做 NFC（进入 JCS 之前的预处理）。"""
    if isinstance(obj, str):
        return nfc(obj)
    if isinstance(obj, list):
        return [nfc_deep(v) for v in obj]
    if isinstance(obj, dict):
        return {nfc(k): nfc_deep(v) for k, v in obj.items()}   # 键也规范化（H-025 补强 2）
    return obj


def _escape(s):
    return (s.replace("\\", "\\\\")
             .replace("\n", "\\n")
             .replace("\r", "\\r")
             .replace("=", "\\=")
             .replace("\x00", "\\0"))


def _scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(int(value)) if float(value).is_integer() else repr(float(value))
    return str(value)


def canonical_payload(row):
    """返回规范化拼接串（LF 连接，末尾不加换行）。row 须已过 schema 规范化。"""
    parts = []
    for name in FIELDS:
        v = row.get(name, "" if name != "capabilities" else [])
        if name == "sequence":
            s = _escape(str(int(v)))
        elif name == "capabilities":
            s = _escape(jcs(nfc_deep(v)))          # 数组（可为空 []）
        elif name == "rule_content" and isinstance(v, dict):
            s = _escape(jcs(nfc_deep(v)))          # 嵌套对象；空串走下方标量分支
        elif name == "rule_content" and isinstance(v, (int, float)) and not isinstance(v, bool):
            raise ValueError("rule_content must be object or empty string")
        else:
            s = _escape(nfc(_scalar(v)))
        parts.append(name + "=" + s)
    return "\n".join(parts)


def compute_fingerprint(row):
    """返回 `sha256-v2:<hex小写>`；JCS 非法输入（NaN 等）向上抛出由调用方整批拒收。"""
    try:
        payload = canonical_payload(row)
    except JcsError:
        raise
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return FINGERPRINT_SPEC_VERSION + ":" + digest


def verify_fingerprint(row):
    """校验 row['fingerprint'] 与重算结果一致；缺失/算法标识不识别/不一致均返回 False。"""
    fp = row.get("fingerprint")
    if not isinstance(fp, str) or ":" not in fp:
        return False
    algo, _, _hex = fp.partition(":")
    if algo != FINGERPRINT_SPEC_VERSION:
        return False
    try:
        return compute_fingerprint(row) == fp
    except (JcsError, ValueError, KeyError):
        return False
