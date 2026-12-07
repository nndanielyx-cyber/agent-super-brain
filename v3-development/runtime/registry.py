# -*- coding: utf-8 -*-
"""Identity Registry —— 四接口唯一实现（IC-001 §3.1，v0.9 已冻结）。

- registry_read_rule / registry_read_identity / registry_read / commit_dispatch
- snapshot_token 版本绑定：请求令牌与当前台账快照不一致 → E-LEDGER-VERSION-CHANGED
- 候选集 = 过滤前全集（有效行 + 被拒收批次留痕中同查询键的 route_rule 行）
- 过滤：effective_at > as_of_time → future_effective / not_yet_effective
- 排序：effective_at desc → sequence desc → batch_id desc（SORT_BASIS）
- 冲突：并列（同 effective_at + sequence + batch_id）且内容不同 → fail closed（E-AMBIGUOUS-RECORD 由路由层映射）
- 本模块只读；派发提交经 commit_dispatch 原子校验版本后写入派发账（dispatch ledger）
"""

import copy

from fingerprint import canonical_payload
from ledger import LedgerError

SORT_BASIS = "effective_at desc, sequence desc, batch_id desc"
RECORD_TYPES = ("identity", "identity_state", "route_rule")


class RegistryError(Exception):
    def __init__(self, code, message=""):
        super().__init__("[%s] %s" % (code, message))
        self.code = code


def _sort_key(r):
    # 留痕行（被拒收）可能缺字段，容错取值
    return (r.get("effective_at", ""), r.get("sequence", 0), r.get("batch_id", ""))


