# -*- coding: utf-8 -*-
"""G2 · 协议语义完整门禁（c008 判据 + delta2 §3/P1-3/P2-1 + W-002 解锁面）。

半项 A（行为，本地实跑）：
  - 信封含 client_msg_id；重复提交同 id 幂等返回同一条（UNIQUE(sender_id, client_msg_id)）。
  - Message.status 封闭集 pending→acked→archived；delivered 不设；pull 不改变状态。
  - A25：auto_ack=false 两次同集；auto_ack=true 后第二次为空。
  - ack 幂等：已 acked 返回 200 与首次 acked_at。
  - A13：task.result 重复提交幂等。
  - W-002：FORBIDDEN_TYPE（c003 §2.1）；verdict 须 Evidence/hash 校验/PASS 不动状态/
    FAIL→rejected（c003 §3.2）；decision owner-only approve/reject/reopen（cycle+1 +
    task.reopened）；artifacts sha256 校验与 ARTIFACT_NOT_OWNED（delta2 §7 P1-4）；
    agents 查询越权 403 与 revoke 后 401 KEY_REVOKED（c002 §2.5）；DELETE task owner-only。
半项 B（文档 grep，判据原文）：c003 中存在 correlation_id/status 枚举/client_msg_id 与
  W-002 状态机后半段（review.verdict/owner.decision/reopen），grep 命中即过。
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
    # W-002：状态机后半段判据须在权威 c003 中（c003 §3.2）
    has_w002 = all(k in text for k in ("review.verdict", "owner.decision", "reopen"))
    check(has_w002, f"G2-B c003（{path}）缺 W-002 状态机后半段定义"
                    f"（verdict/decision/reopen = {has_w002}）")
    if not str(Path(path).resolve()).startswith(str((ROOT / "docs").resolve())):
        fail("G2-B 命中的非仓内权威 c003（DS 裁定：G2 grep 只认仓内路径）——如实 FAIL")


def behavior_half(owner_key: str) -> None:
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


def w002_half(owner_key: str) -> None:
    """W-002 语义半项（delta2 §4.2 解锁面 + c003 状态机后半段 + c002 §2.5）。

    同 gate 进程共享一个 DB 与 owner 引导（bootstrap 幂等返回空串，禁止二次调用）。
    """
    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w2-exec"})
            r = await c.post("/v0/agents/w2-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            exec_h = {"X-Agent-ID": "w2-exec", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w2-exec2"})
            r = await c.post("/v0/agents/w2-exec2/grant-role", headers=owner,
                             json={"role": "executor"})
            exec2_h = {"X-Agent-ID": "w2-exec2", "X-Agent-Key": r.json()["key"]}
            r = await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w2-arch"})
            r = await c.post("/v0/agents/w2-arch/grant-role", headers=owner,
                             json={"role": "architect"})
            arch_h = {"X-Agent-ID": "w2-arch", "X-Agent-Key": r.json()["key"]}

            await c.post("/v0/gate/report", headers=owner,
                         json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})

            async def mk_task(tid, assignee):
                await c.post("/v0/tasks", headers=owner, json={"id": tid, "title": tid})
                await c.post(f"/v0/tasks/{tid}/assign", headers=owner, json={"assignee": assignee})
                await c.post("/v0/queue/next", headers=exec_h)
                await c.post(f"/v0/tasks/{tid}/result", headers=exec_h,
                             json={"result": f"{tid} 结果"})

            # ⑨ FORBIDDEN_TYPE：review.request/system.event 客户端手工发 → 422（c003 §2.1）
            for t in ("review.request", "system.event"):
                r = await c.post("/v0/messages", headers=owner,
                                 json={"recipient_id": "w2-exec", "type": t,
                                       "payload": {}, "client_msg_id": f"ft-{t}",
                                       "correlation_id": "task-x"})
                check(r.status_code == 422
                      and r.json()["detail"]["error"]["code"] == "FORBIDDEN_TYPE",
                      f"手工发 {t} 预期 422 FORBIDDEN_TYPE，实得 {r.status_code}: {r.text}")

            # ⑩ verdict（c003 §3.2）：无 Evidence → 422；hash 不符 → 422；PASS 不动状态；FAIL → rejected
            await mk_task("task-v1", "w2-exec")
            await mk_task("task-v2", "w2-exec")
            r = await c.post("/v0/tasks/task-v1/verdict", headers=arch_h,
                             json={"verdict": "PASS"})
            check(r.status_code == 422,
                  f"verdict 无 Evidence 预期 422，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/tasks/task-v1/verdict", headers=arch_h,
                             json={"verdict": "PASS", "evidence": [
                                 {"kind": "log", "label": "自证不符",
                                  "inline": "hello", "hash": "sha256:" + "0" * 64}]})
            check(r.status_code == 422
                  and r.json()["detail"]["error"]["code"] == "EVIDENCE_HASH_MISMATCH",
                  f"verdict evidence hash 不符预期 422 EVIDENCE_HASH_MISMATCH，实得 {r.text}")
            good_hash = __import__("hashlib").sha256(b"OK").hexdigest()
            r = await c.post("/v0/tasks/task-v1/verdict", headers=arch_h,
                             json={"verdict": "PASS", "evidence": [
                                 {"kind": "log", "label": "自证一致",
                                  "inline": "OK", "hash": f"sha256:{good_hash}"}]})
            check(r.status_code == 200 and r.json()["task_state"] == "review"
                  and r.json()["evidence"][0]["verified"] is True,
                  f"verdict PASS 预期 200/状态仍 review/verified=true，实得 {r.text}")
            r = await c.get("/v0/tasks/task-v1", headers=owner)
            check(r.json()["task"]["state"] == "review",
                  "verdict PASS 不应改变状态（auto_done_on_pass=false）")
            r = await c.post("/v0/tasks/task-v2/verdict", headers=arch_h,
                             json={"verdict": "FAIL", "evidence": [
                                 {"kind": "log", "label": "失败证据", "inline": "boom"}]})
            check(r.status_code == 200 and r.json()["task_state"] == "rejected",
                  f"verdict FAIL 预期 review→rejected，实得 {r.text}")

            # ⑪ decision（仅 owner）：approve→done；reject→rejected；reopen→draft cycle+1
            r = await c.post("/v0/tasks/task-v1/decision", headers=exec_h,
                             json={"decision": "approve"})
            check(r.status_code == 403, f"executor decision 预期 403，实得 {r.status_code}")
            r = await c.post("/v0/tasks/task-v1/decision", headers=owner,
                             json={"decision": "approve"})
            check(r.status_code == 200 and r.json()["state"] == "done",
                  f"owner approve 预期 review→done，实得 {r.text}")
            await mk_task("task-v3", "w2-exec")
            r = await c.post("/v0/tasks/task-v3/decision", headers=owner,
                             json={"decision": "reject"})
            check(r.status_code == 200 and r.json()["state"] == "rejected",
                  f"owner reject 预期 review→rejected，实得 {r.text}")
            r = await c.post("/v0/tasks/task-v3/decision", headers=owner,
                             json={"decision": "reopen"})
            check(r.status_code == 200 and r.json()["state"] == "draft"
                  and r.json()["cycle"] == 2,
                  f"owner reopen 预期 rejected→draft cycle+1，实得 {r.text}")
            r = await c.get("/v0/messages?unread_only=true", headers=owner)
            check(any(m["type"] == "system.event"
                      and m["payload"].get("event") == "task.reopened"
                      for m in r.json()["messages"]),
                  "reopen 应同事务派生 system.event task.reopened")
            r = await c.post("/v0/tasks/task-v1/decision", headers=owner,
                             json={"decision": "reopen"})
            check(r.status_code == 409
                  and r.json()["detail"]["error"]["code"] == "INVALID_TRANSITION"
                  and r.json()["detail"]["error"].get("current_state") == "done",
                  f"done 状态 reopen 预期 409 INVALID_TRANSITION+current_state，实得 {r.text}")

            # ⑫ artifacts：hash 不符 → 422；合法上传 → sha256 一致；越权读 → 403 ARTIFACT_NOT_OWNED
            r = await c.post("/v0/artifacts", headers=exec_h,
                             json={"label": "bad", "sha256": "0" * 64, "content": "real"})
            check(r.status_code == 422
                  and r.json()["detail"]["error"]["code"] == "EVIDENCE_HASH_MISMATCH",
                  f"artifact sha256 不符预期 422，实得 {r.text}")
            real_hash = __import__("hashlib").sha256(b"artifact-content").hexdigest()
            r = await c.post("/v0/artifacts", headers=exec_h,
                             json={"label": "good", "sha256": real_hash,
                                   "content": "artifact-content"})
            check(r.status_code == 200
                  and r.json()["sha256"] == real_hash
                  and r.json()["content_ref"].startswith("artifact:"),
                  f"artifact 合法上传预期 200，实得 {r.status_code}: {r.text}")
            aid = r.json()["artifact_id"]
            r = await c.get(f"/v0/artifacts/{aid}", headers=exec_h)
            check(r.status_code == 200 and r.json()["artifact"]["produced_by"] == "w2-exec",
                  f"本人读 artifact 预期 200，实得 {r.status_code}")
            r = await c.get(f"/v0/artifacts/{aid}", headers=exec2_h)
            check(r.status_code == 403
                  and r.json()["detail"]["error"]["code"] == "ARTIFACT_NOT_OWNED",
                  f"他人读 artifact 预期 403 ARTIFACT_NOT_OWNED，实得 {r.text}")
            r = await c.get(f"/v0/artifacts/{aid}", headers=owner)
            check(r.status_code == 200, "owner 读他人 artifact 预期 200（读权限）")

            # ⑬ agents 查询 / revoke（c002 §2.5）
            r = await c.get("/v0/agents", headers=exec_h)
            check(r.status_code == 403, f"executor 列 agents 预期 403，实得 {r.status_code}")
            r = await c.get("/v0/agents", headers=owner)
            check(r.status_code == 200 and len(r.json()["agents"]) >= 3,
                  f"owner 列 agents 预期 200，实得 {r.status_code}: {r.text}")
            check(all("key_hash" not in a for a in r.json()["agents"]),
                  "agents 列表不得回显 key_hash")
            r = await c.get("/v0/agents/w2-exec", headers=exec_h)
            check(r.status_code == 200, "本人自查预期 200")
            r = await c.get("/v0/agents/w2-exec", headers=exec2_h)
            check(r.status_code == 403, "他人互查预期 403")
            r = await c.post("/v0/agents/w2-exec2/revoke", headers=owner)
            check(r.status_code == 200 and r.json()["revoked"] is True,
                  f"revoke 预期 200，实得 {r.text}")
            r = await c.get("/v0/tasks/task-v1", headers=exec2_h)
            check(r.status_code == 401
                  and r.json()["detail"]["error"]["code"] == "KEY_REVOKED",
                  f"revoke 后旧 key 预期 401 KEY_REVOKED，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/agents/w2-exec2/revoke", headers=owner)
            check(r.status_code == 404, "重复 revoke 预期 404 掩码（幂等）")

            # ⑭ DELETE task（owner-only）
            r = await c.delete("/v0/tasks/task-v1", headers=exec_h)
            check(r.status_code == 403, f"executor DELETE 预期 403，实得 {r.status_code}")
            r = await c.delete("/v0/tasks/task-v1", headers=owner)
            check(r.status_code == 200 and r.json()["deleted"] is True,
                  f"owner DELETE 预期 200，实得 {r.text}")
            r = await c.get("/v0/tasks/task-v1", headers=owner)
            check(r.status_code == 404, "删除后 GET 预期 404")

    asyncio.run(run())


def main() -> None:
    owner_key = bootstrap.bootstrap()  # 单次引导；两个半项共用同库同 owner
    behavior_half(owner_key)
    w002_half(owner_key)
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
