# -*- coding: utf-8 -*-
"""种子台账：M1 测试与演示用身份登记 + 路由规则（只追加；示意映射见 T003_DESIGN §4）。

用法：python3 seed_ledger.py   （ledger/identity_ledger.jsonl 不存在时创建）
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ledger import validate_row

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER_PATH = os.path.join(HERE, "ledger", "identity_ledger.jsonl")
T0 = "2026-01-01T00:00:00.000Z"

IDENTITIES = [
    ("AI-001", ["architecture_design", "code_review"]),   # 架构 Agent
    ("AI-002", ["implementation", "testing"]),            # 执行 Agent
    ("AI-006", ["testing", "verification"]),              # Codex（独立测试/验证员）
    ("HUMAN-001", ["acceptance"]),                        # 库主（人工确认节点，非 AI 路由目标）
]

ROUTES = [
    ("architecture", "design", "AI-001", "v1"),
    ("implementation", "execute", "AI-002", "v1"),
    ("code_review", "review", "AI-001", "v1"),
    ("testing", "test", "AI-002", "v1"),
    # acceptance / accept 为人工确认节点，不登记 AI 路由规则（设计 §4 明确）
]


def main():
    os.makedirs(os.path.dirname(LEDGER_PATH), exist_ok=True)
    if os.path.exists(LEDGER_PATH):
        print("ledger already exists: %s" % LEDGER_PATH)
        return 0
    rows = []
    for identity_id, caps in IDENTITIES:
        rows.append({"identity_id": identity_id, "record_type": "identity",
                     "sequence": len(rows) + 1, "effective_at": T0,
                     "state": "", "rule_content": "", "rule_version": "",
                     "capabilities": caps, "source_task_id": ""})
    for identity_id, _caps in IDENTITIES:
        rows.append({"identity_id": identity_id, "record_type": "identity_state",
                     "sequence": len(rows) + 1, "effective_at": T0,
                     "state": "idle", "rule_content": "", "rule_version": "",
                     "capabilities": [], "source_task_id": ""})
    for task_type, stage, target, ver in ROUTES:
        rows.append({"identity_id": target, "record_type": "route_rule",
                     "sequence": len(rows) + 1, "effective_at": T0,
                     "state": "", "rule_content": {"task_type": task_type, "stage": stage},
                     "rule_version": ver, "capabilities": [], "source_task_id": ""})
    batch_id = "seed-001"
    normalized = []
    for r in rows:
        r2 = dict(r)
        r2["batch_id"] = batch_id
        normalized.append(validate_row(r2))          # 规范化 + 指纹（schema 校验先行）
    batch = {"batch_id": batch_id, "committed_at": T0, "rows": normalized}
    with open(LEDGER_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps(batch, ensure_ascii=False) + "\n")
    print("seeded %d rows -> %s" % (len(rows), LEDGER_PATH))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
