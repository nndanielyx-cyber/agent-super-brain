# -*- coding: utf-8 -*-
"""探针 2：伪造 rejected_batch 轨迹 + 删除证据（攻击路径验证）。

攻击场景：
  A/B — 把有效候选行伪造为 rejected_batch（删指纹/假指纹），验证无证据背书时 fail closed；
  C   — 在存在真实 rejected_batch 声明的快照中删除 rejected_batches_evidence，
        验证拒收声明失去背书时 fail closed（对应 H-027 信任根转移）。

与 H-027 修复的核心漏洞对应：回放不能只信轨迹自声明豁免校验。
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

from ledger import IdentityLedger, LedgerError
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

def seed_std(ledger):
    ledger.append_batch([
        identity_row("AI-001", ["architecture_design", "code_review"], seq=1),
        identity_row("AI-002", ["implementation", "testing"], seq=2),
        state_row("AI-001", "idle", seq=3),
        state_row("AI-002", "idle", seq=4),
        rule_row("AI-002", "implementation", "execute", seq=5),
        rule_row("AI-001", "code_review", "review", seq=6),
    ], "seed-1", T0)

def main():
    d = tempfile.mkdtemp(prefix="probe2-")
    try:
        ledger = IdentityLedger(os.path.join(d, "l.jsonl"))
        dispatch = DispatchLedger(os.path.join(d, "d.jsonl"))
        reg = Registry(ledger, dispatch)
        seed_std(ledger)

        result = route({"task_id": "T-P2", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, reg, as_of_time=iso())
        assert result["outcome"] == "dispatched"
        pristine = result["replay_snapshot"]
        rep0 = replay(copy.deepcopy(pristine))
        assert rep0["consistent"], "baseline inconsistent: %r" % rep0["differences"]

        # ---- 攻击 A：删指纹 + 伪造轨迹为 rejected_batch ----
        snap_a = copy.deepcopy(pristine)
        di = snap_a["decision_inputs"]
        trace = di["rule_filter_trace"]
        idx = next(i for i, t in enumerate(trace)
                   if t["disposition"] in ("selected", "loser", "future_effective"))
        di["rule_candidates"][idx].pop("fingerprint", None)
        trace[idx]["candidate_fingerprint"] = "unverified"
        trace[idx]["disposition"] = "rejected_batch"
        trace[idx]["reason"] = "batch_rejected"
        rep_a = replay(snap_a)
        print("PROBE2A forge rejected_batch (drop fingerprint)")
        print("  consistent=%s fail_closed=%s" % (rep_a["consistent"], rep_a["fail_closed"]))
        print("  differences=%s" % rep_a["differences"])
        ok_a = (not rep_a["consistent"]) and rep_a["fail_closed"] \
               and any("not backed by evidence" in s for s in rep_a["differences"])
        print("  RESULT_A: %s" % ("PASS" if ok_a else "FAIL"))

        # ---- 攻击 B：假指纹 + 伪造 rejected_batch ----
        snap_b = copy.deepcopy(pristine)
        di2 = snap_b["decision_inputs"]
        trace2 = di2["rule_filter_trace"]
        idx2 = next(i for i, t in enumerate(trace2)
                    if t["disposition"] in ("selected", "loser", "future_effective"))
        di2["rule_candidates"][idx2].pop("fingerprint", None)
        di2["rule_candidates"][idx2]["fingerprint"] = "sha256-v2:" + "0"*64
        trace2[idx2]["disposition"] = "rejected_batch"
        trace2[idx2]["reason"] = "batch_rejected"
        trace2[idx2]["candidate_fingerprint"] = "sha256-v2:" + "0"*64
        rep_b = replay(snap_b)
        print("PROBE2B forge rejected_batch (fake fingerprint)")
        print("  consistent=%s fail_closed=%s" % (rep_b["consistent"], rep_b["fail_closed"]))
        print("  differences=%s" % rep_b["differences"])
        ok_b = (not rep_b["consistent"]) and rep_b["fail_closed"]
        print("  RESULT_B: %s" % ("PASS" if ok_b else "FAIL"))

        # ---- 攻击 C：真实拒收场景下删除证据 ----
        # 构造一个有真实 rejected_batch 声明的快照：
        # 追加一个 schema 无效行（identity_id 为空）触发整批拒收留痕
        d2 = tempfile.mkdtemp(prefix="probe2c-")
        try:
            ledger2 = IdentityLedger(os.path.join(d2, "l2.jsonl"))
            dispatch2 = DispatchLedger(os.path.join(d2, "d2.jsonl"))
            reg2 = Registry(ledger2, dispatch2)
            seed_std(ledger2)
            bad = rule_row("AI-002", "implementation", "execute", seq=50)
            bad["identity_id"] = ""   # schema 无效 → 整批拒收留痕
            try:
                ledger2.append_batch([bad], "b-rej", iso())
            except LedgerError:
                pass   # 预期拒收
            result2 = route({"task_id": "T-P2C", "task_type": "implementation", "stage": "execute",
                             "capabilities": ["implementation"]}, reg2, as_of_time=iso())
            assert result2["outcome"] == "dispatched", "probe2C baseline: %r" % result2
            snap_c_orig = result2["replay_snapshot"]
            di_c = snap_c_orig["decision_inputs"]
            rej_idx = [i for i, t in enumerate(di_c["rule_filter_trace"])
                       if t["disposition"] == "rejected_batch"]
            assert rej_idx, "probe2C: no rejected_batch in trace — scenario not constructed"
            assert di_c.get("rejected_batches_evidence"), "probe2C: no evidence to delete"
            # 基线一致
            rep_c0 = replay(copy.deepcopy(snap_c_orig))
            assert rep_c0["consistent"], "probe2C baseline inconsistent: %r" % rep_c0["differences"]
            # 攻击：删除证据 → 拒收声明失去背书
            snap_c = copy.deepcopy(snap_c_orig)
            snap_c["decision_inputs"]["rejected_batches_evidence"] = None
            rep_c = replay(snap_c)
            print("PROBE2C delete evidence under real rejected_batch")
            print("  consistent=%s fail_closed=%s" % (rep_c["consistent"], rep_c["fail_closed"]))
            print("  differences=%s" % rep_c["differences"])
            ok_c = (not rep_c["consistent"]) and rep_c["fail_closed"]
            print("  RESULT_C: %s" % ("PASS" if ok_c else "FAIL"))
        finally:
            shutil.rmtree(d2, ignore_errors=True)

        overall = ok_a and ok_b and ok_c
        print("OVERALL: %s" % ("PASS" if overall else "FAIL"))
        return 0 if overall else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
