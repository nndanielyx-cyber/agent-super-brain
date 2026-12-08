# -*- coding: utf-8 -*-
"""G9 · 辩证辩论门禁（双 AI 协同平台框架补齐一期 · c010）。

判据（docs/c010-debate-protocol-v0.md A46–A50）：
  A46 三 move 可发；thesis 无 parent；antithesis/synthesis 缺合法 parent → 422
  A47 antithesis 发送方不得与被引用方同 agent → 422（不同 AI 交锋）
  A48 角色约束：executor 不得发 synthesis；owner 不得发 thesis/antithesis → 403
  A49 辩论不改 task 状态；辩论与 verdict 在 timeline 共存可见
  A50 client_msg_id 幂等：重放 duplicate=true、message_id 相同、消息数不增
退出码 0=PASS / 1=FAIL。禁 SKIP。临时库隔离，不碰真库、不调模型、不外部出站。
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fail, fresh_db_path, set_hub_env  # noqa: E402

set_hub_env(fresh_db_path())

import httpx  # noqa: E402
from hub import bootstrap  # noqa: E402
from hub.app import app  # noqa: E402


def main() -> None:
    owner_key = bootstrap.bootstrap()

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}

            # 两个 AI 身份：architect（怀疑方）+ executor（立论方）
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "g9-arch"})
            r = await c.post("/v0/agents/g9-arch/grant-role", headers=owner,
                             json={"role": "architect"})
            arch = {"X-Agent-ID": "g9-arch", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "g9-exec"})
            r = await c.post("/v0/agents/g9-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            ex = {"X-Agent-ID": "g9-exec", "X-Agent-Key": r.json()["key"]}

            await c.post("/v0/gate/report", headers=owner,
                         json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})

            TID = "g9-task-1"
            await c.post("/v0/tasks", headers=owner, json={"id": TID, "title": "辩论门禁"})
            await c.post(f"/v0/tasks/{TID}/assign", headers=owner, json={"assignee": "g9-exec"})
            await c.post("/v0/queue/next", headers=ex)
            # 交 result 进入 review（辩论发生在审查阶段，verdict 才可共存）
            await c.post(f"/v0/tasks/{TID}/result", headers=ex,
                         json={"result": "g9 结果", "evidence": [
                             {"kind": "log", "label": "ev", "inline": "ok"}]})
            state_before = (await c.get(f"/v0/tasks/{TID}", headers=owner)).json()["task"]["state"]
            check(state_before == "review", f"G9 前置应进入 review，实得 {state_before}")

            # A46 thesis：无需 parent，executor 可发
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=ex,
                             json={"move": "thesis", "content": "结论成立，证据充分",
                                   "client_msg_id": "debate:g9:1:exec:thesis"})
            check(r.status_code == 200 and r.json()["move"] == "thesis",
                  f"A46 thesis 应 200，实得 {r.status_code}: {r.text}")
            thesis_id = r.json()["message_id"]

            # A46 antithesis 缺 parent → 422
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=arch,
                             json={"move": "antithesis", "content": "证据不足",
                                   "client_msg_id": "debate:g9:1:arch:noparent"})
            check(r.status_code == 422, f"A46 antithesis 缺 parent 应 422，实得 {r.status_code}: {r.text}")

            # A46 parent 非辩论类 → 422（取任一非辩论消息 id 作非法 parent）
            detail = await c.get(f"/v0/tasks/{TID}", headers=owner)
            non_debate = [m["id"] for m in detail.json()["timeline"]
                          if m["type"] not in ("debate.thesis", "debate.antithesis", "debate.synthesis")]
            check(bool(non_debate), "A46 应存在非辩论类消息")
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=arch,
                             json={"move": "antithesis", "content": "质疑",
                                   "parent_message_id": non_debate[0],
                                   "client_msg_id": "debate:g9:1:arch:badparent"})
            check(r.status_code == 422, f"A46 parent 非辩论类应 422，实得 {r.status_code}: {r.text}")

            # A47 同 agent 自驳 → 422（executor 对自己的 thesis 发 antithesis 也被角色禁，
            # 但先走 parent 校验路径：用 executor 身份，move=antithesis 角色允许，parent=自己 thesis）
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=ex,
                             json={"move": "antithesis", "content": "我自己反驳自己",
                                   "parent_message_id": thesis_id,
                                   "client_msg_id": "debate:g9:1:exec:selfanti"})
            check(r.status_code == 422, f"A47 同 agent 自驳应 422，实得 {r.status_code}: {r.text}")

            # A46 antithesis 合法（architect 驳 executor 的 thesis）
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=arch,
                             json={"move": "antithesis", "content": "样本量不足，结论不成立",
                                   "parent_message_id": thesis_id,
                                   "client_msg_id": "debate:g9:1:arch:anti"})
            check(r.status_code == 200 and r.json()["move"] == "antithesis",
                  f"A46 antithesis 合法应 200，实得 {r.status_code}: {r.text}")
            anti_id = r.json()["message_id"]

            # A46 synthesis 缺 parent → 422
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=owner,
                             json={"move": "synthesis", "content": "综合",
                                   "client_msg_id": "debate:g9:1:owner:noparent"})
            check(r.status_code == 422, f"A46 synthesis 缺 parent 应 422，实得 {r.status_code}: {r.text}")

            # A46 synthesis 合法（owner 综合）
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=owner,
                             json={"move": "synthesis", "content": "双方观点合并，需补样本",
                                   "parent_message_id": anti_id,
                                   "client_msg_id": "debate:g9:1:owner:syn"})
            check(r.status_code == 200 and r.json()["move"] == "synthesis",
                  f"A46 synthesis 合法应 200，实得 {r.status_code}: {r.text}")
            syn_id = r.json()["message_id"]

            # A48 角色约束：executor 发 synthesis → 403
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=ex,
                             json={"move": "synthesis", "content": "越权",
                                   "parent_message_id": anti_id,
                                   "client_msg_id": "debate:g9:1:exec:synforbid"})
            check(r.status_code == 403, f"A48 executor 发 synthesis 应 403，实得 {r.status_code}: {r.text}")

            # A48 owner 发 thesis → 403
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=owner,
                             json={"move": "thesis", "content": "越权",
                                   "client_msg_id": "debate:g9:1:owner:thesisforbid"})
            check(r.status_code == 403, f"A48 owner 发 thesis 应 403，实得 {r.status_code}: {r.text}")

            # A50 幂等：同 sender + 同 client_msg_id 重放
            r = await c.post(f"/v0/tasks/{TID}/debate", headers=ex,
                             json={"move": "thesis", "content": "结论成立，证据充分",
                                   "client_msg_id": "debate:g9:1:exec:thesis"})
            check(r.status_code == 200 and r.json()["duplicate"] is True
                  and r.json()["message_id"] == thesis_id,
                  f"A50 重放应 duplicate=true 且同 id，实得 {r.text}")

            # A49 状态不变 + timeline 三 move 共存
            detail = await c.get(f"/v0/tasks/{TID}", headers=owner)
            body = detail.json()
            check(body["task"]["state"] == state_before,
                  f"A49 辩论后状态应不变（{state_before}），实得 {body['task']['state']}")
            moves = [m["type"] for m in body["timeline"]
                     if m["type"] in ("debate.thesis", "debate.antithesis", "debate.synthesis")]
            check(moves.count("debate.thesis") == 1 and moves.count("debate.antithesis") == 1
                  and moves.count("debate.synthesis") == 1,
                  f"A49 timeline 应恰有各一条辩论消息，实得 {moves}")

            # A49 辩论与 verdict 共存：architect 出 verdict 后 timeline 仍见辩论三条
            r = await c.post(f"/v0/tasks/{TID}/verdict", headers=arch,
                             json={"verdict": "PASS", "evidence": [
                                 {"kind": "log", "label": "v", "inline": "ok"}]})
            check(r.status_code == 200, f"A49 verdict 应 200，实得 {r.status_code}: {r.text}")
            detail = await c.get(f"/v0/tasks/{TID}", headers=owner)
            types = [m["type"] for m in detail.json()["timeline"]]
            check("review.verdict" in types and types.count("debate.thesis") == 1
                  and types.count("debate.antithesis") == 1 and types.count("debate.synthesis") == 1,
                  f"A49 辩论与 verdict 应共存，实得 {types}")

            # A50 消息数不增：重放后再查 timeline 辩论数仍各一
            check([m["id"] for m in detail.json()["timeline"] if m["type"] == "debate.thesis"] == [thesis_id],
                  "A50 重放不应新增辩论消息")

    import asyncio
    asyncio.run(run())
    print("[PASS] G9 辩证辩论：A46 轮次串联 + A47 不同 AI 交锋 + A48 角色约束 + A49 状态机不变/共存 + A50 幂等 全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G9 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
