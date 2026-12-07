# -*- coding: utf-8 -*-
"""路由决策引擎（IC-001 §3.2 四步判定 + §3.1 快照绑定 + IC-002 §3 回放快照）。

- 规则先行：identity_id 只能从规则结果取得，禁止颠倒读取顺序
- 同次决策全部读取绑定同一 snapshot_token；版本失效整轮作废、从新快照重走完整四步
- 重试上限 3 次（初次 + 3 次重试），超出 → E-SNAPSHOT-UNSTABLE
- 派发/阻塞判定当场生成 replay_snapshot 并经 commit_dispatch 落账
- 约束策略 v1：空约束列表 = 通过；任何未支持约束 → E-CONSTRAINT-CONFLICT（fail closed）
"""

import copy
import datetime

from registry import RegistryError


class VersionChanged(Exception):
    """台账版本在决策中途变化；携带该轮已取得的局部决策输入作为失败证据。"""

    def __init__(self, partial):
        super().__init__("ledger version changed mid-decision")
        self.partial = partial


DECISION_ALGORITHM_VERSION = "v1"
CONSTRAINT_POLICY_VERSION = "v1"
CAPABILITY_SCHEMA_VERSION = "v1"
RULE_VERSIONS = {
    "decision_algorithm_version": DECISION_ALGORITHM_VERSION,
    "constraint_policy_version": CONSTRAINT_POLICY_VERSION,
    "capability_schema_version": CAPABILITY_SCHEMA_VERSION,
    "fingerprint_spec_version": "sha256-v2",
}
MAX_RETRIES = 3


