# -*- coding: utf-8 -*-
"""探针 1：篡改快照候选内容（攻击路径验证）。

攻击场景：篡改 rule_candidates 中有效决策候选行的实质内容（capabilities），
但保持排序键（effective_at/sequence/batch_id）与指纹不变。
目标：确认回放检出内容篡改并 fail closed，而非只比对排序键就放行。

独立验证策略：不依赖 test_m1.py 的 fixture，自行构造真实派发快照后篡改。
"""
import os, sys, tempfile, shutil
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
    d = tempfile.mkdtemp(prefix="probe1-")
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
        ], "seed-1", T0)

        result = route({"task_id": "T-P1", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, reg, as_of_time=iso())
        assert result["outcome"] == "dispatched", "baseline dispatch failed: %r" % result

        snap = result["replay_snapshot"]
        # 基线回放一致
        rep0 = replay(snap)
        assert rep0["consistent"], "baseline inconsistent: %r" % rep0["differences"]

        # 攻击：篡改选中规则候选的 capabilities（实质内容），保持排序键不变
        di = snap["decision_inputs"]
        sel_idx = next(i for i, t in enumerate(di["rule_filter_trace"])
                       if t["disposition"] == "selected")
        orig_caps = list(di["rule_candidates"][sel_idx]["capabilities"])
        di["rule_candidates"][sel_idx]["capabilities"] = ["TAMPERED_SUPER"]
        rep1 = replay(snap)
        # 注意：篡改内容后指纹不再匹配 → 应 fail closed
        print("PROBE1 tamper rule candidate capabilities")
        print("  consistent=%s fail_closed=%s" % (rep1["consistent"], rep1["fail_closed"]))
        print("  differences=%s" % rep1["differences"])
        # 验证 fail closed
        ok = (not rep1["consistent"]) and rep1["fail_closed"]
        print("  RESULT: %s" % ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
