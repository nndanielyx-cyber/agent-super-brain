# -*- coding: utf-8 -*-
"""派发账与回执机制（IC-002）：派发记录 + 执行回执 + 架构审查 + 库主验收，三类独立追加。

- append-only JSONL；互不覆盖
- 任务完成 = 执行回执 + 架构审查(approved) + 库主验收(accepted) 三者齐备（缺一不得标记完成）
- 库主验收为人工确认节点，AI 不得代行（acceptance 记录须 accepted_by=HUMAN-001 类）
"""

import json
import os

RECEIPT_CLASSES = ("execution", "review", "acceptance")
HUMAN_ACCEPTORS = ("HUMAN-001",)  # 人工确认节点：库主


class DispatchLedger:
    def __init__(self, path):
        self.path = path
        self.records = []
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        self.records.append(json.loads(line))

    def append(self, record):
        self.records.append(record)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    # ---------- 查询 ----------
    def by_task(self, task_id, attempt_id=None, receipt_class=None):
        out = []
        for r in self.records:
            if r.get("task_id") != task_id:
                continue
            if attempt_id is not None and r.get("attempt_id") != attempt_id:
                continue
            if receipt_class is not None and r.get("receipt_class") != receipt_class:
                continue
            out.append(r)
        return out

    def execution_receipt(self, task_id, attempt_id):
        recs = self.by_task(task_id, attempt_id, "execution")
        return recs[-1] if recs else None

    def review(self, task_id, attempt_id):
        recs = self.by_task(task_id, attempt_id, "review")
        return recs[-1] if recs else None

    def acceptance(self, task_id, attempt_id):
        recs = self.by_task(task_id, attempt_id, "acceptance")
        return recs[-1] if recs else None

    def is_complete(self, task_id, attempt_id):
        """执行(success) + 审查(approved) + 验收(accepted) 三者齐备。"""
        ex = self.execution_receipt(task_id, attempt_id)
        rv = self.review(task_id, attempt_id)
        ac = self.acceptance(task_id, attempt_id)
        return bool(ex and ex.get("result") == "success"
                    and rv and rv.get("review") == "approved"
                    and ac and ac.get("acceptance") == "accepted")

    # ---------- 追加接口 ----------
    def append_execution_receipt(self, task_id, attempt_id, result, evidence, executed_at):
        assert result in ("success", "failed", "blocked")
        rec = {"task_id": task_id, "attempt_id": attempt_id, "receipt_class": "execution",
               "result": result, "evidence": evidence, "executed_at": executed_at}
        self.append(rec)
        return rec

    def append_review(self, task_id, attempt_id, reviewer_id, review, review_basis, reviewed_at):
        assert review in ("approved", "rejected", "needs_revision")
        rec = {"task_id": task_id, "attempt_id": attempt_id, "receipt_class": "review",
               "reviewer_id": reviewer_id, "review": review, "review_basis": review_basis,
               "reviewed_at": reviewed_at}
        self.append(rec)
        return rec

    def append_acceptance(self, task_id, attempt_id, accepted_by, acceptance,
                          acceptance_basis, accepted_at):
        """人工确认节点：accepted_by 必须是人工身份，AI 不得代行。"""
        assert acceptance in ("accepted", "rejected")
        if accepted_by not in HUMAN_ACCEPTORS:
            raise ValueError("acceptance is a human-only node; AI may not act for the owner")
        rec = {"task_id": task_id, "attempt_id": attempt_id, "receipt_class": "acceptance",
               "accepted_by": accepted_by, "acceptance": acceptance,
               "acceptance_basis": acceptance_basis, "accepted_at": accepted_at}
        self.append(rec)
        return rec