def now_iso():
    dt = datetime.datetime.now(datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + ("%03dZ" % (dt.microsecond // 1000))


class RouteResult(dict):
    pass


def _partial(rule_step=None, identity_step=None):
    """失效轮的局部决策输入（仅含已成功读取的步骤），作为失败证据留痕。"""
    out = {}
    if rule_step is not None:
        resp, internal = rule_step
        out["rule_response"] = {k: resp.get(k) for k in
                                ("ledger_version", "snapshot_token", "rule", "rule_version",
                                 "identity_id", "effective_at", "sequence", "batch_id")}
        out["rule_candidates"] = internal.get("candidates", [])
        out["rule_filter_trace"] = internal.get("filter_trace", [])
        out["rule_conflict_check"] = internal.get("conflict_check", "pass")
    if identity_step is not None:
        resp, internal = identity_step
        out["identity_response"] = {"ledger_version": resp.get("ledger_version"),
                                    "identity_record_found": resp.get("identity_record") is not None}
        out["identity_conflict_check"] = internal.get("conflict_check", "pass")
    return out


def _blocked(task_input, as_of, error_code, snapshots):
    return RouteResult({
        "outcome": "blocked", "task_input": task_input, "as_of_time": as_of,
        "error_code": error_code, "identity_id": None,
        "replay_snapshot": snapshots.get("snapshot"),
        "internal": snapshots.get("internal"),
    })


def route(task_input, registry, as_of_time=None, on_attempt=None):
    """四步判定 + 快照重试。返回 RouteResult（outcome=dispatched|blocked）。

    on_attempt(attempt_no) 测试钩子：每轮尝试前调用（用于测试注入台账变化）。
    重试耗尽 → E-SNAPSHOT-UNSTABLE：不伪造稳定快照，落「失败证据记录」
    （snapshot_valid=false + 逐轮局部决策输入），保证阻塞结果可追溯（H-025 R-001）。
    """
    as_of = as_of_time or now_iso()
    attempts = 0
    evidence = []                                  # 每轮失效证据（含局部决策输入）
    while True:
        if on_attempt is not None:
            on_attempt(attempts)
        try:
            return _attempt(task_input, registry, as_of)
        except VersionChanged as vc:
            attempts += 1                          # 整轮作废，从新快照重走
            evidence.append({
                "attempt": attempts,
                "error_code": "E-LEDGER-VERSION-CHANGED",
                "ledger_version_at_failure": registry.ledger.ledger_version,
                "partial_decision_inputs": vc.partial,
            })
            if attempts > MAX_RETRIES:
                return _unstable_blocked(task_input, as_of, evidence, registry)
            continue
        except RegistryError as e:
            if e.code == "E-LEDGER-VERSION-CHANGED":   # commit_dispatch 原子校验失效 → 重走
                attempts += 1
                evidence.append({
                    "attempt": attempts,
                    "error_code": "E-LEDGER-VERSION-CHANGED",
                    "ledger_version_at_failure": registry.ledger.ledger_version,
                    "partial_decision_inputs": {"stage": "commit_dispatch"},
                })
                if attempts > MAX_RETRIES:
                    return _unstable_blocked(task_input, as_of, evidence, registry)
                continue
            raise


def _unstable_blocked(task_input, as_of, evidence, registry):
    """重试耗尽：显式标记 snapshot_valid=false 的失败证据记录，直接落派发账。

    不生成 replay_snapshot（无稳定快照可回放），证据以逐轮局部决策输入留痕。
    """
    record = {
        "task_id": task_input["task_id"],
        "attempt_id": task_input.get("attempt_id", "A-1"),
        "outcome": "blocked",
        "identity_id": None,
        "error_code": "E-SNAPSHOT-UNSTABLE",
        "snapshot_valid": False,                   # 显式声明：这不是可回放的稳定快照
        "replay_snapshot": None,
        "unstable_evidence": {
            "as_of_time": as_of,
            "retry_limit": MAX_RETRIES,
            "attempts": evidence,
        },
        "committed_at": now_iso(),
    }
    registry.dispatch_ledger.append(record)        # 无稳定令牌可校验，证据账直接追加
    result = _blocked(task_input, as_of, "E-SNAPSHOT-UNSTABLE", {})
    result["replay_snapshot"] = None
    result["dispatch_record"] = record
    return result


def _finish_blocked(registry, token, task_input, as_of, error_code, snap, identity_id=None):
    """阻塞判定当场落账（IC-002 §3）；版本失效向上抛出进入重试循环。"""
    dispatch_record = {
        "task_id": task_input["task_id"],
        "attempt_id": task_input.get("attempt_id", "A-1"),
        "outcome": "blocked",
        "identity_id": identity_id,
        "error_code": error_code,
        "replay_snapshot": snap,
        "committed_at": now_iso(),
    }
    registry.commit_dispatch(dispatch_record, token)   # 版本不一致会抛 E-LEDGER-VERSION-CHANGED
    result = _blocked(task_input, as_of, error_code, {})
    result["identity_id"] = identity_id
    result["replay_snapshot"] = snap                   # 阻塞结果同样携带可回放快照
    result["dispatch_record"] = dispatch_record
    return result


def _attempt(task_input, registry, as_of):
    snapshots = {}
    # ---- 第一步：路由规则（规则先行） ----
    r1, i1 = registry.registry_read_rule(as_of, task_input["task_type"], task_input["stage"], None)
    token = r1["snapshot_token"]
    rule_candidates = i1["candidates"]
    rule_trace = i1["filter_trace"]
    if r1["rule"] is None:
        error = i1["conflict_check"] if i1["conflict_check"] != "pass" else "E-NO-RULE"
        snap = _snapshot(registry, task_input, as_of, r1["ledger_version"], None,
                         identity_row=None, rule_candidates=rule_candidates, rule_trace=rule_trace,
                         state_candidates=[], state_trace=[],
                         selected={"rule": None, "identity_state": None, "sort_basis": None},
                         conflict=i1["conflict_check"], outcome="blocked", identity_id=None,
                         error_code=error)
        return _finish_blocked(registry, token, task_input, as_of, error, snap)
    identity_id = r1["identity_id"]
    rule_row = _find_candidate(rule_candidates, r1)

    # ---- 第二步：身份存在性（登记行 ≠ 状态行） ----
    try:
        r2, i2 = registry.registry_read_identity(as_of, identity_id, token)
    except RegistryError as e:
        if e.code == "E-LEDGER-VERSION-CHANGED":
            raise VersionChanged(_partial(rule_step=(r1, i1)))
        raise
    identity_row = r2["identity_record"]
    state_candidates_all, state_trace_all, r3_internal = [], [], None
    if identity_row is None:
        error = i2["conflict_check"] if i2["conflict_check"] != "pass" else "E-IDENTITY-UNKNOWN"
        snap = _snapshot(registry, task_input, as_of, r1["ledger_version"], r1["rule_version"],
                         identity_row=None, rule_candidates=rule_candidates, rule_trace=rule_trace,
                         state_candidates=[], state_trace=[],
                         selected={"rule": rule_row, "identity_state": None, "sort_basis": "effective_at desc, sequence desc, batch_id desc"},
                         conflict="pass", outcome="blocked", identity_id=identity_id, error_code=error,
                         identity_conflict_check=i2["conflict_check"])
        return _finish_blocked(registry, token, task_input, as_of, error, snap)

    # ---- 第三步：当前状态（独立读取，禁止历史状态充当当前状态） ----
    try:
        r3, i3 = registry.registry_read(as_of, identity_id, "identity_state", token)
    except RegistryError as e:
        if e.code == "E-LEDGER-VERSION-CHANGED":
            raise VersionChanged(_partial(rule_step=(r1, i1), identity_step=(r2, i2)))
        raise
    state_candidates_all, state_trace_all = i3["candidates"], i3["filter_trace"]
    state_row = r3["record"]
    if state_row is None:
        error = i3["conflict_check"] if i3["conflict_check"] != "pass" else "E-IDENTITY-STATE-UNKNOWN"
        snap = _snapshot(registry, task_input, as_of, r1["ledger_version"], r1["rule_version"],
                         identity_row=identity_row, rule_candidates=rule_candidates, rule_trace=rule_trace,
                         state_candidates=state_candidates_all, state_trace=state_trace_all,
                         selected={"rule": rule_row, "identity_state": None, "sort_basis": "effective_at desc, sequence desc, batch_id desc"},
                         conflict="pass", outcome="blocked", identity_id=identity_id, error_code=error,
                         identity_conflict_check=i2["conflict_check"],
                         identity_state_conflict_check=i3["conflict_check"])
        return _finish_blocked(registry, token, task_input, as_of, error, snap)

    # ---- 第四步：检查链（依次，任一不过 fail closed） ----
    state = r3["state"]
    if state == "retired":
        return _check_fail(registry, token, task_input, as_of, r1, rule_row, identity_row, rule_candidates,
                           rule_trace, state_candidates_all, state_trace_all, state_row,
                           identity_id, "E-IDENTITY-RETIRED",
                           identity_conflict_check=i2["conflict_check"],
                           identity_state_conflict_check=i3["conflict_check"])
    if state == "blocked":
        return _check_fail(registry, token, task_input, as_of, r1, rule_row, identity_row, rule_candidates,
                           rule_trace, state_candidates_all, state_trace_all, state_row,
                           identity_id, "E-IDENTITY-BLOCKED",
                           identity_conflict_check=i2["conflict_check"],
                           identity_state_conflict_check=i3["conflict_check"])
    task_caps = set(task_input.get("capabilities") or [])
    id_caps = set(identity_row.get("capabilities") or [])
    if not task_caps.issubset(id_caps):
        return _check_fail(registry, token, task_input, as_of, r1, rule_row, identity_row, rule_candidates,
                           rule_trace, state_candidates_all, state_trace_all, state_row,
                           identity_id, "E-CAPABILITY-MISMATCH",
                           identity_conflict_check=i2["conflict_check"],
                           identity_state_conflict_check=i3["conflict_check"])
    constraints = task_input.get("constraints") or []
    if CONSTRAINT_POLICY_VERSION == "v1" and any(c for c in constraints):
        return _check_fail(registry, token, task_input, as_of, r1, rule_row, identity_row, rule_candidates,
                           rule_trace, state_candidates_all, state_trace_all, state_row,
                           identity_id, "E-CONSTRAINT-CONFLICT",
                           identity_conflict_check=i2["conflict_check"],
                           identity_state_conflict_check=i3["conflict_check"])

    # ---- 全部通过 → 派发 ----
    snap = _snapshot(registry, task_input, as_of, r1["ledger_version"], r1["rule_version"],
                     identity_row=identity_row, rule_candidates=rule_candidates, rule_trace=rule_trace,
                     state_candidates=state_candidates_all, state_trace=state_trace_all,
                     selected={"rule": rule_row, "identity_state": state_row,
                               "sort_basis": "effective_at desc, sequence desc, batch_id desc"},
                     conflict="pass", outcome="dispatched", identity_id=identity_id, error_code=None,
                     identity_conflict_check=i2["conflict_check"],
                     identity_state_conflict_check=i3["conflict_check"])
    dispatch_record = {
        "task_id": task_input["task_id"],
        "attempt_id": task_input.get("attempt_id", "A-1"),
        "outcome": "dispatched",
        "identity_id": identity_id,
        "error_code": None,
        "replay_snapshot": snap,
        "committed_at": now_iso(),
    }
    registry.commit_dispatch(dispatch_record, token)
    return RouteResult({"outcome": "dispatched", "task_input": task_input, "as_of_time": as_of,
                        "error_code": None, "identity_id": identity_id,
                        "replay_snapshot": snap, "dispatch_record": dispatch_record})


def _check_fail(registry, token, task_input, as_of, r1, rule_row, identity_row, rule_candidates,
                rule_trace, state_candidates, state_trace, state_row, identity_id, error_code,
                identity_conflict_check="pass", identity_state_conflict_check="pass"):
    snap = _snapshot(registry, task_input, as_of, r1["ledger_version"], r1["rule_version"],
                     identity_row=identity_row, rule_candidates=rule_candidates, rule_trace=rule_trace,
                     state_candidates=state_candidates, state_trace=state_trace,
                     selected={"rule": rule_row, "identity_state": state_row,
                               "sort_basis": "effective_at desc, sequence desc, batch_id desc"},
                     conflict="pass", outcome="blocked", identity_id=identity_id,
                     error_code=error_code)
    return _finish_blocked(registry, token, task_input, as_of, error_code, snap,
                           identity_id=identity_id)


def _find_candidate(candidates, resp):
    for r in candidates:
        if (r.get("effective_at") == resp.get("effective_at")
                and r.get("sequence") == resp.get("sequence")
                and r.get("batch_id") == resp.get("batch_id")
                and r.get("identity_id") == resp.get("identity_id")):
            return r
    return None


def _snapshot(registry, task_input, as_of, ledger_version, rule_version, identity_row,
              rule_candidates, rule_trace, state_candidates, state_trace,
              selected, conflict, outcome, identity_id, error_code,
              identity_conflict_check="pass", identity_state_conflict_check="pass"):
    # H-027：决策时点拒收批次行留痕快照——回放时 rejected_batch 声明必须与证据匹配
    # H-028-01：证据读取失败不得静默降级为空列表（否则派发成功但快照不可回放）——
    #           读取异常直接向上传播，阻止生成可派发快照（fail closed）
    # H-028-02：deepcopy 彻底解除证据副本与台账内部对象（及候选集副本）的引用别名
    rejected_evidence = copy.deepcopy(registry.ledger.rejected_rows())
    return {
        "identity_conflict_check": identity_conflict_check,
        "identity_state_conflict_check": identity_state_conflict_check,
        "task_input": {
            "task_id": task_input["task_id"],
            "task_type": task_input["task_type"],
            "stage": task_input["stage"],
            "capabilities": list(task_input.get("capabilities") or []),
            "constraints": list(task_input.get("constraints") or []),
        },
        "as_of_time": as_of,
        "ledger_version": ledger_version,
        "rule_version": rule_version,
        "decision_inputs": {
            "identity_row": identity_row,
            "rule_candidates": rule_candidates,
            "rule_filter_trace": rule_trace,
            "identity_state_candidates": state_candidates,
            "identity_state_filter_trace": state_trace,
            "rejected_batches_evidence": rejected_evidence,
            "selected": selected,
            "conflict_check": conflict,
        },
        "rule_versions": dict(RULE_VERSIONS),
        "decision": {"outcome": outcome, "identity_id": identity_id, "error_code": error_code},
        "decision_at": now_iso(),
    }
