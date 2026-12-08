# -*- coding: utf-8 -*-
"""G5 · outbox 防丢重传门禁（W-002：spool 语义，workbuddy-mcp-tools-v0 §4.2/§5）。

判据（c008 P1「成果防丢失」）：
  ① 中枢不可达时 brainhub_submit_result 落本地 outbox，返回 PENDING_FLUSH，不丢成果；
  ② 任务状态不受影响（仍 running，无结果落库）；
  ③ 中枢恢复后，下一次工具调用前自动重放 outbox（幂等键防重复），outbox 清空；
  ④ 重放后结果落库：任务 running→review，result 与提交内容一致。
实现备注（W-001 实测踩坑）：进程内直跑（run_gates → G5 → stdio 子进程三级），
G5 自身平铺结构；中枢不可达→可用，用 uvicorn 线程切换模拟。
退出码：0=PASS，1=FAIL。禁 SKIP。
"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fresh_db_path, free_port, set_hub_env  # noqa: E402

set_hub_env(fresh_db_path())  # 必须在 import hub 之前

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from hub import bootstrap, config  # noqa: E402
from hub.app import app  # noqa: E402

SERVER_SRC = ROOT / "mcp" / "stdio_server.py"
PORT = free_port()
HUB_URL = f"http://127.0.0.1:{PORT}"
OUTBOX_DIR = tempfile.mkdtemp(prefix="brainhub_outbox_")
TASK_ID = "task-g5"
SUMMARY = "G5 防丢重传样本结果 ✓"


def _wait_port(port: int, timeout_s: float = 15.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    check(False, f"中枢端口 {port} 在 {timeout_s}s 内未就绪")


def _setup_db_and_identity() -> str:
    """建 owner/exec 身份 + 任务派发领取 + gate 放行（in-process httpx）。"""
    owner_key = bootstrap.bootstrap()
    import asyncio

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "agent-exec"})
            r = await c.post("/v0/agents/agent-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            exec_key = r.json()["key"]
            r = await c.post("/v0/gate/report", headers=owner,
                             json={"gates": {"G1": "PASS", "G2": "PASS",
                                             "G3": "PASS", "G4": "PASS"}})
            check(r.status_code == 200 and r.json()["release"] == 1,
                  f"gate/report 预期 release=1，实得 {r.text}")
            await c.post("/v0/tasks", headers=owner, json={"id": TASK_ID, "title": "G5"})
            r = await c.post(f"/v0/tasks/{TASK_ID}/assign", headers=owner,
                             json={"assignee": "agent-exec"})
            check(r.status_code == 200, f"assign 预期 200，实得 {r.text}")
            r = await c.post("/v0/queue/next",
                             headers={"X-Agent-ID": "agent-exec", "X-Agent-Key": exec_key})
            check(r.status_code == 200, f"claim 预期 200，实得 {r.status_code}: {r.text}")
        return exec_key

    return asyncio.run(run())


def _stdio_env(exec_key: str) -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["BRAINHUB_URL"] = HUB_URL
    env["BRAINHUB_AGENT_ID"] = "agent-exec"
    env["BRAINHUB_AGENT_KEY"] = exec_key
    env["BRAINHUB_OUTBOX_DIR"] = OUTBOX_DIR
    env["BRAINHUB_DB"] = config.DB_PATH
    return env


def _call_tool(proc, rid: int, name: str, arguments: dict) -> dict:
    proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                                  "params": {"name": name, "arguments": arguments}}) + "\n")
                     .encode("ascii"))
    proc.stdin.flush()
    frame = proc.stdout.readline()
    check(frame != b"", f"stdio server 提前退出（{name} 帧）")
    outer = json.loads(frame.decode("utf-8", errors="strict"))
    return json.loads(outer["result"]["content"][0]["text"])


def _db_row(sql: str, params=()):
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(sql, params).fetchall()  # fetchall 耗尽（W-001 踩坑纪律）
    conn.close()
    return [dict(r) for r in rows]


def main() -> None:
    exec_key = _setup_db_and_identity()

    # ---------- 阶段 1：中枢不可达 → PENDING_FLUSH + outbox 落盘 ----------
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SRC)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=_stdio_env(exec_key),
    )
    r = _call_tool(proc, 1, "brainhub_submit_result",
                   {"task_id": TASK_ID, "summary": SUMMARY,
                    "evidence": [{"kind": "log", "label": "g5", "inline": "ok"}]})
    check(r.get("status") == 0 and r.get("error", {}).get("code") == "PENDING_FLUSH",
          f"中枢不可达 submit 预期 PENDING_FLUSH，实得 {json.dumps(r, ensure_ascii=True)[:200]}")
    outbox_files = list(Path(OUTBOX_DIR).glob("*.json"))
    check(len(outbox_files) == 1,
          f"outbox 应恰落 1 个信封文件，实得 {[p.name for p in outbox_files]}")
    rows = _db_row("SELECT state, result FROM tasks WHERE id = ?", (TASK_ID,))
    check(rows and rows[0]["state"] == "running" and not rows[0]["result"],
          f"不可达期间任务不得改变状态/落结果，实得 {rows}")
    proc.kill()

    # ---------- 阶段 2：中枢恢复（uvicorn 线程） ----------
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT,
                                           log_level="error", lifespan="off"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    _wait_port(PORT)

    # ---------- 阶段 3：下一次调用前自动重放 → outbox 清空 → 结果落库 ----------
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SRC)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=_stdio_env(exec_key),
    )
    r = _call_tool(proc, 1, "brainhub_claim_task", {})
    replayed = r.get("outbox_replayed") or []
    check(len(replayed) == 1 and replayed[0].get("status") == 200,
          f"claim 前应重放 1 条且 200，实得 {json.dumps(r, ensure_ascii=True)[:300]}")
    check(not list(Path(OUTBOX_DIR).glob("*.json")),
          "重放成功后 outbox 应清空")
    rows = _db_row("SELECT state, result FROM tasks WHERE id = ?", (TASK_ID,))
    check(rows and rows[0]["state"] == "review" and rows[0]["result"] == SUMMARY,
          f"重放后任务应 running→review 且 result 一致，实得 {rows}")
    proc.kill()
    server.should_exit = True
    t.join(timeout=5)

    print("[PASS] G5 outbox 防丢重传：不可达落盘 PENDING_FLUSH 不丢成果 + 状态不受影响 + "
          "恢复后调用前自动重放幂等 + 结果落库 running→review")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G5 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
