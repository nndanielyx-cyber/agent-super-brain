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
        # R-001：重试耗尽也必须落账——失败证据记录（不伪造稳定快照）
        recs = self.dispatch.by_task("T-12")
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        self.assertEqual(rec["error_code"], "E-SNAPSHOT-UNSTABLE")
        self.assertFalse(rec["snapshot_valid"])            # 显式标记：不可回放
        self.assertIsNone(rec["replay_snapshot"])          # 不伪造稳定快照
        self.assertGreaterEqual(len(rec["unstable_evidence"]["attempts"]), 4)
        self.assertIn("partial_decision_inputs", rec["unstable_evidence"]["attempts"][0])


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




# ============================================================
# 8. H-025 修订项：JCS 标准向量 / 拒收持久化 / 回放完整性 / 原子性 / NFC 键
# ============================================================
class TestH025Fixes(Base):
    # ---- R-004：ECMAScript Number::toString 标准边界向量 ----
    def test_jcs_es6_number_vectors(self):
        from jcs import jcs as _jcs
        vectors = [
            (1e-6, "0.000001"), (1e-7, "1e-7"),
            (1e20, "100000000000000000000"), (1e21, "1e+21"),
            (-0.0, "0"), (0.1, "0.1"), (123.456, "123.456"), (2.0, "2"),
            (5e-324, "5e-324"), (1.7976931348623157e308, "1.7976931348623157e+308"),
        ]
        for val, expect in vectors:
            self.assertEqual(_jcs(val), expect, "jcs(%r)" % val)

    def test_jcs_non_finite_rejected(self):
        from jcs import jcs as _jcs, JcsError
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(JcsError):
                _jcs(bad)

    # ---- R-005：拒收批次持久化 + 重启恢复 ----
    def test_rejected_persist_across_restart(self):
        self.seed_std()
        n0 = len(self.ledger.rejected_batches())
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([identity_row("", [], seq=1)], "b-bad", T0)
        self.assertEqual(len(self.ledger.rejected_batches()), n0 + 1)
        self.assertTrue(os.path.exists(self.ledger_path + ".rejected.jsonl"))
        ledger2 = IdentityLedger(self.ledger_path)      # 重启：拒收记录可追溯
        self.assertEqual(len(ledger2.rejected_batches()), n0 + 1)
        self.assertEqual(ledger2.valid_rows(), self.ledger.valid_rows())

    def test_rejected_rows_enter_candidate_set_after_restart(self):
        # 拒收行经留痕进入候选全集（rejected_batch 处置），重启后仍在
        self.seed_std()
        r = rule_row("AI-777", "implementation", "execute", seq=50)
        r["identity_id"] = ""                            # 非法行 → 整批拒收
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([r], "b-rej", iso())
        ledger2 = IdentityLedger(self.ledger_path)
        registry2 = Registry(ledger2)
        _, internal = registry2.registry_read_rule(iso(60000), "implementation", "execute")
        self.assertTrue(any(t["disposition"] == "rejected_batch"
                            for t in internal["filter_trace"]))

    # ---- 补强 2：程序化入参 NFC 键冲突 → 整批拒收 ----
    def test_nfc_key_collision_rejected(self):
        r = rule_row("AI-700", "implementation", "execute", seq=1)
        r["rule_content"] = {"caf\u00e9": 1, "cafe\u0301": 2}   # NFC 后同名键
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([r], "b-nfckey", T0)

    # ---- R-002：回放完整性——篡改状态行内容（排序键不变）→ 检出 ----
    def test_replay_tampered_state_content_detected(self):
        self.seed_std()
        result = route({"task_id": "T-60", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        snap = result["replay_snapshot"]
        snap["decision_inputs"]["selected"]["identity_state"]["state"] = "working"  # 篡改状态值
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    def test_replay_tampered_identity_row_detected(self):
        self.seed_std()
        result = route({"task_id": "T-61", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        snap = result["replay_snapshot"]
        snap["decision_inputs"]["identity_row"]["capabilities"] = ["everything"]    # 篡改能力清单
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("identity_row fingerprint invalid", rep["differences"][0])

    def test_replay_tampered_state_candidate_fingerprint_detected(self):
        self.seed_std()
        result = route({"task_id": "T-62", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        snap = result["replay_snapshot"]
        snap["decision_inputs"]["identity_state_candidates"][0]["state"] = "retired"  # 篡改状态候选
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    # ---- R-003：身份未登记的回放错误码一致 ----
    def test_replay_identity_unknown_consistent(self):
        self.ledger.append_batch([state_row("AI-900", "idle", seq=1),
                                  rule_row("AI-900", "implementation", "execute", seq=2)],
                                 "b-1", T0)
        result = route({"task_id": "T-63", "task_type": "implementation", "stage": "execute"},
                       self.registry, as_of_time=iso())
        self.assertEqual(result["error_code"], "E-IDENTITY-UNKNOWN")
        rep = replay(result["replay_snapshot"])
        self.assertTrue(rep["consistent"], rep["differences"])
        self.assertEqual(rep["rerun"]["error_code"], "E-IDENTITY-UNKNOWN")   # 不再误判 STATE-UNKNOWN

    # ---- 补强 1：commit_dispatch 临界区原子性 ----

    # ---- H-027：拒收声明不能只信轨迹自声明 ----
    def test_replay_forged_rejected_batch_disposition_fails_closed(self):
        # 有效候选删指纹 + 伪造 rejected_batch 轨迹 → 必须检出（不能当正常拒收绕过）
        snap = self._dispatched("T-80")
        di = snap["decision_inputs"]
        trace = di["rule_filter_trace"]
        idx = next(i for i, t in enumerate(trace)
                   if t["disposition"] in ("selected", "loser", "future_effective"))
        di["rule_candidates"][idx].pop("fingerprint", None)
        trace[idx]["candidate_fingerprint"] = "unverified"   # 连轨迹指纹声明一起伪造
        trace[idx]["disposition"] = "rejected_batch"
        trace[idx]["reason"] = "batch_rejected"
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("not backed by evidence", " ".join(rep["differences"]))

    def test_replay_tampered_disposition_with_valid_fingerprint_fails_closed(self):
        # 保留合法指纹、仅把非选中行伪造成 rejected_batch → 证据背书缺失必检出
        snap = self._dispatched("T-81")
        di = snap["decision_inputs"]
        trace = di["rule_filter_trace"]
        idx = next(i for i, t in enumerate(trace)
                   if t["disposition"] in ("selected", "loser", "future_effective"))
        row = di["rule_candidates"][idx]
        row.pop("fingerprint", None)
        row["fingerprint"] = "sha256-v2:0000000000000000000000000000000000000000000000000000000000000000"  # 有指纹形态（内容无效与否由证据背书判定）
        trace[idx]["disposition"] = "rejected_batch"
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    def test_replay_trace_missing_entry_fails_closed(self):
        snap = self._dispatched("T-82")
        di = snap["decision_inputs"]
        di["rule_filter_trace"].pop()                 # 缺项：轨迹数 < 候选数
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("1:1", " ".join(rep["differences"]))

    def test_replay_trace_duplicate_ref_fails_closed(self):
        snap = self._dispatched("T-83")
        di = snap["decision_inputs"]
        di["rule_filter_trace"].append(dict(di["rule_filter_trace"][0]))  # 重复 record_ref
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("1:1", " ".join(rep["differences"]))

    def test_replay_trace_out_of_range_ref_fails_closed(self):
        snap = self._dispatched("T-84")
        di = snap["decision_inputs"]
        di["rule_filter_trace"][0]["record_ref"] = 99   # 越界
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    def test_replay_genuine_rejected_row_with_evidence_passes(self):
        # 真实拒收行：轨迹 + 证据齐备 → 回放一致（不误伤）
        snap = self._dispatched("T-85")
        di = snap["decision_inputs"]
        rej = {"identity_id": "AI-000", "record_type": "route_rule", "sequence": 0,
               "effective_at": T0, "state": "", "rule_content": "",
               "rule_version": "", "capabilities": [], "source_task_id": ""}
        di["rule_candidates"].append(rej)
        di["rule_filter_trace"].append({"record_ref": len(di["rule_candidates"]) - 1,
                                        "candidate_fingerprint": "unverified",
                                        "disposition": "rejected_batch",
                                        "reason": "batch_rejected"})
        di.setdefault("rejected_batches_evidence", []).append(
            {"batch_id": "b-genuine", "reason": "schema invalid", "row": rej})
        rep = replay(snap)
        self.assertTrue(rep["consistent"], rep["differences"])


    # ---- H-028-01：证据读取失败不得静默降级（fail closed，无派发） ----
    def test_evidence_read_failure_blocks_dispatch(self):
        self.seed_std()
        def boom():
            raise RuntimeError("ledger rejected_rows read failed")
        self.ledger.rejected_rows = boom
        with self.assertRaises(RuntimeError):
            route({"task_id": "T-90", "task_type": "implementation", "stage": "execute",
                   "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(len(self.dispatch.records), 0)   # 无派发落账

    # ---- H-028-02：证据与候选行对象独立（deepcopy 解别名） ----
    def test_evidence_object_independence(self):
        self.seed_std()
        bad = rule_row("AI-777", "implementation", "execute", seq=50)
        bad["identity_id"] = ""
        with self.assertRaises(LedgerError):
            self.ledger.append_batch([bad], "b-rej-x", iso())   # 整批拒收留痕
        result = route({"task_id": "T-91", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        di = result["replay_snapshot"]["decision_inputs"]
        rej_idx = [i for i, t in enumerate(di["rule_filter_trace"])
                   if t["disposition"] == "rejected_batch"]
        self.assertTrue(rej_idx)
        i = rej_idx[0]
        # 候选行与证据行不是同一对象
        ev_rows = [e["row"] for e in di["rejected_batches_evidence"]]
        self.assertTrue(all(di["rule_candidates"][i] is not r for r in ev_rows))
        # 篡改候选对象不影响证据副本
        di["rule_candidates"][i]["state"] = "TAMPERED"
        self.assertTrue(all(r.get("state") != "TAMPERED" for r in ev_rows))

    # ---- H-028-03：轨迹/证据结构验证层 ----
    def test_replay_malformed_evidence_fails_closed(self):
        snap = self._dispatched("T-92")
        snap["decision_inputs"]["rejected_batches_evidence"] = [{"row": "not-a-dict"}]
        rep = replay(snap)                                    # 不抛异常，规范化 fail closed
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("malformed entry", " ".join(rep["differences"]))

    def test_replay_duplicate_evidence_fails_closed(self):
        snap = self._dispatched("T-93")
        di = snap["decision_inputs"]
        row = {"identity_id": "AI-000", "record_type": "route_rule", "sequence": 0,
               "effective_at": T0, "state": "", "rule_content": "",
               "rule_version": "", "capabilities": [], "source_task_id": ""}
        entry = {"batch_id": "b-dup", "reason": "schema invalid", "row": row}
        di["rejected_batches_evidence"] = [entry, dict(entry)]   # 整条重复
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("duplicate entry", " ".join(rep["differences"]))

    def test_replay_bool_record_ref_fails_closed(self):
        snap = self._dispatched("T-94")
        snap["decision_inputs"]["rule_filter_trace"][0]["record_ref"] = True   # bool 冒充 int
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    def test_replay_disposition_enum_fails_closed(self):
        snap = self._dispatched("T-95")
        snap["decision_inputs"]["rule_filter_trace"][0]["disposition"] = "bogus"
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    def test_replay_reason_mismatch_fails_closed(self):
        snap = self._dispatched("T-96")
        trace = snap["decision_inputs"]["rule_filter_trace"][0]
        trace["disposition"] = "selected"
        trace["reason"] = "bogus_reason"                      # 与处置类型不一致
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])

    def test_replay_trace_fingerprint_mismatch_fails_closed(self):
        snap = self._dispatched("T-97")
        snap["decision_inputs"]["rule_filter_trace"][0]["candidate_fingerprint"] = \
            "sha256-v2:" + "0" * 64                           # 与候选行实际指纹不一致
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("1:1/structural", " ".join(rep["differences"]))


    # ---- H-029：身份登记冲突（identity_row=None）的回放错误码一致 ----
    def test_replay_identity_ambiguous_consistent(self):
        self.seed_std()
        # 同批次两行 AI-002 登记行同 effective_at + sequence + batch_id，内容不同 → 并列冲突
        a = identity_row("AI-002", ["implementation", "testing"], eff=T0, seq=20)
        b = identity_row("AI-002", ["implementation", "testing", "extra"], eff=T0, seq=20)
        self.ledger.append_batch([a, b], "b-conflict", T0)
        result = route({"task_id": "T-98", "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["error_code"], "E-AMBIGUOUS-RECORD")
        self.assertIsNone(result["replay_snapshot"]["decision_inputs"]["identity_row"])
        rep = replay(result["replay_snapshot"])
        self.assertTrue(rep["consistent"], rep["differences"])       # 不再误判 UNKNOWN
        self.assertEqual(rep["rerun"]["error_code"], "E-AMBIGUOUS-RECORD")

    def test_commit_dispatch_critical_section(self):
        self.seed_std()
        seen = {}

        def hook():
            seen["version_in_hook"] = self.ledger.ledger_version
            # 临界区内注入台账写入（同锁重入，串行执行）
            self.ledger.append_batch([identity_row("AI-99", ["x"], seq=88)], "b-hook", iso())

        resp = self.registry.commit_dispatch(
            {"task_id": "T-hook", "attempt_id": "A-1", "outcome": "dispatched",
             "identity_id": "AI-002", "error_code": None, "replay_snapshot": None,
             "committed_at": iso()},
            "snap-1", race_hook=hook)
        self.assertTrue(resp["committed"])
        self.assertEqual(seen["version_in_hook"], 1)     # 校验通过时版本未变（临界区内完成）
        self.assertEqual(len(self.dispatch.records), 1)  # 派发记录完整落账


    # ---- H-026：JCS 负数序列化（负号不得丢失） ----
    def test_jcs_negative_number_vectors(self):
        from jcs import jcs as _jcs
        vectors = [
            (-1.5, "-1.5"), (-0.1, "-0.1"), (-123.456, "-123.456"),
            (-1e-6, "-0.000001"), (-1e-7, "-1e-7"), (-2.0, "-2"),
            (-1e20, "-100000000000000000000"), (-1e21, "-1e+21"),
            (-1.7976931348623157e308, "-1.7976931348623157e+308"),
        ]
        for val, expect in vectors:
            self.assertEqual(_jcs(val), expect, "jcs(%r)" % val)
        self.assertEqual(_jcs(-0.0), "0")          # -0 仍归一为 0

    # ---- H-026：有效记录缺指纹 → fail closed ----
    def _dispatched(self, task_id):
        self.seed_std()
        result = route({"task_id": task_id, "task_type": "implementation", "stage": "execute",
                        "capabilities": ["implementation"]}, self.registry, as_of_time=iso())
        self.assertEqual(result["outcome"], "dispatched")
        return result["replay_snapshot"]

    def test_replay_missing_rule_candidate_fingerprint_fails_closed(self):
        snap = self._dispatched("T-70")
        del snap["decision_inputs"]["rule_candidates"][0]["fingerprint"]
        snap["decision_inputs"]["rule_filter_trace"][0]["candidate_fingerprint"] = "unverified"
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("missing fingerprint", rep["differences"][0])

    def test_replay_missing_identity_row_fingerprint_fails_closed(self):
        snap = self._dispatched("T-71")
        del snap["decision_inputs"]["identity_row"]["fingerprint"]   # 登记副本不走轨迹，直查缺指纹
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("identity_row missing fingerprint", rep["differences"][0])

    def test_replay_missing_state_candidate_fingerprint_fails_closed(self):
        snap = self._dispatched("T-72")
        del snap["decision_inputs"]["identity_state_candidates"][0]["fingerprint"]
        snap["decision_inputs"]["identity_state_filter_trace"][0]["candidate_fingerprint"] = "unverified"
        rep = replay(snap)
        self.assertFalse(rep["consistent"])
        self.assertTrue(rep["fail_closed"])
        self.assertIn("missing fingerprint", rep["differences"][0])

    def test_replay_rejected_row_without_fingerprint_allowed(self):
        # 拒收留痕行（disposition=rejected_batch）无指纹属正常，不触发 fail closed
        snap = self._dispatched("T-73")
        rej = {"identity_id": "", "record_type": "route_rule", "sequence": 0,
               "effective_at": T0, "state": "", "rule_content": "",
               "rule_version": "", "capabilities": [], "source_task_id": ""}
        di = snap["decision_inputs"]
        di["rule_candidates"].append(rej)
        di["rule_filter_trace"].append({"record_ref": len(di["rule_candidates"]) - 1,
                                        "candidate_fingerprint": "unverified",
                                        "disposition": "rejected_batch",
                                        "reason": "batch_rejected"})
        # H-027：拒收豁免须独立证据背书——补决策时点拒收留痕证据
        di.setdefault("rejected_batches_evidence", []).append(
            {"batch_id": "b-rej-manual", "reason": "schema invalid", "row": rej})
        rep = replay(snap)
        self.assertTrue(rep["consistent"], rep["differences"])

    def test_commit_dispatch_concurrent_workers(self):
        import threading
        self.seed_std()
        outcomes = {"committed": 0, "version_changed": 0}

        def worker(i):
            try:
                self.registry.commit_dispatch(
                    {"task_id": "T-conc-%d" % i, "attempt_id": "A-1", "outcome": "dispatched",
                     "identity_id": "AI-002", "error_code": None, "replay_snapshot": None,
                     "committed_at": iso()},
                    "snap-1")
                outcomes["committed"] += 1
            except RegistryError as e:
                self.assertEqual(e.code, "E-LEDGER-VERSION-CHANGED")
                outcomes["version_changed"] += 1

        def writer():
            for j in range(5):
                self.ledger.append_batch(
                    [identity_row("AI-9%d" % j, ["x"], seq=50 + j)], "b-w-%d" % j, iso())

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        wt = threading.Thread(target=writer)
        for t in threads + [wt]:
            t.start()
        for t in threads + [wt]:
            t.join()
        self.assertEqual(outcomes["committed"] + outcomes["version_changed"], 8)
        self.assertEqual(self.ledger.ledger_version, 6)          # 1 种子 + 5 写入，无撕裂
        self.assertEqual(len(self.dispatch.records), outcomes["committed"])  # 零部分写入

def main():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
