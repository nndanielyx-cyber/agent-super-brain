# -*- coding: utf-8 -*-
"""独立重放（IC-002 §3）：仅凭 replay_snapshot 重跑判定，不回查当前台账。

- rule_versions 四项版本锁定：任一不是本实现支持的版本 → fail closed（不用当前规则替代）
- 候选处置标记取自快照 filter_trace 固定枚举，不回查当前台账
- 完整性校验（H-025 R-002 / H-026 / H-027）：规则候选、身份状态候选、身份登记副本的指纹全部复验；
  轨迹与候选全集逐条 1:1 对应（缺项/重复/越界 → fail closed）；
  rejected_batch 声明必须有快照内独立拒收证据背书（rejected_batches_evidence），
  不能只信轨迹自声明豁免校验；选中行比对用规范化载荷全字段比对
- 错误码重跑（H-025 R-003）：身份未登记 → E-IDENTITY-UNKNOWN；身份/状态查询冲突
  经快照 identity_conflict_check / identity_state_conflict_check 参与重跑
- 回放输出 = 快照重跑结果 + 快照原文并列；不一致报告差异并 fail closed
"""

import json

from fingerprint import canonical_payload, verify_fingerprint
from router import RULE_VERSIONS

SORT_BASIS = "effective_at desc, sequence desc, batch_id desc"

# H-028-03：轨迹处置固定枚举及 reason 合法值（与 registry._full_trace 产出同口径）
TRACE_DISPOSITIONS = {
    "selected": {"sort_rank"},
    "loser": {"sort_rank", "ambiguity_fail_closed"},
    "future_effective": {"not_yet_effective"},
    "rejected_batch": {"batch_rejected"},
}


def _sort_key(r):
    return (r["effective_at"], r["sequence"], r["batch_id"])


def _trace_check(trace, candidates):
    """轨迹与候选全集逐条对应 + 结构完整校验（H-027 / H-028-03）。

    - 条目数 == 候选数（无缺项）；record_ref 严格整数（排除 bool）、不越界、不重复；
    - disposition 固定枚举；reason 与处置类型一致；
    - candidate_fingerprint 与候选行实际指纹一致（无指纹行须为 "unverified"）。
    返回 [(disposition, reason)…] 或 None（结构违规 → fail closed）。
    """
    n = len(candidates or [])
    if len(trace or []) != n:
        return None
    out = [None] * n
    for item in trace or []:
        if not isinstance(item, dict):
            return None
        ref = item.get("record_ref")
        if isinstance(ref, bool) or not isinstance(ref, int) \
                or not (0 <= ref < n) or out[ref] is not None:
            return None
        disp = item.get("disposition")
        if disp not in TRACE_DISPOSITIONS:
            return None
        if item.get("reason") not in TRACE_DISPOSITIONS[disp]:
            return None
        expected_fp = candidates[ref].get("fingerprint", "unverified")
        if item.get("candidate_fingerprint") != expected_fp:
            return None
        out[ref] = (disp, item.get("reason"))
    return out


def _canon(row):
    """证据匹配用规范化（拒绝场景行可能未过 schema，jcs 失败时回退排序 JSON）。"""
    try:
        return canonical_payload(row)
    except Exception:
        return json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)


def _evidence_payloads(evidence, label, differences):
    """拒收证据结构校验 + 规范化载荷集合（H-028-03）。

    - 证据字段缺失（None）→ 返回 None（任何 rejected 声明均不可豁免 → fail closed）；
    - 条目非 dict 或 row 非 dict → fail closed（畸形结构不静默跳过）；
    - 整条证据规范化后重复 → 显式拒绝（fail closed）。
    """
    if evidence is None:
        return None
    payloads = []
    seen = set()
    for e in evidence:
        if not isinstance(e, dict) or not isinstance(e.get("row"), dict):
            differences.append("%s rejected_batches_evidence malformed entry (fail closed)" % label)
            return None
        p_full = _canon(e)
        if p_full in seen:
            differences.append("%s rejected_batches_evidence duplicate entry (fail closed)" % label)
            return None
        seen.add(p_full)
        payloads.append(_canon(e["row"]))    # 背书匹配口径 = 证据行载荷
    return set(payloads)


def _rerun_candidates(candidates, dispositions, as_of_time):
    """重跑过滤/排序/冲突（dispositions 已通过 _trace_check 结构校验）。

    返回 (有效排序候选, 轨迹, conflict_ok)。
    """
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


