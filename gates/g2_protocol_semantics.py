# -*- coding: utf-8 -*-
"""G2 · 协议语义完整门禁（c008 判据 + delta2 §3/P1-3/P2-1）。

半项 A（行为，本地实跑）：
  - 信封含 client_msg_id；重复提交同 id 幂等返回同一条（UNIQUE(sender_id, client_msg_id)）。
  - Message.status 封闭集 pending→acked→archived；delivered 不设；pull 不改变状态。
  - A25：auto_ack=false 两次同集；auto_ack=true 后第二次为空。
  - ack 幂等：已 acked 返回 200 与首次 acked_at。
  - A13：task.result 重复提交幂等。
半项 B（文档 grep，判据原文）：c003 中存在 correlation_id 定义与 Message.status 枚举，grep 命中即过。
  ※ PR v2 c003 尚未同步到本地（私有仓文档无实体，白名单 v2 §三「待补」）时本半项如实 FAIL。
退出码：0=PASS，1=FAIL。禁 SKIP。
"""
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fail, find_c003, fresh_db_path, set_hub_env  # noqa: E402

sys.path.insert(0, str(ROOT))
set_hub_env(fresh_db_path())

import httpx  # noqa: E402

from hub import bootstrap, config  # noqa: E402
from hub.app import app  # noqa: E402


def doc_grep_half() -> None:
    path = find_c003()
    check(path is not None, "G2-B 未找到任何 c003 文档（PR v2 未同步到本地）")
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    has_corr = "correlation_id" in text
    has_status_enum = all(k in text for k in ("pending", "acked", "archived"))
    has_client_msg = "client_msg_id" in text
    check(has_corr and has_status_enum and has_client_msg,
          f"G2-B c003（{path}）缺 correlation_id/status 枚举/client_msg_id 定义"
          f"（corr={has_corr}, status={has_status_enum}, cmid={has_client_msg}）")
    if not str(Path(path).resolve()).startswith(str((ROOT / "docs").resolve())):
        fail("G2-B 命中的非仓内权威 c003（DS 裁定：G2 grep 只认仓内路径）——如实 FAIL")


def behavior_half() -> None:
    owner_key = bootstrap.bootstrap()

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "agent-exec"})
            r = await c.post("/v0/agents/agent-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            exec_h = {"X-Agent-ID": "agent-exec", "X-Agent-Key": r.json()["key"]}

            # ① 发送（信封含 client_msg_id；correlation_id 线程键 ≡ task_id）
            body = {"recipient_id": "agent-exec", "type": "task.assigned",
                    "payload": {"title": "中文载荷审计 ✓", "refs": {"task_id": "task-001"}},
                    "client_msg_id": "cm-001", "correlation_id": "task-001"}
            r = await c.post("/v0/messages", headers=owner, json=body)
            check(r.status_code == 200, f"发消息预期 200，实得 {r.status_code}: {r.text}")
            mid = r.json()["message_id"]
            check(r.json()["duplicate"] is False, "首次发送 duplicate 应为 False")

            # ② 同 client_msg_id 重复提交 → 幂等返回同一条
            r = await c.post("/v0/messages", headers=owner, json=body)
            check(r.status_code == 200 and r.json()["message_id"] == mid
                  and r.json()["duplicate"] is True,
                  f"重复 client_msg_id 应幂等同一条，实得 {r.text}")

            # ③ 状态封闭集校验（直读库，判据落在 schema CHECK + 实际值）
            conn = sqlite3.connect(config.DB_PATH)
            statuses = {row[0] for row in
                        conn.execute("SELECT DISTINCT status FROM messages").fetchall()}
            check(statuses <= {"pending", "acked", "archived"},
                  f"status 出现封闭集外的值：{statuses}")
            check("delivered" not in statuses, "delivered 状态已收敛删除，不应出现")
            conn.close()

            # ④ A25：auto_ack=false 两次 pull 同一集合（pull 不改变状态）
            r1 = await c.get("/v0/messages?unread_only=true&auto_ack=false", headers=exec_h)
            m1 = r1.json()["messages"]
            check(any(m["id"] == mid for m in m1) and len(m1) >= 1,
                  f"首次 pull 应含 cm-001 消息，实得 {r1.text}")
            r2 = await c.get("/v0/messages?unread_only=true&auto_ack=false", headers=exec_h)
            check(r2.json()["messages"] == m1,
                  "auto_ack=false 两次 pull 应返回同一集合")

            # ⑤ A25：auto_ack=true 后第二次为空
            r3 = await c.get("/v0/messages?unread_only=true&auto_ack=true", headers=exec_h)
            check(r3.json()["messages"] == m1 and r3.json()["auto_acked"] is True,
                  f"auto_ack=true 首次应返回同一集合，实得 {r3.text}")
            r4 = await c.get("/v0/messages?unread_only=true&auto_ack=false", headers=exec_h)
            check(len(r4.json()["messages"]) == 0, "auto_ack=true 后 unread pull 应为空")

            # ⑥ ack 幂等：已 acked 返回 200 与首次 acked_at
            r = await c.post(f"/v0/messages/{mid}/ack", headers=exec_h)
            check(r.status_code == 200 and r.json()["duplicate"] is True
                  and bool(r.json().get("acked_at")),
                  f"重复 ack 预期 200/首次 acked_at，实得 {r.text}")

            # ⑦ A13：task.result 重复提交幂等
            r = await c.post("/v0/gate/report", headers=owner,
                             json={"gates": {"G1": "PASS", "G2": "PASS",
                                             "G3": "PASS", "G4": "PASS"}})
            check(r.status_code == 200 and r.json()["release"] == 1,
                  f"gate/report 预期 release=1，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/tasks", headers=owner,
                             json={"id": "task-r1", "title": "result 幂等"})
            r = await c.post("/v0/tasks/task-r1/assign", headers=owner,
                             json={"assignee": "agent-exec"})
            check(r.status_code == 200, f"assign 预期 200，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/queue/next", headers=exec_h)
            check(r.status_code == 200 and r.json()["task"]["task_id"] == "task-r1",
                  f"claim 预期 200/task-r1，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/tasks/task-r1/result", headers=exec_h,
                             json={"result": "第一轮结果"})
            check(r.status_code == 200 and r.json()["duplicate"] is False,
                  f"首次提交结果预期 200，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/tasks/task-r1/result", headers=exec_h,
                             json={"result": "第一轮结果"})
            check(r.status_code == 200 and r.json()["duplicate"] is True,
                  f"重复提交结果预期幂等 200，实得 {r.status_code}: {r.text}")

            # ⑧ 中文 payload JSON 解析无损
            r = await c.get("/v0/messages?unread_only=false", headers=exec_h)
            payloads = {m["id"]: m["payload"] for m in r.json()["messages"]}
            check(payloads[mid].get("title") == "中文载荷审计 ✓", "中文 payload 解析后应无损")

    asyncio.run(run())


def main() -> None:
    behavior_half()
    doc_grep_half()
    print("[PASS] G2 协议语义完整：行为半项 + 文档 grep 半项全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G2 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
