#!/usr/bin/env python3
"""Five-stage update cycle with self-check and test gates."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

STATE_NAME = ".cycle-state.json"
LEDGER_NAME = "更新轮次台账.md"


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def state_path(root: Path) -> Path:
    return root / STATE_NAME


def ledger_path(root: Path) -> Path:
    return root / "ledger" / LEDGER_NAME


def load_state(root: Path) -> dict:
    path = state_path(root)
    if not path.exists():
        return {"rounds": [], "current": None}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(root: Path, state: dict) -> None:
    state_path(root).write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def current_round(state: dict) -> dict | None:
    current = state.get("current")
    if not current:
        return None
    for item in state.get("rounds", []):
        if item.get("id") == current:
            return item
    return None


def append_ledger(root: Path, row: str) -> None:
    path = ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(
            "# 更新轮次台账\n\n| 轮次 | 时间 | 阶段 | 说明 |\n| --- | --- | --- | --- |\n",
            encoding="utf-8",
        )
    with path.open("a", encoding="utf-8") as handle:
        handle.write(row.rstrip() + "\n")


def ledger_row(round_id: str, stage: str, note: str) -> str:
    return f"| {round_id} | {now()} | {stage} | {note.replace('|', '/')} |"


def require_round(state: dict) -> dict:
    item = current_round(state)
    if item is None:
        raise SystemExit("没有进行中轮次，请先执行 start")
    return item


def run_script(script: str, args: list[str]) -> int:
    path = Path(__file__).with_name(script)
    return subprocess.call([sys.executable, str(path), *args])


def cmd_start(root: Path, state: dict, learn: str) -> int:
    rounds = state.setdefault("rounds", [])
    next_no = len(rounds) + 1
    round_id = f"R-{next_no:03d}"
    item = {
        "id": round_id,
        "stage": "update",
        "learn": learn,
        "notes": [],
        "selfcheck_ok": False,
        "test_ok": False,
        "closed": False,
    }
    rounds.append(item)
    state["current"] = round_id
    save_state(root, state)
    append_ledger(root, ledger_row(round_id, "start", learn))
    print(f"{round_id} 已启动：{learn}")
    return 0


def cmd_stage_note(root: Path, state: dict, stage: str, note: str) -> int:
    item = require_round(state)
    item["stage"] = stage
    item["notes"].append(f"{stage}: {note}")
    save_state(root, state)
    append_ledger(root, ledger_row(item["id"], stage, note))
    print(f"{item['id']} {stage}：{note}")
    return 0


def cmd_check(root: Path, state: dict) -> int:
    item = require_round(state)
    code = run_script("selfcheck.py", ["--root", str(root)])
    item["selfcheck_ok"] = code == 0
    item["stage"] = "check"
    save_state(root, state)
    append_ledger(
        root,
        ledger_row(item["id"], "check", "自检通过" if code == 0 else "自检未通过"),
    )
    return code


def cmd_test(root: Path, state: dict, standalone: bool) -> int:
    if standalone:
        print("独立体检模式：不检查进行中轮次")
        code_a = run_script("selfcheck.py", ["--root", str(root)])
        code_b = run_script(
            "verify_baseline.py",
            ["--root", str(root), "--baseline", str(root / "BASELINE.md")],
        )
        return 0 if code_a == 0 and code_b == 0 else 1

    item = require_round(state)
    code_a = run_script("selfcheck.py", ["--root", str(root)])
    code_b = run_script(
        "verify_baseline.py",
        ["--root", str(root), "--baseline", str(root / "BASELINE.md")],
    )
    item["test_ok"] = code_a == 0 and code_b == 0
    item["stage"] = "test"
    save_state(root, state)
    append_ledger(
        root,
        ledger_row(item["id"], "test", "测试通过" if item["test_ok"] else "测试未通过"),
    )
    return 0 if item["test_ok"] else 1


def cmd_close(root: Path, state: dict, note: str) -> int:
    item = require_round(state)
    if not item["selfcheck_ok"]:
        print("拒绝闭环：自检未通过或尚未执行 check")
        return 2
    if not item["test_ok"]:
        print("拒绝闭环：测试未通过或尚未执行 test")
        return 2
    item["closed"] = True
    item["stage"] = "closed"
    state["current"] = None
    save_state(root, state)
    append_ledger(
        root,
        ledger_row(item["id"], "close", f"闭环：{note}"),
    )
    print(f"{item['id']} 已闭环：{note}")
    return 0


def cmd_status(state: dict) -> int:
    item = current_round(state)
    if item is None:
        print("无进行中轮次")
        return 0
    print(json.dumps(item, ensure_ascii=False, indent=2))
    return 0


def cmd_list(state: dict) -> int:
    for item in state.get("rounds", []):
        flags = f"selfcheck={'Y' if item['selfcheck_ok'] else 'N'} test={'Y' if item['test_ok'] else 'N'} closed={'Y' if item['closed'] else 'N'}"
        print(f"{item['id']}  stage={item['stage']}  {flags}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="workspace root")
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start")
    p_start.add_argument("--learn", required=True)

    p_update = sub.add_parser("update")
    p_update.add_argument("--note", required=True)

    sub.add_parser("check")

    p_fix = sub.add_parser("fix")
    p_fix.add_argument("--note", required=True)

    p_test = sub.add_parser("test")
    p_test.add_argument("--standalone", action="store_true")

    p_close = sub.add_parser("close")
    p_close.add_argument("--note", required=True)

    sub.add_parser("status")
    sub.add_parser("list")

    args = parser.parse_args()
    root = Path(args.root).expanduser().resolve()
    state = load_state(root)

    if args.command == "start":
        return cmd_start(root, state, args.learn)
    if args.command == "update":
        return cmd_stage_note(root, state, "update", args.note)
    if args.command == "check":
        return cmd_check(root, state)
    if args.command == "fix":
        return cmd_stage_note(root, state, "fix", args.note)
    if args.command == "test":
        return cmd_test(root, state, args.standalone)
    if args.command == "close":
        return cmd_close(root, state, args.note)
    if args.command == "status":
        return cmd_status(state)
    if args.command == "list":
        return cmd_list(state)
    return 2


if __name__ == "__main__":
    sys.exit(main())
