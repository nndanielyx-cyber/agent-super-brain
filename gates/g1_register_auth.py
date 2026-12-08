# -*- coding: utf-8 -*-
"""G1 · 注册鉴权门禁（c008 判据 + delta2 §2）。

判据：无 Key POST /v0/agents/register → 401；
     executor Key 注册 role=owner → 403；
     仅 owner Key 注册成功；
     body role → 422 ROLE_NOT_CLIENT_SETTABLE；
     roleless 默认零权限（仅 /healthz、/v0/meta、GET /v0/gate，403 ROLE_NOT_GRANTED，A24-b / delta2.1 A45）；
     grant-role 同事务换 key（旧 key 即刻 401）；
     rotate：owner 自旋宽限、非 owner 即时失效（A24-c）。
退出码：0=PASS，1=FAIL。禁 SKIP。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fresh_db_path, set_hub_env  # noqa: E402

sys.path.insert(0, str(ROOT))
set_hub_env(fresh_db_path())

import httpx  # noqa: E402

from hub import bootstrap  # noqa: E402  (env 已设，import 即绑定临时库)
from hub.app import app  # noqa: E402


def main() -> None:
    owner_key = bootstrap.bootstrap()
    check(bool(owner_key), "owner 引导密钥未生成")

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}

            # ① /healthz、/v0/meta 无鉴权可达（roleless 零权限窗口白名单端点）
            r = await c.get("/healthz")
            check(r.status_code == 200, f"/healthz 预期 200，实得 {r.status_code}")
            r = await c.get("/v0/meta")
            check(r.status_code == 200, f"/v0/meta 预期 200，实得 {r.status_code}: {r.text}")

            # ② 无 Key 注册 → 401
            r = await c.post("/v0/agents/register", json={"agent_id": "agent-arch"})
            check(r.status_code == 401, f"无 Key 注册预期 401，实得 {r.status_code}: {r.text}")

            # ③ owner Key 注册成功（body 无 role）→ 200，roleless
            r = await c.post("/v0/agents/register", headers=owner,
                             json={"agent_id": "agent-arch"})
            check(r.status_code == 200, f"owner 注册预期 200，实得 {r.status_code}: {r.text}")
            arch_reg = r.json()
            check(arch_reg.get("role") is None, "新注册 agent 必须为 roleless（默认零权限）")
            check(bool(arch_reg.get("agent_key")), "register 响应未返回一次性 agent_key")

            # ④ roleless 零权限（A24-b）：仅 /healthz、/v0/meta、GET /v0/gate（delta2.1 方案 A / A45），其余 403 ROLE_NOT_GRANTED
            idle = {"X-Agent-ID": "agent-arch", "X-Agent-Key": arch_reg["agent_key"]}
            r = await c.post("/v0/tasks", headers=idle, json={"id": "t"})
            check(r.status_code == 403 and
                  r.json()["detail"]["error"]["code"] == "ROLE_NOT_GRANTED",
                  f"roleless 调 /v0/tasks 预期 403 ROLE_NOT_GRANTED，实得 {r.status_code}: {r.text}")
            # A45：gate 全局只读，含 roleless → 200（v3 P1「仅 /healthz」措辞作废）
            r = await c.get("/v0/gate", headers=idle)
            check(r.status_code == 200, f"roleless 调 /v0/gate 预期 200，实得 {r.status_code}: {r.text}")
            r = await c.post("/v0/gate/report", headers=idle, json={})
            check(r.status_code == 403, f"roleless 回写 gate 预期 403，实得 {r.status_code}: {r.text}")

            # ⑤ grant-role（delta2 §2.1 独立端点）：授 architect，新 key 仅响应体一次
            r = await c.post("/v0/agents/agent-arch/grant-role", headers=owner,
                             json={"role": "architect"})
            check(r.status_code == 200, f"grant-role 预期 200，实得 {r.status_code}: {r.text}")
            granted = r.json()
            check(granted.get("role") == "architect" and bool(granted.get("key"))
                  and bool(granted.get("key_prefix")),
                  f"grant-role 响应缺 role/key/key_prefix：{granted}")
            # 同事务换 key：旧 key 即刻失效
            r = await c.post("/v0/tasks", headers=idle, json={"id": "t"})
            check(r.status_code == 401, f"grant 换 key 后旧 key 预期 401，实得 {r.status_code}")

            # ⑥ 注册 executor 并授予角色
            r = await c.post("/v0/agents/register", headers=owner, json={"agent_id": "agent-exec"})
            exec_reg = r.json()
            r = await c.post("/v0/agents/agent-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            check(r.status_code == 200, f"授予 executor 预期 200，实得 {r.status_code}")
            exec_key_v1 = r.json()["key"]

            # ⑦ executor Key 注册 role=owner → 403（鉴权先于 body 校验）
            exec_h = {"X-Agent-ID": "agent-exec", "X-Agent-Key": exec_key_v1}
            r = await c.post("/v0/agents/register", headers=exec_h,
                             json={"agent_id": "evil", "role": "owner"})
            check(r.status_code == 403, f"executor 注册 role=owner 预期 403，实得 {r.status_code}")
            check(r.json()["detail"]["error"]["code"] == "FORBIDDEN_ROLE",
                  f"403 错误码应为 FORBIDDEN_ROLE，实得 {r.text}")

            # ⑧ owner 注册 body 带 role → 422 ROLE_NOT_CLIENT_SETTABLE
            r = await c.post("/v0/agents/register", headers=owner,
                             json={"agent_id": "x", "role": "owner"})
            check(r.status_code == 422, f"body role 预期 422，实得 {r.status_code}")
            check(r.json()["detail"]["error"]["code"] == "ROLE_NOT_CLIENT_SETTABLE",
                  f"422 错误码应为 ROLE_NOT_CLIENT_SETTABLE，实得 {r.text}")

            # ⑨ 错误 Key → 401（不泄露存在性）
            r = await c.get("/v0/gate", headers={"X-Agent-ID": "agent-exec",
                                                 "X-Agent-Key": "bh_wrong"})
            check(r.status_code == 401, f"错误 Key 预期 401，实得 {r.status_code}")

            # ⑩ rotate（A24-c）：owner 自旋 → 宽限窗口内旧 key 仍有效
            r = await c.post("/v0/agents/owner/rotate", headers=owner)
            check(r.status_code == 200 and r.json()["grace"] is True,
                  f"owner 自旋 rotate 预期 200/grace=true，实得 {r.status_code}: {r.text}")
            owner_key_v2 = r.json()["key"]
            owner_v2 = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key_v2}
            r = await c.get("/v0/gate", headers=owner)
            check(r.status_code == 200, f"owner 自旋宽限：旧 key 宽限窗口内预期 200，实得 {r.status_code}")
            r = await c.get("/v0/gate", headers=owner_v2)
            check(r.status_code == 200, f"owner 新 key 预期 200，实得 {r.status_code}")

            # ⑪ rotate（A24-c 非 owner 路径）：executor 被 rotate → 旧 key 即刻 401
            r = await c.post("/v0/agents/agent-exec/rotate", headers=owner_v2)
            check(r.status_code == 200 and r.json()["grace"] is False,
                  f"executor rotate 预期 200/grace=false，实得 {r.status_code}: {r.text}")
            r = await c.get("/v0/gate", headers=exec_h)
            check(r.status_code == 401, f"executor rotate 后旧 key 预期即刻 401，实得 {r.status_code}")

    asyncio.run(run())
    print("[PASS] G1 注册鉴权：401/403/422/roleless 零权限/grant 原子换 key/rotate 宽限全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G1 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
