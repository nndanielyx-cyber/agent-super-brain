# -*- coding: utf-8 -*-
"""G6 · 运行时权威判据门禁（C-009，W-004）。

A28–A30 消息模型全量对齐（C-009 §1）：
  - A28 GET /v0/messages/{id} 字段 ⊇ 14 项（sender/recipient 为 role+agent_id 对象）
    且 evidence 关联数组必出；
  - A29 PRAGMA table_info(messages) ⊇ 14 存储列；无 delivered / 无旧 payload 列；
  - A30 单条额外 key ⊆ {acked_at}；列表额外 key ⊆ {acked_at, next_cursor}。
A31–A34 archived 定时归档（C-009 §2）：
  - A31 DAYS=0 不归档；A32 TEST_SECONDS=2 等 3s 内 archived；
  - A33 连续两次触发第二次 0 行；A34 归档进行中并发 claim 无未捕获 SQLITE_BUSY。
B13–B18 L3 本机通知（C-009 §3）：
  - B13 首次通知 1 次 + 状态文件写入 release_at；B14 同 release_at 不重复；
  - B15 回滚再放行（新 release_at）再通知；B16 BRAINHUB_NOTIFY=0 不调用；
  - B17 mock TimeoutExpired → claim 正常 + stderr notify failed；B18 claim 耗时不含通知。
退出码：0=PASS，1=FAIL。禁 SKIP。
"""
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import RC_FAIL, check, free_port, fresh_db_path, set_hub_env, ROOT  # noqa: E402

set_hub_env(fresh_db_path())  # 必须在 import hub 之前

STATE_DIR = tempfile.mkdtemp(prefix="brainhub_state_")
OUTBOX_DIR = tempfile.mkdtemp(prefix="brainhub_outbox_")
os.environ["BRAINHUB_STATE_DIR"] = STATE_DIR
os.environ["BRAINHUB_OUTBOX_DIR"] = OUTBOX_DIR

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from hub import archive, bootstrap, config, db  # noqa: E402
from hub.app import app  # noqa: E402

# mcp 名被 site-packages 的 MCP SDK 抢占：按文件路径直接加载本仓 stdio server 模块
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "brainhub_stdio_server", ROOT / "mcp" / "stdio_server.py")
mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp)

PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}"
PASS_GATES = {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}

REQUIRED_TOP = {"id", "created_at", "sender", "recipient", "type", "refs",
                "payload", "evidence", "status", "correlation_id", "client_msg_id", "cycle"}
REQUIRED_COLS = {"id", "created_at", "sender_role", "sender_id", "recipient_role",
                 "recipient_id", "type", "payload_json", "refs_json", "status",
                 "correlation_id", "client_msg_id", "cycle", "acked_at"}