class Registry:
    def __init__(self, ledger, dispatch_ledger=None):
        self.ledger = ledger
        self.dispatch_ledger = dispatch_ledger
        # 与台账共用同一把可重入锁：commit_dispatch 的「版本校验 + 派发落账」临界区
        # 与台账写入互斥，关闭检查与提交之间的并发变化窗口（H-025 补强 1）
        self._commit_lock = getattr(ledger, "lock", None)

    def _lock(self):
        import contextlib
        return self._commit_lock if self._commit_lock is not None else contextlib.nullcontext()

    # ---------- 内部 ----------
    def _check_token(self, token):
        if token is not None and token != self.ledger.snapshot_token():
            raise RegistryError(
                "E-LEDGER-VERSION-CHANGED",
                "token %r != current %r" % (token, self.ledger.snapshot_token()))

    def _candidates(self, pred):
        """过滤前全集：有效行 + 被拒收留痕中可识别的同键 route_rule 行。"""
        cands = [{"row": r, "rejected_batch": False}
                 for r in self.ledger.valid_rows() if pred(r)]
        for rej in self.ledger.rejected_rows():
            try:
                if pred(rej["row"]):
                    # H-028-02：候选集拒收行 deepcopy，与台账内部对象/证据副本解除别名
                    cands.append({"row": copy.deepcopy(rej["row"]), "rejected_batch": True})
            except KeyError:
                continue
        return cands

    def _ordered_all(self, cands, as_of_time):
        """全部候选按 SORT_BASIS 排序（未来生效行也保留，供过滤轨迹）。"""
        return sorted(cands, key=lambda c: _sort_key(c["row"]), reverse=True)

    @staticmethod
    def _effective_top(ordered, as_of_time):
        effective = [c for c in ordered if c["row"]["effective_at"] <= as_of_time
                     and not c["rejected_batch"]]
        return effective[0] if effective else None

    @staticmethod
    def _conflict_ok(effective):
        """有效候选中排序并列且内容不同 → 冲突（fail closed）。"""
        if not effective:
            return True
        top = effective[0]["row"]
        key = (top["effective_at"], top["sequence"], top["batch_id"])
        payload_top = canonical_payload(top)
        for c in effective[1:]:
            r = c["row"]
            if (r["effective_at"], r["sequence"], r["batch_id"]) == key and \
                    canonical_payload(r) != payload_top:
                return False
        return True

    def _full_trace(self, ordered, as_of_time, selected_idx=None, ambiguous=False):
        items = []
        for i, c in enumerate(ordered):
            row = c["row"]
            if ambiguous:
                disposition, reason = "loser", "ambiguity_fail_closed"
            elif c["rejected_batch"]:
                disposition, reason = "rejected_batch", "batch_rejected"
            elif row["effective_at"] > as_of_time:
                disposition, reason = "future_effective", "not_yet_effective"
            elif i == selected_idx:
                disposition, reason = "selected", "sort_rank"
            else:
                disposition, reason = "loser", "sort_rank"
            items.append({
                "record_ref": i,
                "candidate_fingerprint": row.get("fingerprint", "unverified"),
                "disposition": disposition,
                "reason": reason,
            })
        return items

    def _base_response(self):
        return {
            "ledger_version": self.ledger.ledger_version,
            "snapshot_token": self.ledger.snapshot_token(),
        }

    # ---------- 四接口 ----------
    def registry_read_rule(self, as_of_time, task_type, stage, snapshot_token=None):
        self._check_token(snapshot_token)
        pred = lambda r: (r["record_type"] == "route_rule"
                          and isinstance(r["rule_content"], dict)
                          and r["rule_content"].get("task_type") == task_type
                          and r["rule_content"].get("stage") == stage)
        cands = self._candidates(pred)
        ordered = self._ordered_all(cands, as_of_time)
        effective = [c for c in ordered
                     if c["row"]["effective_at"] <= as_of_time and not c["rejected_batch"]]
        ok = self._conflict_ok(effective)
        top = self._effective_top(ordered, as_of_time)

        resp = self._base_response()
        resp.update({"rule": None, "rule_version": None, "identity_id": None,
                     "effective_at": None, "sequence": None, "batch_id": None})
        if top is not None and ok:
            r = top["row"]
            resp.update({"rule": r["rule_content"], "rule_version": r["rule_version"],
                         "identity_id": r["identity_id"], "effective_at": r["effective_at"],
                         "sequence": r["sequence"], "batch_id": r["batch_id"]})
        internal = {
            "query": {"task_type": task_type, "stage": stage},
            "as_of_time": as_of_time,
            "candidates": [c["row"] for c in ordered],
            "rejected_flags": [c["rejected_batch"] for c in ordered],
            "filter_trace": self._full_trace(
                ordered, as_of_time,
                selected_idx=(ordered.index(top) if top is not None else None),
                ambiguous=(top is not None and not ok)),
            "conflict_check": "pass" if ok else "E-AMBIGUOUS-RECORD",
        }
        return resp, internal

    def registry_read_identity(self, as_of_time, identity_id, snapshot_token=None):
        self._check_token(snapshot_token)
        pred = lambda r: r["record_type"] == "identity" and r["identity_id"] == identity_id
        cands = self._candidates(pred)
        ordered = self._ordered_all(cands, as_of_time)
        effective = [c for c in ordered
                     if c["row"]["effective_at"] <= as_of_time and not c["rejected_batch"]]
        ok = self._conflict_ok(effective)
        top = self._effective_top(ordered, as_of_time)

        resp = self._base_response()
        resp.update({"identity_record": None, "fingerprint": None})
        if top is not None and ok:
            resp.update({"identity_record": top["row"], "fingerprint": top["row"]["fingerprint"]})
        internal = {
            "query": {"identity_id": identity_id, "record_type": "identity"},
            "as_of_time": as_of_time,
            "candidates": [c["row"] for c in ordered],
            "rejected_flags": [c["rejected_batch"] for c in ordered],
            "filter_trace": self._full_trace(
                ordered, as_of_time,
                selected_idx=(ordered.index(top) if top is not None and ok else None)),
            "conflict_check": "pass" if ok else "E-AMBIGUOUS-RECORD",
        }
        return resp, internal

    def registry_read(self, as_of_time, identity_id, record_type, snapshot_token=None):
        if record_type not in RECORD_TYPES:
            raise RegistryError("E-BATCH-REJECTED", "record_type out of enum: %r" % record_type)
        self._check_token(snapshot_token)
        pred = lambda r: r["record_type"] == record_type and r["identity_id"] == identity_id
        cands = self._candidates(pred)
        ordered = self._ordered_all(cands, as_of_time)
        effective = [c for c in ordered
                     if c["row"]["effective_at"] <= as_of_time and not c["rejected_batch"]]
        ok = self._conflict_ok(effective)
        top = self._effective_top(ordered, as_of_time)

        resp = self._base_response()
        resp.update({"record": None, "effective_at": None, "sequence": None,
                     "batch_id": None, "state": None, "rule_version": None, "rule_content": None})
        if top is not None and ok:
            r = top["row"]
            resp.update({"record": r, "effective_at": r["effective_at"],
                         "sequence": r["sequence"], "batch_id": r["batch_id"],
                         "state": r["state"] or None,
                         "rule_version": r["rule_version"] or None,
                         "rule_content": r["rule_content"] if isinstance(r["rule_content"], dict) else None})
        internal = {
            "query": {"identity_id": identity_id, "record_type": record_type},
            "as_of_time": as_of_time,
            "candidates": [c["row"] for c in ordered],
            "rejected_flags": [c["rejected_batch"] for c in ordered],
            "filter_trace": self._full_trace(
                ordered, as_of_time,
                selected_idx=(ordered.index(top) if top is not None and ok else None)),
            "conflict_check": "pass" if ok else "E-AMBIGUOUS-RECORD",
        }
        return resp, internal

    def commit_dispatch(self, dispatch_record, snapshot_token, race_hook=None):
        """原子派发提交：令牌与当前台账版本一致才落账；不一致整单拒绝、零部分写入。

        校验与落账在台账共用锁的临界区内执行（H-025 补强 1）；
        race_hook 仅供测试在临界区内注入并发变化，用于验证原子性。
        """
        with self._lock():
            self._check_token(snapshot_token)
            if race_hook is not None:
                race_hook()          # 临界区内注入的台账写入与本次提交串行（同一把锁）
            if self.dispatch_ledger is not None:
                self.dispatch_ledger.append(dispatch_record)
            return {"committed": True, "ledger_version": self.ledger.ledger_version}
