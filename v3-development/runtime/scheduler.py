# -*- coding: utf-8 -*-
"""调度运行时编排（M1）：Task Parser + Scheduler。

用法（种子台账 + 示例路由）：
    python3 scheduler.py demo
"""

import sys

from ledger import IdentityLedger, LedgerError
from registry import Registry
from receipts import DispatchLedger
from router import route
from replay import replay as replay_snapshot
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER_PATH = os.path.join(HERE, "ledger", "identity_ledger.jsonl")
DISPATCH_PATH = os.path.join(HERE, "ledger", "dispatch_ledger.jsonl")

TASK_TYPES = ("architecture", "implementation", "code_review", "testing", "acceptance")
STAGES = ("design", "execute", "review", "test", "accept")


class TaskParserError(ValueError):
    pass


def parse_task(raw):
    """解析任务输入：task_id / task_type / stage 必填；capabilities、constraints 可选。"""
    if not isinstance(raw, dict):
        raise TaskParserError("task input must be an object")
    for k in ("task_id", "task_type", "stage"):
        if not raw.get(k):
            raise TaskParserError("missing required field: %s" % k)
    if raw["task_type"] not in TASK_TYPES:
        raise TaskParserError("task_type out of enum: %r" % raw["task_type"])
    if raw["stage"] not in STAGES:
        raise TaskParserError("stage out of enum: %r" % raw["stage"])
    task = {
        "task_id": raw["task_id"],
        "task_type": raw["task_type"],
        "stage": raw["stage"],
        "capabilities": list(raw.get("capabilities") or []),
        "constraints": list(raw.get("constraints") or []),
    }
    if raw.get("attempt_id"):
        task["attempt_id"] = raw["attempt_id"]
    return task


class Scheduler:
    def __init__(self, ledger_path=LEDGER_PATH, dispatch_path=DISPATCH_PATH):
        self.ledger = IdentityLedger(ledger_path)
        self.dispatch_ledger = DispatchLedger(dispatch_path)
        self.registry = Registry(self.ledger, self.dispatch_ledger)

    def submit(self, raw_task, as_of_time=None):
        task = parse_task(raw_task)
        return route(task, self.registry, as_of_time=as_of_time)

    def replay_task(self, replay_snapshot_obj):
        return replay_snapshot(replay_snapshot_obj)


def main(argv):
    if argv and argv[0] == "demo":
        sched = Scheduler()
        result = sched.submit({"task_id": "T-DEMO-1", "task_type": "implementation",
                               "stage": "execute", "capabilities": ["implementation"]})
        print("outcome=%s identity=%s error=%s" %
              (result["outcome"], result.get("identity_id"), result.get("error_code")))
        return 0
    print("usage: python3 scheduler.py demo")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
