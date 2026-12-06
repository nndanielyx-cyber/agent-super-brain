# -*- coding: utf-8 -*-
"""身份台账（append-only JSONL）——唯一事实源（IC-001 §1 / §2 / §6）。

- 每行一个批次批次记录：{"batch_id", "committed_at", "rows": [...]}
- ledger_version = 已提交批次数（单调递增）；snapshot_token 与版本绑定
- schema 校验（IC-001 §2.1）先行于指纹计算；任一失败整批拒收、零部分写入
- 同批次重复提交：规范化载荷逐字节相同 = 幂等成功（无新写入）；
  不同 = 哈希碰撞级冲突，整批拒收并留痕（IC-001 §5 碰撞语义）
- 被拒收批次写入 rejected 日志，不得进入有效记录集合（不变量 6）
- NFC 重复键检测：文件载入路径用保留重复键的解析（object_pairs_hook），
  规范化后重复 → 整批拒收（IC-001 §5 检测时序）
"""

import json
import os
import threading

from fingerprint import compute_fingerprint, verify_fingerprint, nfc, nfc_deep

RECORD_TYPES = ("identity", "identity_state", "route_rule")
STATES = ("idle", "working", "blocked", "retired")
TIME_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"  # ms 精度固定三位（写入方截断微秒）


class LedgerError(Exception):
    def __init__(self, code, message):
        super().__init__("[%s] %s" % (code, message))
        self.code = code


def _pairs_hook(pairs):
    """保留重复键的解析步骤：NFC 规范化键后查重（折叠之前检测）。"""
    out = {}
    for k, v in pairs:
        k2 = nfc(k)
        if k2 in out:
            raise LedgerError("E-BATCH-REJECTED", "duplicate key after NFC: %r" % k2)
        out[k2] = v
    return out


def _nfc_key_check(obj, where=""):
    """程序化 dict 入参的 NFC 键检查：规范化后键冲突 → 整批拒收（与载入路径同口径）。"""
    if isinstance(obj, dict):
        seen = set()
        for k, v in obj.items():
            k2 = nfc(k)
            if k2 in seen:
                raise LedgerError("E-BATCH-REJECTED",
                                  "duplicate key after NFC at %s: %r" % (where, k2))
            seen.add(k2)
            _nfc_key_check(v, where + "." + k2)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _nfc_key_check(v, where + "[%d]" % i)


