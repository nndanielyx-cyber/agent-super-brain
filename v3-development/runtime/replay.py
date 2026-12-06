# -*- coding: utf-8 -*-
"""独立重放（IC-002 §3）：仅凭 replay_snapshot 重跑判定，不回查当前台账。

- rule_versions 四项版本锁定：任一不是本实现支持的版本 → fail closed（不用当前规则替代）
- 候选处置标记（rejected_batch 等）取自快照 filter_trace 的固定枚举，不回查当前台账
- 重新执行：候选过滤 → 排序 → 冲突判定 → 身份状态检查 → 能力约束检查
- 回放输出 = 快照重跑结果 + 快照原文并列；不一致报告差异并 fail closed
"""

from fingerprint import canonical_payload, verify_fingerprint
from router import RULE_VERSIONS

SORT_BASIS = "effective_at desc, sequence desc, batch_id desc"


def _sort_key(r):
    return (r["effective_at"], r["sequence"], r["batch_id"])


def _trace_dispositions(trace, n_candidates):
    """从 filter_trace 提取每个候选下标的 (disposition, reason)；缺失视为有效。"""
    out = [(None, None)] * n_candidates
    for item in trace or []:
        ref = item.get("record_ref")
        if isinstance(ref, int) and 0 <= ref < n_candidates:
            out[ref] = (item.get("disposition"), item.get("reason"))
    return out


def _rerun_candidates(candidates, trace, as_of_time):
    """重跑过滤/排序/冲突。返回 (有效排序候选, 轨迹, conflict_ok)。"""
    dispositions = _trace_dispositions(trace, len(candidates))
    items = []
    for i, row in enumerate(candidates):
        disp, reason = dispositions[i]
        if disp == "rejected_batch":
            items.append({"record_ref": i, "candidate_fingerprint": row.get("fingerprint", "unverified"),
                          "disposition": "rejected_batch", "reason": "batch_rejected"})
        elif disp == "future_effective" or row["effective_at"] > as_of_time:
            items.append({"record_ref": i, "candidate_fingerprint": row.get("fingerprint", "unverified"),
                          "disposition": "future_effective", "reason": "not_yet_effective"})
    effective = [row for i, row in enumerate(candidates)
                 if dispositions[i][0] not in ("rejected_batch",)
                 and row["effective_at"] <= as_of_time]
    effective.sort(key=_sort_key, reverse=True)
    for j, row in enumerate(effective):
        idx = candidates.index(row)
        items.append({"record_ref": idx, "candidate_fingerprint": row.get("fingerprint", "unverified"),
                      "disposition": "selected" if j == 0 else "loser", "reason": "sort_rank"})
    conflict = _conflict_ok(effective)
    return effective, items, conflict


def _conflict_ok(effective):
    if not effective:
        return True
    top = effective[0]
    key = (top["effective_at"], top["sequence"], top["batch_id"])
    try:
        payload_top = canonical_payload(top)
    except Exception:
        return False
    for r in effective[1:]:
        if (r["effective_at"], r["sequence"], r["batch_id"]) == key:
            try:
                if canonical_payload(r) != payload_top:
                    return False
            except Exception:
                return False
    return True


def replay(snapshot):
    """返回 {rerun, original_decision, consistent, differences, fail_closed}。"""
    differences = []
    fail_closed = False

    # 1. 版本锁定
    if snapshot.get("rule_versions") != RULE_VERSIONS:
        return {"rerun": None, "original_decision": snapshot.get("decision"),
                "consistent": False,
                "differences": ["rule_versions mismatch: snapshot=%r supported=%r"
                                % (snapshot.get("rule_versions"), RULE_VERSIONS)],
                "fail_closed": True}

    di = snapshot["decision_inputs"]
    as_of = snapshot["as_of_time"]

    # 2. 指纹复验（sha256-v2 重算；无有效指纹的拒收行跳过）
    for i, row in enumerate(di.get("rule_candidates") or []):
        if row.get("fingerprint") and not verify_fingerprint(row):
            differences.append("rule candidate %d fingerprint invalid" % i)
    if differences:
        return {"rerun": None, "original_decision": snapshot.get("decision"),
                "consistent": False, "differences": differences, "fail_closed": True}

    # 3. 重跑规则候选
    rule_effective, rule_trace, rule_conflict = _rerun_candidates(
        di.get("rule_candidates") or [], di.get("rule_filter_trace"), as_of)
    rule_top = rule_effective[0] if rule_effective else None
    sel_rule = (di.get("selected") or {}).get("rule")

    if not rule_conflict:
        rerun_error = "E-AMBIGUOUS-RECORD"
    elif rule_top is None:
        rerun_error = "E-NO-RULE"
    elif sel_rule is None or not _same_row(rule_top, sel_rule):
        rerun_error = "RULE_MISMATCH"
    else:
        # 4. 重跑身份状态候选
        st_effective, st_trace, st_conflict = _rerun_candidates(
            di.get("identity_state_candidates") or [], di.get("identity_state_filter_trace"), as_of)
        st_top = st_effective[0] if st_effective else None
        sel_state = (di.get("selected") or {}).get("identity_state")
        if not st_conflict:
            rerun_error = "E-AMBIGUOUS-RECORD"
        elif sel_state is None or st_top is None:
            rerun_error = "E-IDENTITY-STATE-UNKNOWN"
        elif not _same_row(st_top, sel_state):
            rerun_error = "STATE_MISMATCH"
        else:
            rerun_error = _rerun_checks(snapshot, st_top)

    original = snapshot.get("decision") or {}
    if rerun_error in ("RULE_MISMATCH", "STATE_MISMATCH"):
        consistent = False
        fail_closed = True
        differences.append("rerun selected row differs from snapshot selected (%s)" % rerun_error)
        rerun_outcome = "blocked"
        rerun_code = None
    else:
        rerun_outcome = "dispatched" if rerun_error is None else "blocked"
        rerun_code = rerun_error
        consistent = (original.get("outcome") == rerun_outcome
                      and (original.get("error_code") or None) == (rerun_code or None))
        if not consistent:
            fail_closed = True
            differences.append("decision mismatch: original=%r rerun=%r"
                               % (original, {"outcome": rerun_outcome, "error_code": rerun_code}))

    return {
        "rerun": {"outcome": rerun_outcome, "error_code": rerun_code, "as_of_time": as_of,
                  "rule_filter_trace": rule_trace},
        "original_decision": original,
        "consistent": consistent,
        "differences": differences,
        "fail_closed": fail_closed,
    }


def _same_row(a, b):
    if a is None or b is None:
        return a is b
    keys = ("effective_at", "sequence", "batch_id", "identity_id", "rule_version")
    return all(a.get(k) == b.get(k) for k in keys)


def _rerun_checks(snapshot, state_row):
    task_input = snapshot["task_input"]
    state = state_row.get("state")
    if state == "retired":
        return "E-IDENTITY-RETIRED"
    if state == "blocked":
        return "E-IDENTITY-BLOCKED"
    task_caps = set(task_input.get("capabilities") or [])
    identity_row = (snapshot["decision_inputs"] or {}).get("identity_row") or {}
    id_caps = set(identity_row.get("capabilities") or [])
    if not task_caps.issubset(id_caps):
        return "E-CAPABILITY-MISMATCH"
    constraints = task_input.get("constraints") or []
    if RULE_VERSIONS["constraint_policy_version"] == "v1" and any(c for c in constraints):
        return "E-CONSTRAINT-CONFLICT"
    return None
