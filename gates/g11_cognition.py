# -*- coding: utf-8 -*-
"""G11 · 认知分工门禁（双 AI 协同平台框架补齐二期 · c011）。

判据（docs/c011-cognitive-division-v0.md A51–A55）：
  A51 logic / creative 两类消息可发，cognitive 画像随消息落库可查
  A52 fusion 须同时引 1 logic + 1 creative 且不同 agent；缺一/同类/同 agent → 422
  A53 角色约束：executor 不得 fusion；owner 不得 logic/creative → 403
  A54 认知消息不改 task 状态；与 debate/verdict 在 timeline 共存可见
  A55 端点零模型调用、零外部出站（mock 断言）；幂等复用底座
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


def main() -> None:
    owner_key = bootstrap.bootstrap()

    async def run() -> None:
        # A55：导入 app 前 mock 出站/推理面——端点若调 requests/urllib/httpx 外部请求或模型 SDK 即触发 AssertionError
        import urllib.request
        import socket
        calls = {"net": 0}

        def _blocked(*a, **k):
            calls["net"] += 1
            raise AssertionError("A55 认知端点不得外部出站/调模型")

        _orig_urlopen = urllib.request.urlopen
        _orig_conn = socket.socket.connect
        urllib.request.urlopen = _blocked
        socket.socket.connect = _blocked
        try:
            from hub.app import app
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
                owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}

                await c.post("/v0/agents/register", headers=owner, json={"agent_id": "g11-logic"})
                r = await c.post("/v0/agents/g11-logic/grant-role", headers=owner,
                                 json={"role": "executor"})
                logic_h = {"X-Agent-ID": "g11-logic", "X-Agent-Key": r.json()["key"]}
                await c.post("/v0/agents/register", headers=owner, json={"agent_id": "g11-creative"})
                r = await c.post("/v0/agents/g11-creative/grant-role", headers=owner,
                                 json={"role": "architect"})
                creative_h = {"X-Agent-ID": "g11-creative", "X-Agent-Key": r.json()["key"]}

                await c.post("/v0/gate/report", headers=owner,
                             json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})

                TID = "g11-task-1"
                await c.post("/v0/tasks", headers=owner, json={"id": TID, "title": "认知分工门禁"})
                state_before = (await c.get(f"/v0/tasks/{TID}", headers=owner)).json()["task"]["state"]

                logic_cog = {"style": "logic", "temperature_declared": 0.2, "prompt_stance": "事实核查"}
                creative_cog = {"style": "creative", "temperature_declared": 0.9, "prompt_stance": "横向发散"}

                # A51 logic 可发（executor）+ 画像落库
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=logic_h,
                                 json={"move": "logic", "content": "逻辑脑产出：可验证事实",
                                       "cognitive": logic_cog,
                                       "client_msg_id": "cog:g11:1:logic"})
                check(r.status_code == 200 and r.json()["move"] == "logic",
                      f"A51 logic 应 200，实得 {r.status_code}: {r.text}")
                logic_id = r.json()["message_id"]

                # A51 creative 可发（architect）+ 画像落库
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=creative_h,
                                 json={"move": "creative", "content": "创意脑产出：新视角",
                                       "cognitive": creative_cog,
                                       "client_msg_id": "cog:g11:1:creative"})
                check(r.status_code == 200 and r.json()["move"] == "creative",
                      f"A51 creative 应 200，实得 {r.status_code}: {r.text}")
                creative_id = r.json()["message_id"]

                detail = await c.get(f"/v0/tasks/{TID}", headers=owner)
                cog_msgs = [m for m in detail.json()["timeline"]
                            if m["type"] in ("cognitive.logic", "cognitive.creative")]
                with_cog = [m for m in cog_msgs if (m.get("payload") or {}).get("cognitive", {}).get("style")]
                check(len(with_cog) == 2, f"A51 画像应随两条消息落库可查，实得 {len(with_cog)}: {cog_msgs}")

                # A52 fusion 缺 refs → 422
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=owner,
                                 json={"move": "fusion", "content": "综合", "cognitive": {"style": "fusion"},
                                       "client_msg_id": "cog:g11:1:owner:norefs"})
                check(r.status_code == 422, f"A52 fusion 缺 refs 应 422，实得 {r.status_code}: {r.text}")

                # A52 fusion 只引 logic（缺 creative）→ 422
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=owner,
                                 json={"move": "fusion", "content": "综合", "cognitive": {"style": "fusion"},
                                       "refs": [logic_id], "client_msg_id": "cog:g11:1:owner:onlylogic"})
                check(r.status_code == 422, f"A52 fusion 只引 logic 应 422，实得 {r.status_code}: {r.text}")

                # A52 fusion 引同类两条（logic+logic 不可得，用 creative+creative 不可能，取非认知消息）→ 422
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=owner,
                                 json={"move": "fusion", "content": "综合", "cognitive": {"style": "fusion"},
                                       "refs": [logic_id, logic_id], "client_msg_id": "cog:g11:1:owner:same"})
                check(r.status_code == 422, f"A52 fusion 同类引用应 422，实得 {r.status_code}: {r.text}")

                # A52 同 agent 两条（creative 自己再发一条 creative，再用它+logic 融合应因同 sender 判据... 
                # 判据是 logic 与 creative 的 sender 不同；此处 logic=exec creative=arch 已不同，合法路径见下）
                # A52 fusion 合法（owner 引 1 logic + 1 creative，不同 agent）
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=owner,
                                 json={"move": "fusion", "content": "双方产出综合裁决",
                                       "cognitive": {"style": "fusion", "temperature_declared": 0.5},
                                       "refs": [logic_id, creative_id],
                                       "client_msg_id": "cog:g11:1:owner:fusion"})
                check(r.status_code == 200 and r.json()["move"] == "fusion",
                      f"A52 fusion 合法应 200，实得 {r.status_code}: {r.text}")
                fusion_id = r.json()["message_id"]

                # A52 同 agent 反例：用 executor 作 logic，再让 executor 发 creative，然后 fusion 引这两条同 sender → 422
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=logic_h,
                                 json={"move": "creative", "content": "executor 的创意",
                                       "cognitive": creative_cog,
                                       "client_msg_id": "cog:g11:1:logic:creative"})
                check(r.status_code == 200, f"A52 前置 executor 发 creative 应 200，实得 {r.status_code}: {r.text}")
                same_creator_id = r.json()["message_id"]
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=owner,
                                 json={"move": "fusion", "content": "同 agent 融合",
                                       "cognitive": {"style": "fusion"},
                                       "refs": [logic_id, same_creator_id],
                                       "client_msg_id": "cog:g11:1:owner:sameagent"})
                check(r.status_code == 422, f"A52 logic 与 creative 同 agent 应 422，实得 {r.status_code}: {r.text}")

                # A53 角色约束：executor 发 fusion → 403
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=logic_h,
                                 json={"move": "fusion", "content": "越权",
                                       "cognitive": {"style": "fusion"},
                                       "refs": [logic_id, creative_id],
                                       "client_msg_id": "cog:g11:1:logic:fusionforbid"})
                check(r.status_code == 403, f"A53 executor 发 fusion 应 403，实得 {r.status_code}: {r.text}")

                # A53 owner 发 logic → 403
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=owner,
                                 json={"move": "logic", "content": "越权",
                                       "cognitive": logic_cog,
                                       "client_msg_id": "cog:g11:1:owner:logicforbid"})
                check(r.status_code == 403, f"A53 owner 发 logic 应 403，实得 {r.status_code}: {r.text}")

                # 幂等：同 sender + 同 client_msg_id 重放
                r = await c.post(f"/v0/tasks/{TID}/cognition", headers=logic_h,
                                 json={"move": "logic", "content": "逻辑脑产出：可验证事实",
                                       "cognitive": logic_cog,
                                       "client_msg_id": "cog:g11:1:logic"})
                check(r.status_code == 200 and r.json()["duplicate"] is True
                      and r.json()["message_id"] == logic_id,
                      f"幂等重放应 duplicate=true 且同 id，实得 {r.text}")

                # A54 状态不变 + timeline 三类共存
                detail = await c.get(f"/v0/tasks/{TID}", headers=owner)
                body = detail.json()
                check(body["task"]["state"] == state_before,
                      f"A54 认知后状态应不变（{state_before}），实得 {body['task']['state']}")
                types = [m["type"] for m in body["timeline"]]
                check("cognitive.logic" in types and "cognitive.creative" in types
                      and "cognitive.fusion" in types,
                      f"A54 timeline 应见三类认知消息，实得 {types}")

                # A55 全程零出站/零模型调用
                check(calls["net"] == 0, f"A55 不得外部出站/调模型，实得 {calls['net']} 次")
        finally:
            urllib.request.urlopen = _orig_urlopen
            socket.socket.connect = _orig_conn

    import asyncio
    asyncio.run(run())
    print("[PASS] G11 认知分工：A51 双风格 + A52 融合引用 + A53 角色约束 + A54 状态机不变/共存 + A55 零推理 全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G11 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
