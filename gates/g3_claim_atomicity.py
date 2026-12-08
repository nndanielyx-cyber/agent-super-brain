# -*- coding: utf-8 -*-
"""G3 · 领取原子性门禁（c008 判据 + delta2 §1.1/§5）。

判据：双连接并发 claim 同一任务 ≥100 轮，成功方恰为 1；
     SQLite PRAGMA 含 journal_mode=wal、busy_timeout>0；
     A23：release=0 时绕过客户端直调 /v0/queue/next → 409 GATE_LOCKED；
     赋权在 assign：未被 assign 的 executor claim → 204 空队列。
实现：真起 uvicorn 服务（单 worker）+ 同 executor 双连接 + Barrier 对齐。
退出码：0=PASS，1=FAIL。禁 SKIP。
"""
import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, free_port, fresh_db_path, set_hub_env  # noqa: E402

sys.path.insert(0, str(ROOT))
_db = fresh_db_path()
set_hub_env(_db)

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from hub import bootstrap, config  # noqa: E402
from hub.app import app  # noqa: E402

ROUNDS = 100
CONCURRENCY = 2


def start_server(port: int) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="warning", workers=1))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    check(server.started, "uvicorn 服务 15s 内未启动")
    return server


def main() -> None:
    owner_key = bootstrap.bootstrap()
    port = free_port()
    start_server(port)
    base = f"http://127.0.0.1:{port}"
    owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}

    with httpx.Client(base_url=base, timeout=30) as c:
        keys = {}
        for aid in ("agent-e1", "agent-e2"):
            r = c.post("/v0/agents/register", headers=owner, json={"agent_id": aid})
            check(r.status_code == 200, f"{aid} 注册失败: {r.text}")
            r = c.post(f"/v0/agents/{aid}/grant-role", headers=owner,
                       json={"role": "executor"})
            check(r.status_code == 200, f"{aid} 授角色失败: {r.text}")
            keys[aid] = r.json()["key"]

        # ① PRAGMA 断言（判据原文）
        conn = sqlite3.connect(config.DB_PATH)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        bto = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        conn.close()
        check(mode.lower() == "wal", f"journal_mode 应为 wal，实得 {mode}")
        check(bto > 0, f"busy_timeout 应 >0，实得 {bto}")

        # ② A23：release=0 时直调 /v0/queue/next → 409 GATE_LOCKED（服务端强制）
        c.post("/v0/tasks", headers=owner, json={"id": "task-a23", "title": "a23"})
        c.post("/v0/tasks/task-a23/assign", headers=owner, json={"assignee": "agent-e1"})
        r = c.post("/v0/queue/next", headers={"X-Agent-ID": "agent-e1",
                                              "X-Agent-Key": keys["agent-e1"]})
        check(r.status_code == 409 and r.json()["detail"]["error"]["code"] == "GATE_LOCKED",
              f"A23 预期 409 GATE_LOCKED，实得 {r.status_code}: {r.text}")

        # ③ 开门禁：owner 回写全 PASS → release=1（服务端计算）
        r = c.post("/v0/gate/report", headers=owner,
                   json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})
        check(r.status_code == 200 and r.json()["release"] == 1,
              f"gate/report 预期 release=1，实得 {r.status_code}: {r.text}")

        # ④ 赋权在 assign：e2 无任务 → 204 空队列（即时返回）
        r = c.post("/v0/queue/next", headers={"X-Agent-ID": "agent-e2",
                                              "X-Agent-Key": keys["agent-e2"]})
        check(r.status_code == 204, f"未 assign 的 executor claim 预期 204，实得 {r.status_code}")

        # 清池：A23 遗留任务由 e1 领走，竞速阶段池内每轮恰 1 个任务
        r = c.post("/v0/queue/next", headers={"X-Agent-ID": "agent-e1",
                                              "X-Agent-Key": keys["agent-e1"]})
        check(r.status_code == 200 and r.json()["task"]["task_id"] == "task-a23",
              f"清池领取预期 200/task-a23，实得 {r.status_code}: {r.text}")

    # ⑤ 双连接（同一 executor）并发 claim 同一任务 ≥100 轮，成功方恰为 1
    e1 = {"X-Agent-ID": "agent-e1", "X-Agent-Key": keys["agent-e1"]}
    failures = []
    with httpx.Client(base_url=base, timeout=30, headers=owner) as c:
        for rnd in range(ROUNDS):
            task_id = f"task-r{rnd:03d}"
            r = c.post("/v0/tasks", json={"id": task_id, "title": "race"})
            check(r.status_code == 200, f"{task_id} 创建失败: {r.text}")
            r = c.post(f"/v0/tasks/{task_id}/assign", json={"assignee": "agent-e1"})
            check(r.status_code == 200, f"{task_id} assign 失败: {r.text}")

            results = [None, None]
            barrier = threading.Barrier(CONCURRENCY)

            def claim(i: int) -> None:
                barrier.wait()
                try:
                    with httpx.Client(base_url=base, timeout=30, headers=e1) as cc:
                        resp = cc.post("/v0/queue/next")
                        task = resp.json().get("task") if resp.status_code == 200 else None
                        results[i] = {"code": resp.status_code, "task": task}
                except Exception as e:
                    results[i] = {"code": -1, "error": repr(e)}

            threads = [threading.Thread(target=claim, args=(i,)) for i in range(CONCURRENCY)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            winners = [r for r in results if r["code"] == 200 and r.get("task")]
            others = [r for r in results if not (r["code"] == 200 and r.get("task"))]
            if len(winners) != 1:
                failures.append(f"第 {rnd} 轮成功方数={len(winners)}: "
                                f"{json.dumps(results, ensure_ascii=True)}")
                continue
            w = winners[0]["task"]
            if w["task_id"] != task_id or w["state"] != "running" or w["assignee"] != "agent-e1":
                failures.append(f"第 {rnd} 轮领取结果异常: {w}")
            for r in others:
                if r["code"] not in (204,):
                    failures.append(f"第 {rnd} 轮败者响应异常: {r}")
                if r.get("error"):
                    failures.append(f"第 {rnd} 轮请求异常: {r['error']}")

    check(not failures, f"并发领取 {len(failures)} 轮违例，首例: {failures[0] if failures else ''}")

    # ⑥ 状态守卫复验：已 running 的任务不可再领（DB 终态一致）
    conn = sqlite3.connect(_db)
    bad = conn.execute(
        "SELECT COUNT(*) FROM tasks WHERE state NOT IN ('running','review') "
        "AND id LIKE 'task-r%'"
    ).fetchone()[0]
    dup = conn.execute(
        "SELECT COUNT(*) FROM (SELECT id FROM tasks WHERE claimed_by='agent-e1' "
        "AND state='running' GROUP BY id HAVING COUNT(*)>1)"
    ).fetchone()[0]
    conn.close()
    check(bad == 0, f"{bad} 个竞速任务终态异常")
    check(dup == 0, "重复领取（同任务多行）检测异常")

    print(f"[PASS] G3 领取原子性：{ROUNDS} 轮双连接并发恰 1 方成功；WAL+busy_timeout 断言过；"
          f"A23 服务端 409 强制；赋权在 assign")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G3 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
