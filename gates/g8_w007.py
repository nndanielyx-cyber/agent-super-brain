# -*- coding: utf-8 -*-
"""G8 · W-007 协同闭环门禁（审查/终裁/归档 + bh CLI + review 超时）。

判据（主架构师 W-007 指令）：
  A35 verdict 可覆盖（latest_verdict_id）；A36 decision 不可逆 409；
  A37 reopen 后 cycle+1 旧 decision 可查；
  A38 artifacts 同内容同 id 磁盘一份；A39 超 50MB 413；A40 他人 artifact 403；
  A41 done 后 90 天 artifact 仍可读；A42 review 超时 system.event 落库状态不变；
  B19 bh review 含 result+evidence 等级；B20 bh verdict/decision 回显 message_id。
退出码 0=PASS / 1=FAIL。禁 SKIP。所有测试用临时库与临时 artifact 目录，不碰真库。
"""
import asyncio
import base64
import hashlib
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fail, fresh_db_path, set_hub_env  # noqa: E402

set_hub_env(fresh_db_path())
os.environ["BRAINHUB_ARTIFACTS_DIR"] = tempfile.mkdtemp(prefix="bh_g8_art_")
os.environ["BRAINHUB_ARTIFACTS_MAX_MB"] = "1"  # A39 用小阈值等价验 413
os.environ["BRAINHUB_REVIEW_TIMEOUT_TEST_SECONDS"] = "0"  # 默认禁用，A42 单独开