def _check_finite(obj, where=""):
    if isinstance(obj, float):
        if obj != obj or obj in (float("inf"), float("-inf")):
            raise LedgerError("E-BATCH-REJECTED", "non-finite number at %s" % where)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_finite(v, where + "." + k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_finite(v, where + "[%d]" % i)


def validate_row(row):
    """IC-001 §2.1 逐字段 schema 校验 + 空值规范化；返回规范化副本，失败抛 LedgerError。"""
    if not isinstance(row, dict):
        raise LedgerError("E-BATCH-REJECTED", "row must be object")

    def req_str(name, allow_empty=False):
        v = row.get(name)
        if v is None or (isinstance(v, str) and not v and not allow_empty):
            raise LedgerError("E-BATCH-REJECTED", "missing/empty required field: %s" % name)
        if not isinstance(v, str) or (not allow_empty and not v):
            raise LedgerError("E-BATCH-REJECTED", "field %s must be non-empty string" % name)
        return v

    identity_id = req_str("identity_id")
    record_type = req_str("record_type")
    if record_type not in RECORD_TYPES:
        raise LedgerError("E-BATCH-REJECTED", "record_type out of enum: %r" % record_type)
    seq = row.get("sequence")
    if seq is None or isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise LedgerError("E-BATCH-REJECTED", "sequence must be non-negative integer")
    eff = req_str("effective_at")
    if not (len(eff) == 24 and eff.endswith("Z") and eff[4] == "-" and eff[10] == "T"):
        raise LedgerError("E-BATCH-REJECTED", "effective_at must be YYYY-MM-DDTHH:MM:SS.sssZ")
    batch_id = req_str("batch_id")

    state = row.get("state")
    rule_content = row.get("rule_content")
    rule_version = row.get("rule_version")
    capabilities = row.get("capabilities")

    if record_type == "identity_state":
        if state not in STATES:
            raise LedgerError("E-BATCH-REJECTED", "state required (enum) on identity_state row")
        rule_content = rule_content if rule_content not in (None,) else ""
        if rule_content != "":
            raise LedgerError("E-BATCH-REJECTED", "rule_content must be \"\" on non-route rows")
        rule_version = rule_version if rule_version not in (None,) else ""
        if rule_version != "":
            raise LedgerError("E-BATCH-REJECTED", "rule_version must be \"\" on non-route rows")
        capabilities = [] if capabilities in (None,) else capabilities
    elif record_type == "identity":
        if not isinstance(capabilities, list) or any(not isinstance(c, str) for c in capabilities):
            raise LedgerError("E-BATCH-REJECTED", "capabilities (string array) required on identity row")
        if state not in (None, ""):
            raise LedgerError("E-BATCH-REJECTED", "state must be \"\" on non-state rows")
        state = ""
        if rule_content not in (None, ""):
            raise LedgerError("E-BATCH-REJECTED", "rule_content must be \"\" on non-route rows")
        rule_content = ""
        if rule_version not in (None, ""):
            raise LedgerError("E-BATCH-REJECTED", "rule_version must be \"\" on non-route rows")
        rule_version = ""
    else:  # route_rule
        if not isinstance(rule_content, dict):
            raise LedgerError("E-BATCH-REJECTED", "rule_content (object) required on route_rule row")
        req_rule_version = req_str("rule_version")
        rule_version = req_rule_version
        if state not in (None, ""):
            raise LedgerError("E-BATCH-REJECTED", "state must be \"\" on non-state rows")
        state = ""
        capabilities = [] if capabilities in (None,) else capabilities
        if capabilities != []:
            raise LedgerError("E-BATCH-REJECTED", "capabilities must be [] on non-identity rows")

    _check_finite(rule_content, "rule_content")
    _nfc_key_check(rule_content, "rule_content")        # 程序化 dict 键 NFC 冲突检测（补强 2）

    source_task_id = row.get("source_task_id")
    if source_task_id is None:
        source_task_id = ""
    if not isinstance(source_task_id, str):
        raise LedgerError("E-BATCH-REJECTED", "source_task_id must be string or null")

    normalized = {
        "identity_id": identity_id,
        "record_type": record_type,
        "sequence": int(seq),
        "effective_at": eff,
        "batch_id": batch_id,
        "state": state,
        "rule_content": rule_content,
        "rule_version": rule_version,
        "capabilities": capabilities,
        "source_task_id": source_task_id,
    }
    normalized["fingerprint"] = compute_fingerprint(normalized)
    return normalized


def _payload_of(rows):
    from fingerprint import canonical_payload
    return "\x1e".join(canonical_payload(r) for r in rows)


class IdentityLedger:
    def __init__(self, path):
        self.path = path
        self.rejected_path = path + ".rejected.jsonl"   # 拒收批次持久化日志（R-005）
        self.lock = threading.RLock()                   # 提交原子性共用锁（补强 1）
        self.batches = []       # 已提交批次（append-only）
        self.rejected = []      # 拒收批次留痕（内存 + 磁盘双写）
        self._rows = []         # 有效记录集合（只含通过校验的行）
        if os.path.exists(path):
            self._load(path)
        if os.path.exists(self.rejected_path):
            self._load_rejected(self.rejected_path)

    # ---------- 载入 ----------
    def _load(self, path):
        with open(path, "r", encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line, object_pairs_hook=_pairs_hook)
                except LedgerError as e:
                    raise LedgerError(e.code, "line %d: %s" % (lineno, e))
                except json.JSONDecodeError as e:
                    raise LedgerError("E-BATCH-REJECTED", "line %d: bad JSON: %s" % (lineno, e))
                self.batches.append(obj)
                for r in obj["rows"]:
                    if not verify_fingerprint(r):
                        raise LedgerError("E-BATCH-REJECTED",
                                          "line %d: fingerprint mismatch, whole ledger untrusted" % lineno)
                    self._rows.append(r)

    # ---------- 版本 / 令牌 ----------
    @property
    def ledger_version(self):
        return len(self.batches)

    def snapshot_token(self):
        return "snap-%d" % self.ledger_version

    # ---------- 写入（整批原子） ----------
    def append_batch(self, rows, batch_id, committed_at):
        """返回 "committed" | "idempotent"；失败抛 LedgerError，台账零变更。持锁执行。"""
        with self.lock:
            return self._append_batch_locked(rows, batch_id, committed_at)

    def _append_batch_locked(self, rows, batch_id, committed_at):
        normalized = []
        for r in rows:
            r2 = dict(r)
            r2["batch_id"] = batch_id
            try:
                normalized.append(validate_row(r2))
            except LedgerError as e:
                self._reject(batch_id, str(e), rows)
                raise
        batch = {"batch_id": batch_id, "committed_at": committed_at, "rows": normalized}

        for b in self.batches:
            if b["batch_id"] == batch_id:
                if _payload_of(b["rows"]) == _payload_of(normalized):
                    return "idempotent"                      # 幂等重复写入
                self._reject(batch_id, "same batch_id with different payload (collision semantics)", rows)
                raise LedgerError("E-BATCH-REJECTED",
                                  "batch_id %r resubmitted with different content" % batch_id)

        self.batches.append(batch)
        self._rows.extend(normalized)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(batch, ensure_ascii=False) + "\n")
        return "committed"

    def _reject(self, batch_id, reason, rows):
        entry = {"batch_id": batch_id, "reason": reason, "rows": rows}
        self.rejected.append(entry)
        with open(self.rejected_path, "a", encoding="utf-8") as f:   # 持久化（R-005）
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _load_rejected(self, path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    self.rejected.append(json.loads(line))

    # ---------- 读取（有效记录集合） ----------
    def valid_rows(self):
        return self._rows

    def rejected_rows(self):
        """被拒收批次留痕：[{"batch_id", "reason", "row"}…]（不过 schema 校验，只作候选集对账）。"""
        out = []
        for rej in self.rejected:
            for r in rej["rows"]:
                out.append({"batch_id": rej["batch_id"], "reason": rej["reason"], "row": r})
        return out

    def rejected_batches(self):
        return list(self.rejected)