def _wait_port(port: int, timeout_s: float = 15.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    check(False, f"中枢端口 {port} 在 {timeout_s}s 内未就绪")


def _seed_old_acked(client_msg_id: str) -> None:
    """直插一条 acked_at=2020 的旧消息（归档判定用）。"""
    conn = sqlite3.connect(config.DB_PATH)
    try:
        conn.execute(
            "INSERT INTO messages (sender_id, sender_role, recipient_id, recipient_role, "
            "type, payload_json, refs_json, correlation_id, client_msg_id, cycle, "
            "status, acked_at, created_at) "
            "VALUES ('system','system','owner','owner','system.event','{}',NULL,'g6-seed',"
            "?,1,'acked','2020-01-01T00:00:00.000+00:00','2020-01-01T00:00:00.000+00:00')",
            (client_msg_id,),
        )
        conn.commit()
    finally:
        conn.close()


def _msg_status(client_msg_id: str) -> str:
    conn = sqlite3.connect(config.DB_PATH)
    try:
        rows = conn.execute(
            "SELECT status FROM messages WHERE client_msg_id = ?", (client_msg_id,)
        ).fetchall()  # fetchall 耗尽（W-001 踩坑纪律）
    finally:
        conn.close()
    return rows[0][0] if rows else "<missing>"


def main() -> None:
    owner_key = bootstrap.bootstrap()
    db.pin_wal()  # A34 根治：lifespan=off 不触发 startup，此处显式锚定常开连接
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT,
                                           log_level="error", lifespan="off"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    _wait_port(PORT)

    with httpx.Client(base_url=BASE, timeout=15) as c:
        owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
        c.post("/v0/agents/register", headers=owner, json={"agent_id": "agent-exec"})
        r = c.post("/v0/agents/agent-exec/grant-role", headers=owner,
                   json={"role": "executor"})
        exec_key = r.json()["key"]
        exec_h = {"X-Agent-ID": "agent-exec", "X-Agent-Key": exec_key}
        r = c.post("/v0/gate/report", headers=owner, json={"gates": PASS_GATES})
        check(r.status_code == 200 and r.json()["release"] == 1,
              f"gate/report 预期 release=1，实得 {r.text}")

        # ---------------- A28–A30 消息模型全量对齐 ----------------
        c.post("/v0/tasks", headers=owner, json={"id": "task-g6", "title": "G6"})
        c.post("/v0/tasks/task-g6/assign", headers=owner, json={"assignee": "agent-exec"})
        r = c.post("/v0/queue/next", headers=exec_h)
        check(r.status_code == 200, f"claim 预期 200，实得 {r.status_code}")
        import hashlib
        inline = "g6 evidence ✓"
        r = c.post("/v0/tasks/task-g6/result", headers=exec_h, json={
            "result": "G6 结果",
            "evidence": [{"kind": "log", "label": "g6", "inline": inline,
                          "hash": "sha256:" + hashlib.sha256(inline.encode()).hexdigest()}],
        })
        check(r.status_code == 200, f"result 预期 200，实得 {r.text}")
        result_mid = r.json()["message_id"]

        # A28：单条消息字段覆盖
        r = c.get(f"/v0/messages/{result_mid}", headers=owner)
        check(r.status_code == 200, f"A28 GET 单条预期 200，实得 {r.status_code}: {r.text}")
        msg = r.json()["message"]
        keys = set(msg)
        missing = REQUIRED_TOP - keys
        check(not missing, f"A28 单条消息缺字段 {sorted(missing)}，实得 {sorted(keys)}")
        check(set(msg["sender"]) == {"role", "agent_id"},
              f"A28 sender 应为 role+agent_id 对象，实得 {msg['sender']}")
        check(set(msg["recipient"]) == {"role", "agent_id"},
              f"A28 recipient 应为 role+agent_id 对象，实得 {msg['recipient']}")
        check(isinstance(msg["evidence"], list) and len(msg["evidence"]) >= 1
              and msg["evidence"][0]["verified"] is True,
              f"A28 evidence 关联数组必出且 verified，实得 {msg['evidence']}")
        check(msg["sender"]["role"] == "executor" and msg["recipient"]["role"] == "owner"
              and msg["cycle"] == 1 and msg["refs"] is not None,
              f"A28 role/cycle/refs 语义，实得 sender={msg['sender']} cycle={msg['cycle']}")
        extras = keys - REQUIRED_TOP
        check(extras <= {"acked_at"}, f"A30 单条额外 key {sorted(extras)} ⊄ {{acked_at}}")

        # A29：DB 列覆盖 + 无 delivered/旧 payload 列
        conn = sqlite3.connect(config.DB_PATH)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
        conn.close()
        miss_cols = REQUIRED_COLS - cols
        check(not miss_cols, f"A29 messages 表缺列 {sorted(miss_cols)}，实得 {sorted(cols)}")
        check("delivered" not in cols, f"A29 不得存在 delivered 列，实得 {sorted(cols)}")
        check("payload" not in cols, f"A29 旧 payload 列应已迁移为 payload_json，实得 {sorted(cols)}")

        # A30：列表响应额外 key ⊆ {acked_at, next_cursor}
        r = c.get("/v0/messages?unread_only=false", headers=exec_h)
        check(r.status_code == 200, f"A30 列表预期 200，实得 {r.status_code}")
        body = r.json()
        check(set(body) <= {"messages", "auto_acked", "next_cursor"},
              f"A30 列表顶层额外 key {sorted(set(body))}")
        if body["messages"]:
            item_extra = set(body["messages"][0]) - REQUIRED_TOP
            check(item_extra <= {"acked_at"},
                  f"A30 列表项额外 key {sorted(item_extra)} ⊄ {{acked_at}}")

        # ---------------- A31–A34 archived 定时归档 ----------------
        # 先置禁用再起 worker（防首轮默认 90 天抢跑归档）
        os.environ["BRAINHUB_ARCHIVE_DAYS"] = "0"
        os.environ.pop("BRAINHUB_ARCHIVE_TEST_SECONDS", None)
        _seed_old_acked("g6-seed-a31")
        stop_evt = threading.Event()

        def archive_worker():
            while not stop_evt.is_set():
                try:
                    archive.loop_step()
                except Exception as e:  # 归档循环错误不静默
                    print(f"[stderr] archive loop error: {e!r}", file=sys.stderr)
                time.sleep(0.3)

        w = threading.Thread(target=archive_worker, daemon=True)
        w.start()

        # A31：DAYS=0 → 不归档
        time.sleep(1.5)
        check(_msg_status("g6-seed-a31") == "acked",
              f"A31 DAYS=0 应不归档，实得 {_msg_status('g6-seed-a31')}")

        # A32：TEST_SECONDS=2 → 3s 内 archived
        os.environ["BRAINHUB_ARCHIVE_TEST_SECONDS"] = "2"
        os.environ.pop("BRAINHUB_ARCHIVE_DAYS", None)
        deadline = time.time() + 6
        while time.time() < deadline and _msg_status("g6-seed-a31") != "archived":
            time.sleep(0.3)
        check(_msg_status("g6-seed-a31") == "archived",
              f"A32 预期 archived，实得 {_msg_status('g6-seed-a31')}")

        # A33：连续两次触发，第二次 0 行
        _seed_old_acked("g6-seed-a33")
        os.environ.pop("BRAINHUB_ARCHIVE_TEST_SECONDS", None)
        os.environ["BRAINHUB_ARCHIVE_DAYS"] = "90"
        n1 = archive.run_once()
        n2 = archive.run_once()
        check(n1 >= 1 and n2 == 0, f"A33 预期首次≥1 行、第二次 0 行，实得 {n1}/{n2}")

        # A34：归档进行中并发 claim——无未捕获 SQLITE_BUSY，claim 正常返回
        # 测试隔离：先停 A31/A32 的后台 loop worker，避免它与下面的 burst
        # 两个归档写者同时执行 PRAGMA journal_mode=WAL + BEGIN IMMEDIATE
        # 争同一临时库（Windows 下曾暴露 attempt to write a readonly database）。
        # 判据语义不变——仍是一个归档写线程与 claim 并发。
        stop_evt.set()
        w.join(timeout=3)
        for i in range(40):
            _seed_old_acked(f"g6-seed-a34-{i}")
        c.post("/v0/tasks", headers=owner, json={"id": "task-g6-b", "title": "G6B"})
        c.post("/v0/tasks/task-g6-b/assign", headers=owner, json={"assignee": "agent-exec"})

        def archive_burst():
            for _ in range(6):
                archive.run_once(1.0)

        bt = threading.Thread(target=archive_burst, daemon=True)
        bt.start()
        a34_codes = []
        for _ in range(3):
            r = c.post("/v0/queue/next", headers=exec_h)
            a34_codes.append(r.status_code)
        bt.join(timeout=10)
        check(all(code in (200, 204) for code in a34_codes),
              f"A34 归档并发下 claim 预期 200/204，实得 {a34_codes}")

        # ---------------- B13–B18 L3 本机通知 ----------------
        mcp.HUB_URL = BASE
        mcp.AGENT_ID = "agent-exec"
        mcp.AGENT_KEY = exec_key
        calls: list = []
        evt = threading.Event()

        def fake_spawn(argv):
            calls.append(argv)
            evt.set()

        real_spawn = mcp._spawn_notify
        mcp._spawn_notify = fake_spawn

        def gate_state() -> dict:
            rr = c.get("/v0/gate", headers=owner)
            return rr.json()

        def flip_release(open_it: bool) -> str:
            if open_it:
                c.post("/v0/gate/report", headers=owner, json={"gates": PASS_GATES})
            else:
                c.post("/v0/gate/report", headers=owner, json={"gates": {"G1": "FAIL"}})
            return gate_state()["release_at"]

        def claim():
            return mcp.handle_tool_call("brainhub_claim_task", {})

        def state_file() -> str:
            p = mcp.NOTIFY_STATE_FILE
            return p.read_text(encoding="utf-8").strip() if p.exists() else ""

        # B13：首次通知 + 状态文件写入 release_at
        r1 = flip_release(True)
        check(bool(r1), "B13 release_at 应存在")
        claim()
        check(evt.wait(timeout=3), "B13 通知未触发（subprocess 未被调用）")
        check(len(calls) == 1, f"B13 预期 subprocess 调用 1 次，实得 {len(calls)}")
        check(state_file() == r1,
              f"B13 状态文件应写入 release_at，实得 {state_file()!r} vs {r1!r}")

        # B14：同 release_at 再 claim → 不重复通知
        evt.clear()
        claim()
        time.sleep(0.8)
        check(len(calls) == 1, f"B14 同 release_at 不得重复通知，实得 {len(calls)} 次")

        # B15：回滚再放行（新 release_at）→ 再通知 1 次
        flip_release(False)
        r2 = flip_release(True)
        check(r2 and r2 != r1, f"B15 新 release_at 应 != 旧值，实得 {r2!r} vs {r1!r}")
        evt.clear()
        claim()
        check(evt.wait(timeout=3), "B15 再放行应再通知")
        check(len(calls) == 2, f"B15 预期累计 2 次，实得 {len(calls)}")
        check(state_file() == r2, f"B15 状态文件应更新为新 release_at，实得 {state_file()!r}")

        # B16：BRAINHUB_NOTIFY=0 → 不调用
        r3 = flip_release(True)
        os.environ["BRAINHUB_NOTIFY"] = "0"
        evt.clear()
        claim()
        time.sleep(0.8)
        check(len(calls) == 2, f"B16 开关关闭不得调用 subprocess，实得 {len(calls)}")
        os.environ.pop("BRAINHUB_NOTIFY", None)

        # B17：mock TimeoutExpired → claim 正常 + stderr notify failed
        def bad_spawn(argv):
            raise subprocess.TimeoutExpired(cmd="notify", timeout=2)

        mcp._spawn_notify = bad_spawn
        r4 = flip_release(True)
        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            resp = claim()
            time.sleep(1.0)
        check(resp.get("status") in (200, 204),
              f"B17 claim 应正常返回，实得 {json.dumps(resp, ensure_ascii=True)[:120]}")
        err_text = err_buf.getvalue()
        check("notify failed" in err_text and "TimeoutExpired" in err_text,
              f"B17 stderr 应有 notify failed + TimeoutExpired，实得 {err_text[-300:]!r}")
        mcp._spawn_notify = fake_spawn

        # B18：通知异步——claim 耗时不含通知耗时
        def slow_spawn(argv):
            time.sleep(1.2)
            calls.append(argv)
            evt.set()

        mcp._spawn_notify = slow_spawn
        r5 = flip_release(True)
        evt.clear()
        t0 = time.time()
        resp = claim()
        dt = time.time() - t0
        check(dt < 0.8, f"B18 claim 耗时 {dt:.2f}s 不应包含通知耗时（通知 sleep 1.2s）")
        check(evt.wait(timeout=3) and len(calls) == 3, "B18 通知应在 claim 返回后完成")
        mcp._spawn_notify = real_spawn

    server.should_exit = True
    t.join(timeout=5)

    print("[PASS] G6 运行时判据：A28–A30 消息模型全量对齐（14 字段 + evidence + 无幽灵字段）"
          "+ A31–A34 archived 定时（禁用/生效/幂等/并发不阻塞）"
          "+ B13–B18 L3 通知（去重/再放行/开关/失败不阻断/不阻塞 claim）")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G6 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