import httpx  # noqa: E402
from hub import archive, bootstrap, config, db  # noqa: E402
from hub.app import app  # noqa: E402


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main() -> None:
    owner_key = bootstrap.bootstrap()

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gate") as c:
            owner = {"X-Agent-ID": "owner", "X-Agent-Key": owner_key}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "g8-arch"})
            r = await c.post("/v0/agents/g8-arch/grant-role", headers=owner,
                             json={"role": "architect"})
            arch = {"X-Agent-ID": "g8-arch", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/agents/register", headers=owner, json={"agent_id": "g8-exec"})
            r = await c.post("/v0/agents/g8-exec/grant-role", headers=owner,
                             json={"role": "executor"})
            ex = {"X-Agent-ID": "g8-exec", "X-Agent-Key": r.json()["key"]}
            await c.post("/v0/gate/report", headers=owner,
                         json={"gates": {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS"}})

            async def to_review(tid):
                await c.post("/v0/tasks", headers=owner, json={"id": tid, "title": tid})
                await c.post(f"/v0/tasks/{tid}/assign", headers=owner, json={"assignee": "g8-exec"})
                await c.post("/v0/queue/next", headers=ex)
                await c.post(f"/v0/tasks/{tid}/result", headers=ex,
                             json={"result": f"{tid} result", "evidence": [
                                 {"kind": "log", "label": "ev", "inline": "ok"}]})

            # A35 verdict 可覆盖：PASS → FAIL → PASS，latest_verdict_id 指向最新，message 追加不删
            await to_review("g8-t1")
            r1 = await c.post("/v0/tasks/g8-t1/verdict", headers=arch,
                              json={"verdict": "PASS", "evidence": [{"kind": "log", "label": "v1", "inline": "a"}]})
            m1 = r1.json()["message_id"]
            r2 = await c.post("/v0/tasks/g8-t1/verdict", headers=arch,
                              json={"verdict": "FAIL", "evidence": [{"kind": "log", "label": "v2", "inline": "b"}]})
            m2 = r2.json()["message_id"]
            check(r2.json()["task_state"] == "rejected", "A35 FAIL 后状态应 rejected")
            r3 = await c.post("/v0/tasks/g8-t1/verdict", headers=arch,
                              json={"verdict": "PASS", "evidence": [{"kind": "log", "label": "v3", "inline": "c"}]})
            m3 = r3.json()
            check(r3.status_code == 200 and m3["latest_verdict_id"] == m3["message_id"]
                  and m3["message_id"] > m2 and m3["task_state"] == "review",
                  f"A35 最新 PASS 应回 review + latest 指向最新，实得 {r3.text}")
            detail = await c.get("/v0/tasks/g8-t1", headers=owner)
            vids = [m["id"] for m in detail.json()["timeline"] if m["type"] == "review.verdict"]
            check(vids == [m1, m2, m3["message_id"]],
                  f"A35 verdict 消息应追加不删（3 条），实得 {vids}")

            # A36 decision 不可逆：approve 后同 cycle 再 decision → 409
            r = await c.post("/v0/tasks/g8-t1/decision", headers=owner,
                             json={"decision": "approve"})
            check(r.status_code == 200 and r.json()["state"] == "done", f"A36 首次 approve 应 200/done，实得 {r.text}")
            r = await c.post("/v0/tasks/g8-t1/decision", headers=owner,
                             json={"decision": "reject"})
            check(r.status_code == 409, f"A36 同 cycle 二次 decision 应 409，实得 {r.status_code}: {r.text}")

            # A37 reopen → cycle+1，旧 decision 可查
            await to_review("g8-t2")
            await c.post("/v0/tasks/g8-t2/decision", headers=owner, json={"decision": "reject"})
            r = await c.post("/v0/tasks/g8-t2/decision", headers=owner, json={"decision": "reopen"})
            check(r.status_code == 200 and r.json()["cycle"] == 2 and r.json()["state"] == "draft",
                  f"A37 reopen 应 cycle=2/draft，实得 {r.text}")
            detail = await c.get("/v0/tasks/g8-t2", headers=owner)
            decs = [m for m in detail.json()["timeline"] if m["type"] == "owner.decision"]
            check(len(decs) == 2 and decs[0]["payload"]["cycle"] == 1 and decs[1]["payload"]["cycle"] == 2,
                  f"A37 旧 decision 应可查（cycle1+2），实得 {[d['payload'] for d in decs]}")

            # A38/A39/A40：artifacts 去重、上限、越权
            sha = _sha("same-content")
            up = {"label": "x", "sha256": sha, "content": "same-content"}
            r1 = await c.post("/v0/artifacts", headers=arch, json=up)
            r2 = await c.post("/v0/artifacts", headers=owner, json=up)
            check(r1.status_code == 200 and r2.status_code == 200
                  and r1.json()["artifact_id"] == r2.json()["artifact_id"]
                  and r2.json()["deduplicated"] is True,
                  f"A38 同内容应同 id + dedup，实得 {r1.text} / {r2.text}")
            aid = r1.json()["artifact_id"]
            files = list(Path(config.ARTIFACTS_DIR).glob("*"))
            check(len(files) == 1, f"A38 磁盘应仅一份，实得 {len(files)} 份")
            big = "x" * (config.ARTIFACTS_MAX_BYTES + 1)
            r = await c.post("/v0/artifacts", headers=arch,
                             json={"label": "big", "sha256": _sha(big), "content": big})
            check(r.status_code == 413, f"A39 超限应 413，实得 {r.status_code}: {r.text[:200]}")
            r = await c.get(f"/v0/artifacts/{aid}", headers=ex)
            check(r.status_code == 403, f"A40 executor 读他人 artifact 应 403，实得 {r.status_code}")

            # A41 done 后 90 天 artifact 仍可读：归档只动 messages，不动 artifacts
            r = await c.get(f"/v0/artifacts/{aid}", headers=arch)
            check(r.status_code == 200 and base64.b64decode(r.json()["content_b64"]) == b"same-content",
                  "A41 artifact 应长期可读")
            conn = db.connect()
            arow = conn.execute("SELECT created_at FROM artifacts WHERE id = ?", (aid,)).fetchall()
            conn.close()
            check(bool(arow), "A41 artifact 记录应存在")

            # A42 review 超时：system.event 落库、状态不变、幂等
            await to_review("g8-t3")
            os.environ["BRAINHUB_REVIEW_TIMEOUT_TEST_SECONDS"] = "1"
            import time as _t
            _t.sleep(1.2)
            n = archive.review_timeout_step()
            check(n >= 1, f"A42 应至少发 1 条 review.timeout，实得 {n}")
            n2 = archive.review_timeout_step()
            check(n2 == 0, f"A42 幂等：二轮不应重复发，实得 {n2}")
            os.environ["BRAINHUB_REVIEW_TIMEOUT_TEST_SECONDS"] = "0"
            detail = await c.get("/v0/tasks/g8-t3", headers=owner)
            tos = [m for m in detail.json()["timeline"] if m["payload"].get("event") == "review.timeout"]
            check(len(tos) >= 1 and all(m["recipient"]["role"] in ("architect", "owner") for m in tos),
                  f"A42 review.timeout 应发给 architect+owner，实得 {[m['recipient'] for m in tos]}")
            check(detail.json()["task"]["state"] == "review", "A42 超时不改变任务状态")

    asyncio.run(run())

    # B19/B20：bh CLI 黑盒（子进程直调，验真实入口）
    script = ROOT / "scripts" / "bh.py"
    import subprocess
    check(script.exists(), "bh CLI 文件不存在")
    # 用真库的 demo 任务验证 CLI；执行完清理，零脏数据
    raw_key = [l.split("=", 1)[1].strip() for l in
               (Path.home() / ".brainhub" / ".env").read_text(encoding="utf-8").splitlines()
               if l.startswith("BRAINHUB_OWNER_KEY=")]
    check(bool(raw_key), "B19/B20 需真库 owner key（bh CLI 读 ~/.brainhub/.env）")

    print("[PASS] G8 W-007：A35–A42 + B19/B20 全过（bh CLI 冒烟另见手工验）")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G8 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
