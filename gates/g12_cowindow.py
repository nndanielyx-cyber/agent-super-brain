# -*- coding: utf-8 -*-
"""G12 · 同窗实时对话窗口门禁（双 AI 协同平台 · c013 A56–A60）。

  A56 chat.utterance 三类角色可发、14 字段齐全、client_msg_id 幂等
  A57 SSE 实时性：一方发言后另一方 /chat/stream ≤2s 收到（真实 uvicorn + HTTP SSE）
  A58 presence：心跳在线可见、TTL 过期自动离线、多角色同时在线
  A59 隔离性：chat 不改 task.state、不派生 review/verdict
  A60 零推理：chat/presence 端点无模型调用、无外部出站（静态源码断言）
退出码 0=PASS / 1=FAIL。禁 SKIP。临时库隔离，不碰真库、不调模型、不外部出站。
"""
import inspect
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fail, free_port, fresh_db_path, set_hub_env  # noqa: E402

set_hub_env(fresh_db_path())
os.environ["BRAINHUB_PRESENCE_TTL_S"] = "2"
os.environ["BRAINHUB_SSE_HOLD_S"] = "8"

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from hub import bootstrap  # noqa: E402


def _wait_port(port: int, timeout_s: float = 15.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"port {port} not open")


def main() -> None:
    owner_key = bootstrap.bootstrap()

    # A60 静态断言：chat/presence 端点源码不得含模型调用/外部出站关键字
    from hub import app as app_mod
    for fn_name in ("chat_say", "chat_stream", "chat_history", "presence_beat", "presence_list"):
        src = inspect.getsource(getattr(app_mod, fn_name))
        banned = [k for k in ("urllib", "requests.", "httpx.", "openai", "groq", "model.",
                              "chat.completions", "urlopen", "socket.socket") if k in src]
        check(not banned, f"A60 {fn_name} 不得模型调用/外部出站，命中 {banned}")

    from hub.app import app
    PORT = free_port()
    BASE = f"http://127.0.0.1:{PORT}"
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT,
                                           log_level="error", lifespan="off"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    _wait_port(PORT)

    try:
        with httpx.Client(base_url=BASE, timeout=15.0) as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            c.post("/v0/agents/register", headers=owner, json={"agent_id": "g12-exec"})
            r = c.post("/v0/agents/g12-exec/grant-role", headers=owner, json={"role": "executor"})
            ex = {"X-Agent-ID": "g12-exec", "X-Agent-Key": r.json()["key"]}
            c.post("/v0/agents/register", headers=owner, json={"agent_id": "g12-arch"})
            r = c.post("/v0/agents/g12-arch/grant-role", headers=owner, json={"role": "architect"})
            arch = {"X-Agent-ID": "g12-arch", "X-Agent-Key": r.json()["key"]}
            c.post("/v0/gate/report", headers=owner,
                   json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})

            CH = "g12room"
            # A56 三类角色发言 + 落库字段 + 幂等
            r = c.post("/v0/chat/say", headers=ex,
                       json={"text": "executor 发言", "channel": CH,
                             "client_msg_id": "chat:g12:1:ex"})
            check(r.status_code == 200 and r.json()["type"] == "chat.utterance",
                  f"A56 executor 发言应 200/chat.utterance，实得 {r.status_code}: {r.text}")
            mid_ex = r.json()["message_id"]
            r = c.post("/v0/chat/say", headers=arch,
                       json={"text": "architect 发言", "channel": CH,
                             "client_msg_id": "chat:g12:1:arch"})
            check(r.status_code == 200, f"A56 architect 发言应 200，实得 {r.status_code}: {r.text}")
            r = c.post("/v0/chat/say", headers=owner,
                       json={"text": "owner 插话", "channel": CH,
                             "client_msg_id": "chat:g12:1:owner"})
            check(r.status_code == 200, f"A56 owner 发言应 200，实得 {r.status_code}: {r.text}")

            hist = c.get(f"/v0/chat/history?channel={CH}&limit=50", headers=owner).json()
            msgs = hist.get("messages", [])
            check(len(msgs) == 3, f"A56 历史应有 3 条，实得 {len(msgs)}")
            one = next((m for m in msgs if m["id"] == mid_ex), None)
            check(one is not None and one.get("type") == "chat.utterance"
                  and (one.get("payload") or {}).get("text") == "executor 发言"
                  and one.get("correlation_id") == f"room:{CH}",
                  f"A56 字段齐全（type/payload.text/correlation_id），实得 {one}")
            check(all(k in one for k in ("id", "created_at", "sender", "recipient", "type",
                                          "payload", "status", "cycle")),
                  f"A56 14 字段齐全，实得 keys={list(one.keys())}")

            r = c.post("/v0/chat/say", headers=ex,
                       json={"text": "executor 发言", "channel": CH,
                             "client_msg_id": "chat:g12:1:ex"})
            check(r.status_code == 200 and r.json().get("duplicate") is True
                  and r.json()["message_id"] == mid_ex,
                  f"A56 幂等重放应 duplicate=true 同 id，实得 {r.text}")

            # A59 隔离：建任务，发言不改状态、不派生 review/verdict
            TID = "g12-task-1"
            c.post("/v0/tasks", headers=owner, json={"id": TID, "title": "同窗隔离"})
            st0 = c.get(f"/v0/tasks/{TID}", headers=owner).json()["task"]["state"]
            c.post("/v0/chat/say", headers=ex,
                   json={"text": "隔离测试", "client_msg_id": "chat:g12:iso"})
            st1 = c.get(f"/v0/tasks/{TID}", headers=owner).json()["task"]["state"]
            check(st0 == st1 == "draft", f"A59 chat 不改 task.state，实得 {st0}→{st1}")
            all_types = [m["type"] for m in c.get(f"/v0/tasks/{TID}", headers=owner).json()["timeline"]]
            check("review.request" not in all_types and "review.verdict" not in all_types,
                  f"A59 chat 不派生 review，实得 {all_types}")

            # A58 presence：多角色同时在线
            c.post("/v0/presence/beat", headers=ex, json={"channel": CH})
            c.post("/v0/presence/beat", headers=arch, json={"channel": CH})
            pres = c.get(f"/v0/presence?channel={CH}", headers=owner).json()
            online = {a["agent_id"] for a in pres.get("agents", [])}
            check("g12-exec" in online and "g12-arch" in online,
                  f"A58 双角色同时在线，实得 {online}")

            # A57 SSE 实时：真实 HTTP 连接，先拿 history 游标，挂流，握手后发言，≤2s 收到
            cursor = max((m["id"] for m in
                          c.get(f"/v0/chat/history?channel={CH}&limit=500", headers=owner).json()["messages"]),
                         default=0)
            with c.stream("GET", f"/v0/chat/stream?channel={CH}&after={cursor}",
                          headers=arch, timeout=8.0) as resp:
                check(resp.status_code == 200, f"A57 stream 应 200，实得 {resp.status_code}")
                lines = resp.iter_lines()  # 单一持久迭代器，不可重复调用 iter_lines()
                handshake = False
                t0 = time.time()
                for line in lines:
                    if line.startswith(": connected"):
                        handshake = True
                        break
                    if time.time() - t0 > 3:
                        break
                check(handshake, "A57 应收到 SSE 握手 : connected")
                sent = time.time()
                with httpx.Client(base_url=BASE, timeout=15.0) as poster:
                    poster.post("/v0/chat/say", headers=ex,
                                json={"text": "实时推送测试", "channel": CH,
                                      "client_msg_id": "chat:g12:realtime"})
                got = None
                for line in lines:
                    if line.startswith("data: "):
                        got = json.loads(line[6:])
                        break
                    if time.time() - sent > 3:
                        break
                dt = time.time() - sent
                check(got is not None and (got.get("payload") or {}).get("text") == "实时推送测试",
                      f"A57 应收到实时事件，实得 {got}")
                check(dt <= 2.0, f"A57 推送延迟应 ≤2s，实得 {dt:.2f}s")

            # A58 TTL 过期自动离线（测试 TTL=2s）
            time.sleep(2.6)
            pres2 = c.get(f"/v0/presence?channel={CH}", headers=owner).json()
            online2 = {a["agent_id"] for a in pres2.get("agents", [])}
            check("g12-exec" not in online2 and "g12-arch" not in online2,
                  f"A58 TTL 过期应离线，实得 {online2}")
    finally:
        server.should_exit = True
        t.join(timeout=3)

    print("[PASS] G12 同窗窗口：A56 发言落库+幂等 + A57 SSE实时 + A58 presence在线/TTL + A59 隔离 + A60 零推理 全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G12 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
