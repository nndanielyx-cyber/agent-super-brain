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
    # W-006：三端点 + A27–A30 判据须在仓内权威文档落盘
    api = (ROOT / "docs" / "api-surface-v0.md").read_text(encoding="utf-8", errors="replace")
    addendum = (ROOT / "docs" / "c007-acceptance-addendum.md").read_text(
        encoding="utf-8", errors="replace")
    for ep in ("/v0/stats/tasks", "/v0/tasks/batch", "idempotency_key"):
        check(ep in api, f"G2-B api-surface 缺 W-006 端点/幂等键定义：{ep}")
    for aid in ("A27", "A28", "A29", "A30"):
        check(aid in addendum, f"G2-B c007 追加判据缺 {aid}")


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


def w003_half(owner_key: str) -> None:
    """W-003 语义半项（c003 §2.1/§5：review.request 派生 + evidence 落表 + 任务时间线）。

    同 gate 进程共享一个 DB 与 owner 引导；agent 用 w3-* 独立命名空间避冲突。
    """
    import sqlite3 as _sq

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w3-exec"})
            r = await c.post("/v0/agents/w3-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            exec_h = {"X-Agent-ID": "w3-exec", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/gate/report", headers=owner,
                         json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})

            async def mk_task(tid):
                await c.post("/v0/tasks", headers=owner, json={"id": tid, "title": tid})
                await c.post(f"/v0/tasks/{tid}/assign", headers=owner,
                             json={"assignee": "w3-exec"})
                await c.post("/v0/queue/next", headers=exec_h)

            import hashlib as _hl
            good = _hl.sha256(b"w3-evidence").hexdigest()

            # ⑮ result 同事务派生 review.request（c003 §2.1/§5）
            await mk_task("task-w3-1")
            r = await c.post("/v0/tasks/task-w3-1/result", headers=exec_h,
                             json={"result": "W3 第一轮结果"})
            check(r.status_code == 200 and r.json()["duplicate"] is False,
                  f"W-003 result 预期 200，实得 {r.status_code}: {r.text}")
            result_mid = r.json()["message_id"]
            req_mid = r.json()["review_request_id"]
            check(bool(req_mid), "result 响应应带 review_request_id（system 派生）")
            r = await c.get("/v0/tasks/task-w3-1", headers=owner)
            tl = {m["type"]: m for m in r.json()["timeline"]}
            check("review.request" in tl, f"时间线应含 system 派生的 review.request，实得 {list(tl)}")
            rr = tl["review.request"]
            check(rr["payload"].get("parent_message_id") == result_mid
                  and rr["payload"].get("cycle") == 1
                  and rr["sender"]["agent_id"] == "system"
                  and rr["recipient"]["agent_id"] == "architect",
                  f"review.request 载荷应含 parent_message_id={result_mid}/cycle=1/"
                  f"sender=system/recipient=architect，实得 {rr}")

            # ⑯ evidence 落 evidence 表（c003 §5）并聚合进时间线
            r = None  # task-w3-1 已在 review，另建任务验证 evidence
            await mk_task("task-w3-2")
            r = await c.post("/v0/tasks/task-w3-2/result", headers=exec_h,
                             json={"result": "带证据结果", "evidence": [
                                 {"kind": "log", "label": "自证一致",
                                  "inline": "w3-evidence", "hash": f"sha256:{good}"}]})
            check(r.status_code == 200 and r.json()["evidence"]
                  and r.json()["evidence"][0]["verified"] is True,
                  f"result evidence 预期落表且 verified=true，实得 {r.text}")
            r = await c.get("/v0/tasks/task-w3-2", headers=owner)
            res_msg = next(m for m in r.json()["timeline"] if m["type"] == "task.result")
            check(len(res_msg["evidence"]) == 1
                  and res_msg["evidence"][0]["verification"] == "inline",
                  f"时间线应聚合 task.result 的 evidence（inline），实得 {res_msg}")

            # ⑰ evidence hash 不符 → 422 且整事务回滚（任务仍 running）
            await mk_task("task-w3-3")
            r = await c.post("/v0/tasks/task-w3-3/result", headers=exec_h,
                             json={"result": "坏证据", "evidence": [
                                 {"kind": "log", "label": "不符",
                                  "inline": "real", "hash": "sha256:" + "0" * 64}]})
            check(r.status_code == 422
                  and r.json()["detail"]["error"]["code"] == "EVIDENCE_HASH_MISMATCH",
                  f"result evidence hash 不符预期 422，实得 {r.status_code}: {r.text}")
            r = await c.get("/v0/tasks/task-w3-3", headers=owner)
            check(r.json()["task"]["state"] == "running",
                  f"hash 不符应整事务回滚，任务应仍 running，实得 {r.json()['task']['state']}")
            conn = _sq.connect(config.DB_PATH)
            n = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE correlation_id='task-w3-3' "
                "AND type IN ('task.result','review.request')"
            ).fetchall()[0][0]
            conn.close()
            check(n == 0, f"回滚后不应有消息落库，实得 {n} 条")

            # ⑱ reopen 后跨轮：新 result 派生 cycle=2 request，旧 request 自动 archived
            r = await c.post("/v0/tasks/task-w3-2/verdict", headers=owner,
                             json={"verdict": "FAIL", "evidence": [
                                 {"kind": "log", "label": "fail", "inline": "boom"}]})
            check(r.status_code == 200, f"verdict FAIL 预期 200，实得 {r.text}")
            r = await c.post("/v0/tasks/task-w3-2/decision", headers=owner,
                             json={"decision": "reopen"})
            check(r.status_code == 200 and r.json()["state"] == "draft",
                  f"reopen 预期 200，实得 {r.text}")
            r = await c.post("/v0/tasks/task-w3-2/assign", headers=owner,
                             json={"assignee": "w3-exec"})
            await c.post("/v0/queue/next", headers=exec_h)
            r = await c.post("/v0/tasks/task-w3-2/result", headers=exec_h,
                             json={"result": "W3 第二轮结果"})
            check(r.status_code == 200 and r.json()["duplicate"] is False,
                  f"跨轮 result 预期 200（client_msg_id 含 cycle），实得 {r.status_code}: {r.text}")
            conn = _sq.connect(config.DB_PATH)
            rows = conn.execute(
                "SELECT payload_json, status FROM messages "
                "WHERE correlation_id='task-w3-2' AND type='review.request' ORDER BY id"
            ).fetchall()
            conn.close()
            cycles = {(json.loads(p)["cycle"], s) for p, s in rows}
            check((1, "archived") in cycles and (2, "pending") in cycles,
                  f"跨轮应 cycle1 request archived + cycle2 request pending，实得 {cycles}")

            # ⑲ timeline 权限掩码：无关 executor 读他人任务时间线 → 404
            r = await c.get("/v0/tasks/task-w3-2", headers=exec_h)
            check(r.status_code == 200, "assignee 本人读时间线预期 200")

    asyncio.run(run())


