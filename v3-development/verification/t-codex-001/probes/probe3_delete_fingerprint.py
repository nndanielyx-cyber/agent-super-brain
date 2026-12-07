# -*- coding: utf-8 -*-
"""探针 3：删除有效记录指纹（攻击路径验证）。

攻击场景：删除选中规则候选行/身份登记副本/状态候选行的 fingerprint，
并同步把轨迹 candidate_fingerprint 改为 "unverified"，
试图伪装成"无指纹属正常"来绕过完整性校验。

目标：确认有效决策记录（非 rejected_batch）缺指纹即 fail closed。
对应 H-026 修复核心：「缺指纹即跳过」漏洞已关闭。
"""
import os, sys, tempfile, shutil, copy
from pathlib import Path

def _find_runtime():
    """定位 runtime：优先 PROBE_RUNTIME 环境变量，再按脚本位置自适应（归档布局 / 临时工作区布局）。"""
    env = os.environ.get("PROBE_RUNTIME")
    if env:
        return env
    here = Path(__file__).resolve()
    for cand in (
        here.parents[3] / "runtime",  # 归档布局: v3-development/verification/t-codex-001/probes/
        here.parents[1] / "agent-super-brain" / "v3-development" / "runtime",  # 临时布局: /tmp/codex-tcodex001/probes/
    ):
        if (cand / "ledger.py").exists():
            return str(cand)
    raise SystemExit("未定位到 runtime 目录，请设置环境变量 PROBE_RUNTIME=<runtime 绝对路径>")

RT = _find_runtime()
sys.path.insert(0, RT)

from ledger import IdentityLedger
from registry import Registry
from receipts import DispatchLedger
from router import route
from replay import replay

T0 = "2026-12-07T00:00:00.000Z"

def iso():
    import datetime
    dt = datetime.datetime(2026, 12, 7, 1, 0, 0, tzinfo=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + ("%03dZ" % (dt.microsecond // 1000))

def identity_row(iid, caps, eff=T0, seq=1):
    return {"identity_id": iid, "record_type": "identity", "sequence": seq,
            "effective_at": eff, "state": "", "rule_content": "", "rule_version": "",
            "capabilities": caps, "source_task_id": ""}

def state_row(iid, state, eff=T0, seq=1):
    return {"identity_id": iid, "record_type": "identity_state", "sequence": seq,
            "effective_at": eff, "state": state, "rule_content": "", "rule_version": "",
            "capabilities": [], "source_task_id": ""}

def rule_row(iid, tt, stage, eff=T0, seq=1, ver="v1"):
    return {"identity_id": iid, "record_type": "route_rule", "sequence": seq,
            "effective_at": eff, "state": "",
            "rule_content": {"task_type": tt, "stage": stage},
            "rule_version": ver, "capabilities": [], "source_task_id": ""}

def main():
    d = tempfile.mkdtemp(prefix="probe3-")
    try:
        ledger = IdentityLedger(os.path.join(d, "l.jsonl"))
        dispatch = DispatchLedger(os.path.join(d, "d.jsonl"))
        reg = Registry(ledger, dispatch)
        ledger.append_batch([
            identity_row("AI-001", ["architecture_design", "code_review"], seq=1),
            identity_row("AI-002", ["implementation", "testing"], seq=2),
            state_row("AI-001", "idle", seq=3),
            state_row("AI-002", "idle", seq=4),
            rule_row("AI-002", "implementation", "execute", seq=5),
            rule_row("AI-001", "code_review", "review", seq=6),
        ], "seed-1", T0)

        result = route({"task_id": "T-P3", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, reg, as_of_time=iso())
        assert result["outcome"] == "dispatched"
        snap = result["replay_snapshot"]
        rep0 = replay(snap)
        assert rep0["consistent"], "baseline inconsistent: %r" % rep0["differences"]

        results = []

        # A：删规则候选指纹 + 轨迹改 unverified
        snap_a = copy.deepcopy(snap)
        di = snap_a["decision_inputs"]
        sel_idx = next(i for i, t in enumerate(di["rule_filter_trace"])
                       if t["disposition"] == "selected")
        di["rule_candidates"][sel_idx].pop("fingerprint", None)
        di["rule_filter_trace"][sel_idx]["candidate_fingerprint"] = "unverified"
        rep_a = replay(snap_a)
        print("PROBE3A delete rule candidate fingerprint")
        print("  consistent=%s fail_closed=%s" % (rep_a["consistent"], rep_a["fail_closed"]))
        print("  differences=%s" % rep_a["differences"])
        ok_a = (not rep_a["consistent"]) and rep_a["fail_closed"] \
               and any("missing fingerprint" in s for s in rep_a["differences"])
        print("  RESULT_A: %s" % ("PASS" if ok_a else "FAIL"))
        results.append(ok_a)

        # B：删身份登记副本指纹（不走轨迹，直查）
        snap_b = copy.deepcopy(snap)
        di_b = snap_b["decision_inputs"]
        di_b["identity_row"].pop("fingerprint", None)
        rep_b = replay(snap_b)
        print("PROBE3B delete identity_row fingerprint")
        print("  consistent=%s fail_closed=%s" % (rep_b["consistent"], rep_b["fail_closed"]))
        print("  differences=%s" % rep_b["differences"])
        ok_b = (not rep_b["consistent"]) and rep_b["fail_closed"] \
               and any("identity_row missing fingerprint" in s for s in rep_b["differences"])
        print("  RESULT_B: %s" % ("PASS" if ok_b else "FAIL"))
        results.append(ok_b)

        # C：删状态候选指纹 + 轨迹改 unverified
        snap_c = copy.deepcopy(snap)
        di_c = snap_c["decision_inputs"]
        if di_c.get("identity_state_candidates"):
            di_c["identity_state_candidates"][0].pop("fingerprint", None)
            di_c["identity_state_filter_trace"][0]["candidate_fingerprint"] = "unverified"
        rep_c = replay(snap_c)
        print("PROBE3C delete state candidate fingerprint")
        print("  consistent=%s fail_closed=%s" % (rep_c["consistent"], rep_c["fail_closed"]))
        print("  differences=%s" % rep_c["differences"])
        ok_c = (not rep_c["consistent"]) and rep_c["fail_closed"] \
               and any("missing fingerprint" in s for s in rep_c["differences"])
        print("  RESULT_C: %s" % ("PASS" if ok_c else "FAIL"))
        results.append(ok_c)

        overall = all(results)
        print("OVERALL: %s" % ("PASS" if overall else "FAIL"))
        return 0 if overall else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