def _verify_candidates(candidates, trace, label, differences, evidence):
    """候选行指纹校验（H-026 + H-027 口径）：

    - 轨迹必须与候选全集逐条对应（无缺项/重复/越界），否则 fail closed；
    - rejected_batch 声明**不能只信轨迹**：必须有快照内独立拒收证据
      （decision_inputs.rejected_batches_evidence，决策时点台账留痕副本），
      行内容须与某条证据行规范化匹配；带指纹的拒收行同样复验指纹；
    - 其余有效决策记录：缺指纹即 fail closed，有指纹则 sha256-v2 重算复验。
    """
    n = len(candidates or [])
    dispositions = _trace_check(trace, candidates or [])
    if dispositions is None:
        differences.append("%s filter_trace fails 1:1/structural validation (fail closed)" % label)
        return True
    ev = _evidence_payloads(evidence, label, differences)
    if ev is None and evidence is not None:
        return True                    # 证据结构畸形 / 重复 → fail closed
    bad = False
    for i, row in enumerate(candidates or []):
        disp = dispositions[i][0]
        fp = row.get("fingerprint")
        if disp == "rejected_batch":
            # H-027：拒收豁免须独立证据背书，缺证据/证据不匹配 → fail closed
            if ev is None or _canon(row) not in ev:
                differences.append("%s candidate %d rejection claim not backed by evidence (fail closed)" % (label, i))
                bad = True
                continue
            if fp and not verify_fingerprint(row):   # 纵深防御：带指纹的拒收行同样复验
                differences.append("%s candidate %d (rejected) fingerprint invalid" % (label, i))
                bad = True
            continue
        if not fp:
            differences.append("%s candidate %d missing fingerprint (fail closed)" % (label, i))
            bad = True
        elif not verify_fingerprint(row):
            differences.append("%s candidate %d fingerprint invalid" % (label, i))
            bad = True
    return bad


def _same_row(a, b):
    """全字段规范化载荷比对（含 state / capabilities 等决策实质内容，H-025 R-002）。"""
    if a is None or b is None:
        return a is b
    try:
        return canonical_payload(a) == canonical_payload(b)
    except Exception:
        return False


def replay(snapshot):
    """返回 {rerun, original_decision, consistent, differences, fail_closed}。

    顶层异常保护（H-028-03）：任何畸形快照结构导致的异常一律转为
    规范化 fail-closed 结果，不让 replay() 向调用方抛异常。
    """
    try:
        return _replay_inner(snapshot)
    except Exception as e:
        decision = snapshot.get("decision") if isinstance(snapshot, dict) else None
        return {"rerun": None, "original_decision": decision,
                "consistent": False,
                "differences": ["replay structural error: %r" % e],
                "fail_closed": True}


def _replay_inner(snapshot):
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

    # 2. 完整性：全部参与决策的记录指纹校验（规则候选 + 状态候选 + 身份登记副本）
    #    + 轨迹-候选 1:1 对应 + 拒收声明独立证据背书（H-027）
    evidence = di.get("rejected_batches_evidence")
    bad = _verify_candidates(di.get("rule_candidates"), di.get("rule_filter_trace"),
                             "rule", differences, evidence)
    bad = _verify_candidates(di.get("identity_state_candidates"),
                             di.get("identity_state_filter_trace"),
                             "identity_state", differences, evidence) or bad
    identity_row = di.get("identity_row")
    if identity_row is not None:
        # 身份登记副本是有效决策记录：缺指纹即 fail closed（H-026）
        if not identity_row.get("fingerprint"):
            differences.append("identity_row missing fingerprint (fail closed)")
            bad = True
        elif not verify_fingerprint(identity_row):
            differences.append("identity_row fingerprint invalid")
            bad = True
    if bad:
        return {"rerun": None, "original_decision": snapshot.get("decision"),
                "consistent": False, "differences": differences, "fail_closed": True}

    # 3. 重跑规则候选（轨迹结构已在步骤 2 校验通过）
    rule_disp = _trace_check(di.get("rule_filter_trace"), di.get("rule_candidates") or [])
    rule_effective, rule_trace, rule_conflict = _rerun_candidates(
        di.get("rule_candidates") or [], rule_disp, as_of)
    rule_top = rule_effective[0] if rule_effective else None
    sel_rule = (di.get("selected") or {}).get("rule")

    if not rule_conflict:
        rerun_error = "E-AMBIGUOUS-RECORD"
    elif rule_top is None:
        rerun_error = "E-NO-RULE"
    elif sel_rule is None or not _same_row(rule_top, sel_rule):
        rerun_error = "RULE_MISMATCH"
    elif snapshot.get("identity_conflict_check") == "E-AMBIGUOUS-RECORD":
        # H-029：身份登记并列冲突（identity_row=None 但快照标记冲突）——
        # 必须先于「未登记」分支判定，否则冲突被错误重放为 E-IDENTITY-UNKNOWN
        rerun_error = "E-AMBIGUOUS-RECORD"
    elif identity_row is None:
        # 身份未登记：重跑结论与原决策必须同为 E-IDENTITY-UNKNOWN（H-025 R-003）
        rerun_error = "E-IDENTITY-UNKNOWN"
    else:
        # 4. 重跑身份状态候选
        st_disp = _trace_check(di.get("identity_state_filter_trace"),
                               di.get("identity_state_candidates") or [])
        st_effective, st_trace, st_conflict = _rerun_candidates(
            di.get("identity_state_candidates") or [],
            st_disp, as_of)
        st_top = st_effective[0] if st_effective else None
        sel_state = (di.get("selected") or {}).get("identity_state")
        if snapshot.get("identity_state_conflict_check") == "E-AMBIGUOUS-RECORD" \
                or not st_conflict:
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