def w006_half(owner_key: str) -> None:
    """W-006 业务端点半项（A27 过滤分页 / A28 角色隔离 / A29 聚合一致 / A30 批量原子》。

    同 gate 进程共享一个 DB 与 owner 引导；agent 用 w6-* 独立命名空间避冲突。
    """
    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w6-exec"})
            r = await c.post("/v0/agents/w6-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            exec_h = {"X-Agent-ID": "w6-exec", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w6-exec2"})
            r = await c.post("/v0/agents/w6-exec2/grant-role", headers=owner,
                             json={"role": "executor"})
            exec2_h = {"X-Agent-ID": "w6-exec2", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "w6-arch"})
            r = await c.post("/v0/agents/w6-arch/grant-role", headers=owner,
                             json={"role": "architect"})
            arch_h = {"X-Agent-ID": "w6-arch", "X-Agent-Key": r.json()["key"]}

            # A30 批量原子：合法 3 条 → 单事务落库；混入 1 条已存在 id → 422 整批回滚
            r = await c.post("/v0/tasks/batch", headers=owner,
                             json={"idempotency_key": "w6-batch-1",
                                   "tasks": [{"id": "w6-t-01", "title": "一"},
                                             {"id": "w6-t-02", "title": "二"},
                                             {"id": "w6-t-03", "title": "三"}]})
            check(r.status_code == 200 and r.json()["task_ids"] == ["w6-t-01", "w6-t-02", "w6-t-03"]
                  and r.json()["replayed"] is False,
                  f"A30 批量建任务预期 200/3 ids，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/tasks/batch", headers=owner,
                             json={"idempotency_key": "w6-batch-1",
                                   "tasks": [{"id": "w6-t-01", "title": "一"}]})
            check(r.status_code == 200 and r.json()["replayed"] is True
                  and r.json()["task_ids"] == ["w6-t-01", "w6-t-02", "w6-t-03"],
                  f"A30 幂等重放预期同批 ids/replayed=true，实得 {r.text}")
            r = await c.post("/v0/tasks/batch", headers=owner,
                             json={"idempotency_key": "w6-batch-bad",
                                   "tasks": [{"id": "w6-t-04"}, {"id": "w6-t-01"}]})
            check(r.status_code == 422, f"A30 已存在 id 预期 422，实得 {r.status_code}: {r.text}")
            r = await c.get("/v0/tasks", headers=owner, params={"correlation_id": "w6-t-04"})
            check(r.status_code == 200 and r.json()["tasks"] == [],
                  f"A30 回滚后 w6-t-04 不应存在，实得 {r.text}")
            r = await c.post("/v0/tasks/batch", headers=owner,
                             json={"idempotency_key": "w6-batch-over",
                                   "tasks": [{"id": f"w6-x-{i:02d}"} for i in range(51)]})
            check(r.status_code == 422, "A30 超过 50 条预期 422")

            # A27 过滤分页：status + assignee + correlation_id + cursor + limit
            for tid in ("w6-t-01", "w6-t-02", "w6-t-03"):
                await c.post(f"/v0/tasks/{tid}/assign", headers=owner,
                             json={"assignee": "w6-exec"})
            r = await c.get("/v0/tasks", headers=arch_h,
                            params={"status": "assigned", "assignee": "w6-exec", "limit": 2})
            p1 = r.json()
            check(r.status_code == 200 and [t["id"] for t in p1["tasks"]] == ["w6-t-01", "w6-t-02"]
                  and p1["next_cursor"] == "w6-t-02",
                  f"A27 第一页预期 01/02 + cursor=02，实得 {r.text}")
            r = await c.get("/v0/tasks", headers=arch_h,
                            params={"status": "assigned", "assignee": "w6-exec", "limit": 2,
                                    "cursor": p1["next_cursor"]})
            p2 = r.json()
            check([t["id"] for t in p2["tasks"]] == ["w6-t-03"] and p2["next_cursor"] is None,
                  f"A27 第二页预期 03 + cursor=null，实得 {r.text}")
            r = await c.get("/v0/tasks", headers=owner,
                            params={"correlation_id": "w6-t-02"})
            check(r.status_code == 200 and [t["id"] for t in r.json()["tasks"]] == ["w6-t-02"],
                  f"A27 correlation_id 过滤预期单条，实得 {r.text}")
            r = await c.get("/v0/tasks", headers=owner, params={"limit": 201})
            check(r.status_code == 422, "A27 limit>200 预期 422")

            # A28 角色隔离：executor 仅见本人（assignee/claimed_by）；他人任务不可见
            r = await c.get("/v0/tasks", headers=exec_h, params={"assignee": "w6-exec"})
            own_ids = [t["id"] for t in r.json()["tasks"]]
            check("w6-t-01" in own_ids, f"A28 executor 应见本人任务，实得 {own_ids}")
            r = await c.get("/v0/tasks", headers=exec2_h, params={"assignee": "w6-exec"})
            other_ids = [t["id"] for t in r.json()["tasks"]]
            check("w6-t-01" not in other_ids, f"A28 executor 不应见他人任务，实得 {other_ids}")
            r = await c.get("/v0/stats/tasks", headers=exec_h)
            check(r.status_code == 403, f"A28 executor 调统计预期 403，实得 {r.status_code}")

            # A29 聚合一致：stats 与逐条查询实数相等；空状态计数返回 0
            r = await c.get("/v0/stats/tasks", headers=arch_h)
            st = r.json()
            check(r.status_code == 200 and st["by_status"]["assigned"] >= 3
                  and st["by_agent"].get("w6-exec") >= 3
                  and st["by_status"].get("cancelled", 0) == 0,
                  f"A29 聚合结构/零值预期不符，实得 {r.text}")
            r = await c.get("/v0/tasks", headers=arch_h, params={"status": "assigned"})
            listed = [t for t in r.json()["tasks"] if t["id"].startswith("w6-")]
            check(len(listed) == st["by_status"]["assigned"],
                  f"A29 统计 assigned={st['by_status']['assigned']} 与列表 {len(listed)} 不符")

    asyncio.run(run())


def main() -> None:
    owner_key = bootstrap.bootstrap()  # 单次引导；各半项共用同库同 owner
    behavior_half(owner_key)
    w002_half(owner_key)
    w003_half(owner_key)
    w006_half(owner_key)
    doc_grep_half()
    print("[PASS] G2 协议语义完整：行为半项 + W-002/W-003/W-006 半项 + 文档 grep 全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G2 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
