# -*- coding: utf-8 -*-
"""M1 测试套件 —— 覆盖 TEST_PLAN 检查行与 IC-001 §7 验收标准。

运行：python3 test_m1.py   （退出码 0 = 全过；任何失败非零退出）
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from jcs import jcs
from fingerprint import compute_fingerprint, canonical_payload, verify_fingerprint
from ledger import IdentityLedger, LedgerError, validate_row
from registry import Registry, RegistryError
from receipts import DispatchLedger
from router import route, now_iso, RULE_VERSIONS
from replay import replay
from scheduler import Scheduler, parse_task

T0 = "2026-12-07T00:00:00.000Z"


def iso(offset_ms=0):
    import datetime
    dt = datetime.datetime(2026, 12, 7, 1, 0, 0, tzinfo=datetime.timezone.utc)
    dt += datetime.timedelta(milliseconds=offset_ms)   # 晚于种子行 T0
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + ("%03dZ" % (dt.microsecond // 1000))


def identity_row(identity_id, caps, eff=T0, seq=1):
    return {"identity_id": identity_id, "record_type": "identity", "sequence": seq,
            "effective_at": eff, "state": "", "rule_content": "", "rule_version": "",
            "capabilities": caps, "source_task_id": ""}


def state_row(identity_id, state, eff=T0, seq=1):
    return {"identity_id": identity_id, "record_type": "identity_state", "sequence": seq,
            "effective_at": eff, "state": state, "rule_content": "", "rule_version": "",
            "capabilities": [], "source_task_id": ""}


def rule_row(identity_id, task_type, stage, eff=T0, seq=1, ver="v1"):
    return {"identity_id": identity_id, "record_type": "route_rule", "sequence": seq,
            "effective_at": eff, "state": "",
            "rule_content": {"task_type": task_type, "stage": stage},
            "rule_version": ver, "capabilities": [], "source_task_id": ""}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="m1test-")
        self.ledger_path = os.path.join(self.dir, "identity_ledger.jsonl")
        self.dispatch_path = os.path.join(self.dir, "dispatch_ledger.jsonl")
        self.ledger = IdentityLedger(self.ledger_path)
        self.dispatch = DispatchLedger(self.dispatch_path)
        self.registry = Registry(self.ledger, self.dispatch)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def seed_std(self):
        """标准种子：AI-001(架构) + AI-002(执行) + 规则 implementation/execute→AI-002。"""
        self.ledger.append_batch([
            identity_row("AI-001", ["architecture_design", "code_review"], seq=1),
            identity_row("AI-002", ["implementation", "testing"], seq=2),
            state_row("AI-001", "idle", seq=3),
            state_row("AI-002", "idle", seq=4),
            rule_row("AI-002", "implementation", "execute", seq=5),
            rule_row("AI-001", "code_review", "review", seq=6),
        ], "seed-1", T0)


# ============================================================
# 1. 指纹 sha256-v2（TEST_PLAN：指纹跨实现向量）
# ============================================================
class TestFingerprint(Base):
    def test_deterministic(self):
        r = identity_row("AI-001", ["a", "b"])
        self.assertEqual(compute_fingerprint(r), compute_fingerprint(dict(r)))

    def test_nfc_equivalence(self):
        import unicodedata
        # é 的两种编码：U+00E9 组合形 vs U+0065 + U+0301 分解形 → NFC 后等价 → 同指纹
        a = identity_row("caf\u00e9", ["x"])
        b = identity_row("cafe\u0301", ["x"])
        self.assertEqual(unicodedata.normalize("NFC", a["identity_id"]),
                         unicodedata.normalize("NFC", b["identity_id"]))
        self.assertEqual(compute_fingerprint(a), compute_fingerprint(b))

    def test_escape_boundaries(self):
        r1 = identity_row("id=x\ny\\z", ["a"])
        r2 = identity_row("id=x\ny\\z", ["a"])
        self.assertEqual(compute_fingerprint(r1), compute_fingerprint(r2))
        p = canonical_payload(r1)
        self.assertIn("identity_id=id\\=x\\ny\\\\z", p)  # = → \= ，LF → \n，\ → \\

    def test_nested_jcs_key_order_utf16(self):
        # 嵌套对象键排序按 UTF-16 code unit：'a' < '乙'(U+4E59) < '\U0001F600'
        r = {"identity_id": "X", "batch_id": "b-t", "record_type": "route_rule", "sequence": 3,
             "effective_at": T0, "state": "",
             "rule_content": {"乙": 1, "a": 2, "\U0001F600": 3},
             "rule_version": "v1", "capabilities": [], "source_task_id": ""}
        row = validate_row(r)
        self.assertTrue(verify_fingerprint(row))
        self.assertEqual(jcs(row["rule_content"]), '{"a":2,"乙":1,"\U0001F600":3}')

    def test_number_and_bool_rules(self):
        r = {"identity_id": "X", "batch_id": "b-t", "record_type": "route_rule", "sequence": 7,
             "effective_at": T0, "state": "",
             "rule_content": {"flag": True, "big": 1e21, "neg": -0.0},
             "rule_version": "v1", "capabilities": [], "source_task_id": ""}
        row = validate_row(r)
        self.assertEqual(jcs(row["rule_content"]), '{"big":1e+21,"flag":true,"neg":0}')

    def test_nan_rejected(self):
        r = {"identity_id": "X", "batch_id": "b-t", "record_type": "route_rule", "sequence": 7,
             "effective_at": T0, "state": "", "rule_content": {"x": float("nan")},
             "rule_version": "v1", "capabilities": [], "source_task_id": ""}
        with self.assertRaises((LedgerError, ValueError)):
            validate_row(r)

    def test_field_list_fixed_10(self):
        from fingerprint import FIELDS
        self.assertEqual(sorted(FIELDS), ["batch_id", "capabilities", "effective_at",
                                          "identity_id", "record_type", "rule_content",
                                          "rule_version", "sequence", "source_task_id", "state"])

    def test_payload_byte_comparison_idempotent_vs_collision(self):
        self.seed_std()
        rows = [identity_row("AI-003", ["testing"], seq=10)]
        self.assertEqual(self.ledger.append_batch(rows, "b-100", iso()), "committed")
        self.assertEqual(self.ledger.append_batch(rows, "b-100", iso()), "idempotent")
        self.assertEqual(self.ledger.ledger_version, 2)  # 幂等不新增批次
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([identity_row("AI-004", ["x"], seq=11)], "b-100", iso())


# ============================================================
# 2. 台账写入：schema / 整批拒收 / 零部分写入（不变量 3、6）
# ============================================================
class TestLedger(Base):
    def test_reject_missing_required(self):
        bad = identity_row("", [], seq=1)                 # 空 identity_id
        n0 = self.ledger.ledger_version
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([identity_row("AI-002", ["t"], seq=1), bad], "b-1", T0)
        self.assertEqual(self.ledger.ledger_version, n0)  # 整批拒收、零部分写入
        self.assertEqual(self.ledger.valid_rows(), [])

    def test_reject_state_enum_and_conditional_required(self):
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([state_row("AI-002", "sleeping", seq=1)], "b-1", T0)
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([{"identity_id": "X", "record_type": "identity_state",
                                       "sequence": 1, "effective_at": T0,
                                       "rule_content": "", "rule_version": "",
                                       "capabilities": [], "source_task_id": ""}], "b-2", T0)

    def test_duplicate_key_nfc_rejected_on_load(self):
        # 先造一个含重复键的批次文件（解析器折叠前检测）
        path = os.path.join(self.dir, "dup.jsonl")
        row = identity_row("AI-009", ["x"], seq=1)
        fp = compute_fingerprint(dict(row, batch_id="b-dup"))
        raw = json.dumps({"batch_id": "b-dup", "committed_at": T0, "rows": [row]}, ensure_ascii=False)
        raw = raw.replace('"capabilities": ["x"]',
                          '"capabilities": ["x"], "capabil\\u0069ties": ["y"]')
        with open(path, "w", encoding="utf-8") as f:
            f.write(raw + "\n")
        import unicodedata
        # 注入键 NFC 规范化后与 capabilities 冲突 → 载入整批拒收
        with self.assertRaises(LedgerError):
            IdentityLedger(path)
        del fp, unicodedata

    def test_load_verifies_fingerprints(self):
        path = os.path.join(self.dir, "bad.jsonl")
        row = identity_row("AI-009", ["x"], seq=1)
        row["fingerprint"] = "sha256-v2:" + "0" * 64
        raw = json.dumps({"batch_id": "b-x", "committed_at": T0, "rows": [row]}, ensure_ascii=False)
        with open(path, "w", encoding="utf-8") as f:
            f.write(raw + "\n")
        with self.assertRaises(LedgerError):
            IdentityLedger(path)


# ============================================================
# 3. 四接口与四步判定（IC-001 §3 / §7）
# ============================================================
class TestRegistryAndRouter(Base):
    def test_read_rule_latest_effective(self):
        self.seed_std()
        self.ledger.append_batch([rule_row("AI-001", "implementation", "execute",
                                           eff=iso(60000), seq=7)], "seed-2", iso(60000))
        as_of = iso(120000)
        resp, _ = self.registry.registry_read_rule(as_of, "implementation", "execute")
        self.assertEqual(resp["identity_id"], "AI-001")     # 最新生效行优先
        self.assertEqual(resp["rule_version"], "v1")

    def test_future_effective_excluded(self):
        self.seed_std()
        self.ledger.append_batch([rule_row("AI-001", "implementation", "execute",
                                           eff=iso(600000), seq=7)], "seed-2", iso())
        resp, internal = self.registry.registry_read_rule(iso(), "implementation", "execute")
        self.assertEqual(resp["identity_id"], "AI-002")      # 未来生效行不参与
        self.assertTrue(any(t["disposition"] == "future_effective" for t in internal["filter_trace"]))

    def test_no_rule(self):
        self.seed_std()
        result = route({"task_id": "T-1", "task_type": "acceptance", "stage": "accept"},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["error_code"], "E-NO-RULE")

    def test_happy_path_dispatch(self):
        self.seed_std()
        result = route({"task_id": "T-2", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        self.assertEqual(result["identity_id"], "AI-002")
        self.assertEqual(result["error_code"], None)
        # 派发记录已落账
        recs = self.dispatch.by_task("T-2")
        self.assertEqual(len(recs), 1)
        self.assertIn("replay_snapshot", recs[0])

    def test_identity_unknown_state_row_is_not_registration(self):
        # 有状态行但无登记行 → E-IDENTITY-UNKNOWN（不得以状态行替代存在性）
        self.ledger.append_batch([state_row("AI-900", "idle", seq=1),
                                  rule_row("AI-900", "implementation", "execute", seq=2)],
                                 "b-1", T0)
        result = route({"task_id": "T-3", "task_type": "implementation", "stage": "execute"},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["error_code"], "E-IDENTITY-UNKNOWN")

    def test_state_unknown_fail_closed(self):
        # 登记行存在但 as_of_time 无有效状态记录 → E-IDENTITY-STATE-UNKNOWN（H-021）
        self.ledger.append_batch([identity_row("AI-800", ["implementation"], seq=1),
                                  state_row("AI-800", "idle", eff=iso(600000), seq=2),
                                  rule_row("AI-800", "implementation", "execute", seq=3)],
                                 "b-1", T0)
        result = route({"task_id": "T-4", "task_type": "implementation", "stage": "execute"},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["error_code"], "E-IDENTITY-STATE-UNKNOWN")

    def test_retired_and_blocked(self):
        self.seed_std()
        self.ledger.append_batch([state_row("AI-002", "retired", eff=iso(60000), seq=7)],
                                 "b-1", iso(60000))
        result = route({"task_id": "T-5", "task_type": "implementation", "stage": "execute"},
                       self.registry, as_of_time=iso(120000))
        self.assertEqual(result["error_code"], "E-IDENTITY-RETIRED")
        self.ledger.append_batch([state_row("AI-002", "blocked", eff=iso(180000), seq=8)],
                                 "b-2", iso(180000))
        result = route({"task_id": "T-6", "task_type": "implementation", "stage": "execute"},
                       self.registry, as_of_time=iso(240000))
        self.assertEqual(result["error_code"], "E-IDENTITY-BLOCKED")

    def test_capability_mismatch(self):
        self.seed_std()
        result = route({"task_id": "T-7", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["architecture_design"]},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["error_code"], "E-CAPABILITY-MISMATCH")

    def test_constraint_conflict_fail_closed(self):
        self.seed_std()
        result = route({"task_id": "T-8", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"], "constraints": ["urgent"]},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["error_code"], "E-CONSTRAINT-CONFLICT")

    def test_ambiguous_record_fail_closed(self):
        self.seed_std()
        # 直接构造并列冲突行（同 effective_at + sequence + batch_id、内容不同）绕过写入口
        r1 = rule_row("AI-001", "implementation", "execute", eff=iso(60000), seq=99)
        r2 = rule_row("AI-002", "implementation", "execute", eff=iso(60000), seq=99)
        for r in (r1, r2):
            r["batch_id"] = "clash"
        from fingerprint import compute_fingerprint as fp
        batch = {"batch_id": "clash", "committed_at": iso(60000), "rows":
                 [dict(r1, fingerprint=fp(dict(r1))), dict(r2, fingerprint=fp(dict(r2)))]}
        with open(self.ledger_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(batch, ensure_ascii=False) + "\n")
        ledger2 = IdentityLedger(self.ledger_path)      # 重新载入（指纹各自有效）
        registry2 = Registry(ledger2)
        resp, internal = registry2.registry_read_rule(iso(120000), "implementation", "execute")
        self.assertIsNone(resp["rule"])
        self.assertEqual(internal["conflict_check"], "E-AMBIGUOUS-RECORD")
        result = route({"task_id": "T-9", "task_type": "implementation", "stage": "execute"},
                       registry2, as_of_time=iso(120000))
        self.assertEqual(result["error_code"], "E-AMBIGUOUS-RECORD")


# ============================================================
# 4. 快照绑定与原子派发（TEST_PLAN v0.7 检查行）
# ============================================================
class MutatingRegistry(Registry):
    """每次带令牌读取前注入台账变化，模拟检查后提交前的变化窗口。"""

    def __init__(self, ledger, dispatch, mutate):
        super().__init__(ledger, dispatch)
        self.mutate = mutate

    def registry_read_identity(self, as_of, identity_id, snapshot_token=None):
        if snapshot_token is not None:
            self.mutate()
        return super().registry_read_identity(as_of, identity_id, snapshot_token)

    def registry_read(self, as_of, identity_id, record_type, snapshot_token=None):
        if snapshot_token is not None:
            self.mutate()
        return super().registry_read(as_of, identity_id, record_type, snapshot_token)


class TestSnapshotBinding(Base):
    def test_token_mismatch_read_rejected(self):
        self.seed_std()
        _, _ = self.registry.registry_read_rule(iso(), "implementation", "execute")
        token = self.registry.ledger.snapshot_token()
        self.ledger.append_batch([identity_row("AI-003", ["x"], seq=9)], "b-x", iso())
        with self.assertRaises(RegistryError) as cm:
            self.registry.registry_read_identity(iso(), "AI-002", token)
        self.assertEqual(cm.exception.code, "E-LEDGER-VERSION-CHANGED")

    def test_commit_dispatch_atomic_reject_zero_partial_writes(self):
        self.seed_std()
        result = route({"task_id": "T-10", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        n_records = len(self.dispatch.records)
        self.ledger.append_batch([identity_row("AI-003", ["x"], seq=9)], "b-after", iso())
        stale_token = "snap-1"   # 派发决策时的版本，现台账已前进
        with self.assertRaises(RegistryError) as cm:
            self.registry.commit_dispatch({"task_id": "T-late"}, stale_token)
        self.assertEqual(cm.exception.code, "E-LEDGER-VERSION-CHANGED")
        self.assertEqual(len(self.dispatch.records), n_records)  # 零部分写入

    def test_router_retry_recovers_within_limit(self):
        self.seed_std()
        mutated = {"n": 0}

        def mutate_once():
            if mutated["n"] == 0:
                mutated["n"] += 1
                self.ledger.append_batch([identity_row("AI-003", ["x"], seq=9)], "b-m", iso())

        reg = MutatingRegistry(self.ledger, self.dispatch, mutate_once)
        result = route({"task_id": "T-11", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, reg, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")    # 第 2 轮从新快照成功
        self.assertEqual(mutated["n"], 1)

    def test_snapshot_unstable_after_retries(self):
        self.seed_std()
        counter = {"n": 0}

        def mutate_always():
            counter["n"] += 1
            self.ledger.append_batch(
                [identity_row("AI-90%d" % counter["n"], ["x"], seq=90 + counter["n"])],
                "b-u-%d" % counter["n"], iso())

        reg = MutatingRegistry(self.ledger, self.dispatch, mutate_always)
        result = route({"task_id": "T-12", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, reg, as_of_time=iso())
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["error_code"], "E-SNAPSHOT-UNSTABLE")
        self.assertGreaterEqual(counter["n"], 4)   # 初次 + 3 次重试全部失效


# ============================================================
# 5. 独立重放（TEST_PLAN：回放候选重执行）
# ============================================================
class TestReplay(Base):
    def _dispatched_snapshot(self):
        self.seed_std()
        self.ledger.append_batch([rule_row("AI-001", "implementation", "execute",
                                           eff=iso(600000), seq=7)], "b-future", iso(600000))
        result = route({"task_id": "T-20", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        return result["replay_snapshot"]

    def test_replay_consistent(self):
        snap = self._dispatched_snapshot()
        rep = replay(snap)
        self.assertTrue(rep["consistent"], rep["differences"])
        self.assertFalse(rep["fail_closed"])
        self.assertEqual(rep["rerun"]["outcome"], "dispatched")
        self.assertIsNone(rep["rerun"]["error_code"])

    def test_replay_without_current_ledger(self):
        # 仅凭快照重放：空目录、空台账
        snap = self._dispatched_snapshot()
        empty_dir = tempfile.mkdtemp(prefix="replay-")
        try:
            empty_ledger = IdentityLedger(os.path.join(empty_dir, "l.jsonl"))
            Registry(empty_ledger)  # 台账为空不参与重放
            rep = replay(snap)
            self.assertTrue(rep["consistent"])
        finally:
            shutil.rmtree(empty_dir, ignore_errors=True)

    def test_replay_detects_tampered_decision(self):
        snap = self._dispatched_snapshot()
        snap["decision"]["outcome"] = "blocked"
        snap["decision"]["error_code"] = "E-IDENTITY-RETIRED"
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("decision mismatch", rep["differences"][0])

    def test_replay_fails_closed_on_unknown_rule_versions(self):
        snap = self._dispatched_snapshot()
        snap["rule_versions"] = dict(RULE_VERSIONS, fingerprint_spec_version="sha256-v99")
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("rule_versions mismatch", rep["differences"][0])

    def test_replay_tampered_candidate_detected(self):
        snap = self._dispatched_snapshot()
        snap["decision_inputs"]["rule_candidates"][0]["capabilities"] = ["tampered"]
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])


# ============================================================
# 6. 回执闭环（IC-002：三类记录独立追加；完成 = 三者齐备）
# ============================================================
class TestReceipts(Base):
    def test_full_loop_completion(self):
        self.seed_std()
        task = {"task_id": "T-30", "task_type": "implementation", "stage": "execute",
                "capabilities": ["implementation"]}
        result = route(task, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        self.dispatch.append_execution_receipt("T-30", "A-1", "success",
                                               "test exit code 0", iso())
        self.assertFalse(self.dispatch.is_complete("T-30", "A-1"))  # 缺审查/验收
        self.dispatch.append_review("T-30", "A-1", "AI-001", "approved", "contract check ok", iso())
        self.assertFalse(self.dispatch.is_complete("T-30", "A-1"))  # 缺验收
        self.dispatch.append_acceptance("T-30", "A-1", "HUMAN-001", "accepted",
                                        "owner confirmed", iso())
        self.assertTrue(self.dispatch.is_complete("T-30", "A-1"))

    def test_ai_cannot_accept(self):
        with self.assertRaises(ValueError):
            self.dispatch.append_acceptance("T-31", "A-1", "AI-001", "accepted", "x", iso())

    def test_records_not_overwritten(self):
        self.dispatch.append_review("T-32", "A-1", "AI-001", "needs_revision", "r1", iso())
        self.dispatch.append_review("T-32", "A-1", "AI-001", "approved", "r2", iso())
        self.assertEqual(len(self.dispatch.by_task("T-32", "A-1", "review")), 2)  # 新结论追加不覆盖


# ============================================================
# 7. Task Parser（T003_DESIGN §3 模块一）
# ============================================================
class TestTaskParser(Base):
    def test_valid_parse(self):
        t = parse_task({"task_id": "T-40", "task_type": "testing", "stage": "test",
                        "capabilities": ["testing"], "constraints": []})
        self.assertEqual(t["task_type"], "testing")

    def test_missing_and_enum(self):
        with self.assertRaises(ValueError):
            parse_task({"task_type": "testing", "stage": "test"})
        with self.assertRaises(ValueError):
            parse_task({"task_id": "T-41", "task_type": "hacking", "stage": "test"})
        with self.assertRaises(ValueError):
            parse_task({"task_id": "T-42", "task_type": "testing", "stage": "nope"})


def main():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
