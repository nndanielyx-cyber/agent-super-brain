# -*- coding: utf-8 -*-
"""BrainHub hub（W-002：MCP 完整实现 + submit/pull + artifacts + verdict/decision）。

W-001 判据（保留）：
- G1：register owner-only；无 Key → 401；非 owner → 403；body role → 422 ROLE_NOT_CLIENT_SETTABLE。
- delta2 §2.2/§2.3：grant-role 独立端点 + 同事务原子 + roleless 零权限（仅 /healthz、/v0/meta）。
- delta2 §2.4：rotate owner-only；grace 仅限 owner 自旋（5 分钟），非 owner 即时失效。
- delta2 §1.1/§1.2：claim 与 gate/report 均 BEGIN IMMEDIATE；release 服务端计算。
- delta2 §3：status 收敛 pending→acked→archived；pull 不改变状态；ack 幂等返回首次 acked_at。
- delta2 §5：claim 只转移状态，赋权在 assign；executor 读权限由 assignee 派生。
W-002 判据（delta2 §4.2 解锁 + c003 状态机 + c002 §2.5）：
- verdict/decision 状态机后半段：review→done（仅 owner）/review→rejected（owner/architect）/
  rejected→draft reopen（仅 owner，cycle+1 + system.event task.reopened）。
- review.verdict 必须至少 1 条 Evidence，否则 422（c003 §2.3）。
- artifacts：sha256 校验不符 → 422 EVIDENCE_HASH_MISMATCH；读取越权 → 403 ARTIFACT_NOT_OWNED。
- revoke：revoked_at=now，后续 401 KEY_REVOKED（c002 §2.5）。
- FORBIDDEN_TYPE：review.request/system.event 客户端手工发 → 422（c003 §2.1）。
"""
import base64
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import asyncio

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from hub import auth, config, db
from hub import archive as archive_mod

app = FastAPI(title="BrainHub hub (W-001 gate skeleton)", version="0.2.0-w001")


@app.on_event("startup")
async def _start_background_tasks():
    """C-009 §2.1：archived 定时归档循环（进程内 asyncio，每 1h 检查）。"""
    db.init_db()  # W-006：老库补 batch_runs 表（CREATE IF NOT EXISTS 幂等）
    db.pin_wal()  # G6 A34 根治：常开锚定连接，杜绝 WAL -shm 重建瞬时 readonly
    archive_mod.start()


def _now() -> str:
    return db.now_iso()


def _conn():
    return db.connect()


def _err(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code}})


def _sys_event(conn, recipient_id: str, event: str, detail: dict, correlation_id: str) -> None:
    """system.event 消息（delta2 §1.2 gate.opened / §2.2 role.granted / §1.1 claim）。"""
    _insert_message(
        conn, "system", recipient_id, event, detail, correlation_id,
        f"{event}:{recipient_id}:{detail.get('task_id', detail.get('role', ''))}:{_now()}",
    )


# ---------------------------------------------------------------- C-009 §1 消息模型
_PSEUDO_ROLES = ("system", "owner", "architect")


def _agent_role(conn, agent_id: str | None) -> str | None:
    """c003 §2 角色：真实 agent 查表；system/owner/architect 伪主体直接映射。"""
    if not agent_id:
        return None
    rows = conn.execute(
        "SELECT role FROM agents WHERE agent_id = ?", (agent_id,)
    ).fetchall()
    if rows:
        return rows[0]["role"]
    return agent_id if agent_id in _PSEUDO_ROLES else None


def _insert_message(conn, sender_id, recipient_id, mtype, payload, correlation_id,
                    client_msg_id, refs=None, status: str = "pending") -> int:
    """C-009 §1.1 全量字段落库：role 对 + refs_json + cycle（查任务表回填）。"""
    srole = _agent_role(conn, sender_id)
    rrole = _agent_role(conn, recipient_id)
    trows = conn.execute(
        "SELECT cycle FROM tasks WHERE id = ?", (correlation_id,)
    ).fetchall()
    cycle = trows[0]["cycle"] if trows else 1
    refs_obj = refs if refs is not None else {"task_id": correlation_id}
    cur = conn.execute(
        "INSERT INTO messages (sender_id, sender_role, recipient_id, recipient_role, type, "
        "payload_json, refs_json, correlation_id, client_msg_id, cycle, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (sender_id, srole, recipient_id, rrole, mtype,
         json.dumps(payload, ensure_ascii=False),
         json.dumps(refs_obj, ensure_ascii=False),
         correlation_id, client_msg_id, cycle, status, _now()),
    )
    return cur.lastrowid


def _msg_obj(conn, r) -> dict:
    """C-009 §1.1 消息对象（14 字段）+ 白名单扩展 acked_at + evidence 关联数组。"""
    evs = conn.execute(
        "SELECT id, kind, label, content_ref, verified, verification "
        "FROM evidence WHERE message_id = ?",
        (r["id"],),
    ).fetchall()
    return {
        "id": r["id"],
        "created_at": r["created_at"],
        "sender": {"role": r["sender_role"], "agent_id": r["sender_id"]},
        "recipient": {"role": r["recipient_role"], "agent_id": r["recipient_id"]},
        "type": r["type"],
        "refs": json.loads(r["refs_json"]) if r["refs_json"] else None,
        "payload": json.loads(r["payload_json"]),
        "evidence": [{**dict(e), "verified": bool(e["verified"])} for e in evs],
        "status": r["status"],
        "correlation_id": r["correlation_id"],
        "client_msg_id": r["client_msg_id"],
        "cycle": r["cycle"],
        "acked_at": r["acked_at"],  # 白名单扩展字段（C-009 §1.1）
    }


# ---------------------------------------------------------------- /healthz /v0/meta
@app.get("/healthz")
def healthz():
    """无鉴权（roleless 可达，delta2 §2.3）。"""
    return {"status": "ok"}


@app.get("/v0/meta")
def meta():
    """版本信息（roleless 可达，delta2 §2.3 零权限窗口）。"""
    return {
        "name": "BrainHub hub",
        "version": "0.2.0-w001",
        "message_statuses": list(config.MESSAGE_STATUSES),
        "gate_release_required": list(config.GATE_RELEASE_REQUIRED),
    }


# ---------------------------------------------------------------- register
@app.post("/v0/agents/register")
async def agents_register(request: Request):
    conn = _conn()
    try:
        # 鉴权先行：无 Key → 401；非 owner（含 executor）→ 403（先于 body 校验，
        # 使 G1「executor Key 注册 role=owner → 403」成立）
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")

        body = await request.json()
        if "role" in body:
            # PR v2：role 不可由客户端在 register body 指定（delta2 §2.5 备选 A 不采用）
            raise _err(422, config.ERR_ROLE_NOT_CLIENT_SETTABLE)

        agent_id = body.get("agent_id")
        if not agent_id or not isinstance(agent_id, str):
            raise _err(422, config.ERR_VALIDATION)

        raw_key, key_id, key_hash = auth.new_agent_key(prefix="bh")
        conn.execute(
            "INSERT INTO agents (agent_id, key_id, key_prefix, key_hash, role, created_at) "
            "VALUES (?, ?, ?, ?, NULL, ?)",
            (agent_id, key_id, raw_key[:12], key_hash, _now()),
        )
        conn.commit()
        # 新 key 仅此一次返回；不写日志（delta2 §2.2）
        return {"agent_id": agent_id, "key_id": key_id, "agent_key": raw_key, "role": None}
    finally:
        conn.close()


# ---------------------------------------------------------------- grant-role / rotate
@app.post("/v0/agents/{agent_id}/grant-role")
async def agents_grant_role(agent_id: str, request: Request):
    """owner-only 授予路径（delta2 §2.1）。role 更新 + 新 key 签发 + 旧 key 失效同事务原子。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")

        body = await request.json()
        role = body.get("role")
        if role not in config.GRANTABLE_ROLES:
            raise _err(422, config.ERR_VALIDATION)

        with db.immediate(conn):
            result = auth.issue_and_revoke(conn, agent_id, role, grace=False)
            _sys_event(conn, agent_id, "system.event",
                       {"event": "role.granted", "role": role}, correlation_id="grant-role")
        return {"agent_id": agent_id, "role": role,
                "key": result["raw_key"], "key_prefix": result["raw_key"][:12]}
    finally:
        conn.close()


@app.post("/v0/agents/{agent_id}/rotate")
async def agents_rotate(agent_id: str, request: Request):
    """owner-only 换 key（delta2 §2.4）：owner 自旋宽限 5 分钟，非 owner 即时失效。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")
        self_rotate = agent["agent_id"] == agent_id
        with db.immediate(conn):
            result = auth.issue_and_revoke(conn, agent_id, None, grace=self_rotate)
            _sys_event(conn, agent_id, "system.event",
                       {"event": "key.rotated", "grace": self_rotate}, correlation_id="rotate")
        return {"agent_id": agent_id, "key": result["raw_key"],
                "key_prefix": result["raw_key"][:12], "grace": self_rotate}
    finally:
        conn.close()


# ---------------------------------------------------------------- gate
@app.get("/v0/gate")
async def gate_get(request: Request):
    """gate 状态位全局只读（delta2.1 方案 A / A45）：持有效 key 的所有角色含 roleless 可读。

    get_agent 双头校验保留（无 key/未知/吊销 → 401）；仅去掉 require_role。
    写仍仅 owner（/v0/gate/report），排障可观测、无提权面。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        rows = conn.execute(
            "SELECT g1, g2, g3, g4, g5, release, release_at, reason "
            "FROM gate_state WHERE id = 1"
        ).fetchall()
        row = rows[0]
        return {"g1": row["g1"], "g2": row["g2"], "g3": row["g3"], "g4": row["g4"],
                "g5": row["g5"], "release": row["release"], "release_at": row["release_at"],
                "reason": row["reason"]}
    finally:
        conn.close()


@app.post("/v0/gate/report")
async def gate_report(request: Request):
    """owner 回写门禁（delta2 §1.2）：release 服务端计算，不接受客户端写；BEGIN IMMEDIATE 串行。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")

        body = await request.json()
        gates = body.get("gates")
        if not isinstance(gates, dict) or not gates:
            raise _err(422, config.ERR_VALIDATION)
        normalized = {}
        for k, v in gates.items():
            key = k.lower()
            if key not in config.GATE_KEYS:
                raise _err(422, config.ERR_VALIDATION)
            val = str(v).upper()
            if val not in ("PASS", "FAIL"):  # SKIP 非法（G1–G4 禁 SKIP）
                raise _err(422, config.ERR_VALIDATION)
            normalized[key] = val

        with db.immediate(conn):
            rows = conn.execute(
                "SELECT g1, g2, g3, g4, g5, release FROM gate_state WHERE id = 1"
            ).fetchall()
            row = rows[0]
            current = {k: (normalized[k] if k in normalized else row[k])
                       for k in config.GATE_KEYS}
            release = int(all(current[k] == "PASS" for k in config.GATE_RELEASE_REQUIRED))
            flipped = release == 1 and row["release"] != 1
            conn.execute(
                "UPDATE gate_state SET g1=?, g2=?, g3=?, g4=?, g5=?, release=?, release_at=?, "
                "reason=?, updated_at=?, updated_by=? WHERE id=1",
                (current["g1"], current["g2"], current["g3"], current["g4"], current["g5"],
                 release, _now() if release else None,
                 "all required gates PASS" if release else "required gates not all PASS",
                 _now(), agent["agent_id"]),
            )
            if flipped:
                _sys_event(conn, "owner", "system.event",
                           {"event": "gate.opened", "release": 1}, correlation_id="gate")
        return {"release": release, "gates": current, "flipped": flipped}
    finally:
        conn.close()


# ---------------------------------------------------------------- W-006 业务端点
_TASK_STATES = ("draft", "assigned", "running", "review", "done", "cancelled", "rejected")


def _task_obj(r) -> dict:
    return {
        "id": r["id"], "title": r["title"], "state": r["state"],
        "assignee": r["assignee"], "claimed_by": r["claimed_by"],
        "cycle": r["cycle"], "result": r["result"],
        "created_at": r["created_at"], "updated_at": r["updated_at"],
    }


@app.get("/v0/tasks")
async def tasks_list(request: Request, status: str | None = None,
                     assignee: str | None = None, correlation_id: str | None = None,
                     cursor: str | None = None, limit: int = 50):
    """W-006 A27/A28：任务列表过滤 + 稳定游标分页 + executor 本人可见性隔离。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        if limit < 1 or limit > 200:
            raise _err(422, config.ERR_VALIDATION)
        clauses, params = [], []
        if status:
            clauses.append("state = ?")
            params.append(status)
        if assignee:
            clauses.append("assignee = ?")
            params.append(assignee)
        if correlation_id:
            # task 无独立 correlation_id 列；消息线程键 ≡ task_id
            clauses.append("id = ?")
            params.append(correlation_id)
        if agent["role"] == "executor":
            clauses.append("(assignee = ? OR claimed_by = ?)")
            params.extend([agent["agent_id"], agent["agent_id"]])
        if cursor:
            clauses.append("id > ?")
            params.append(cursor)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit + 1)
        rows = conn.execute(
            "SELECT id,title,state,assignee,claimed_by,cycle,result,created_at,updated_at "
            "FROM tasks" + where + " ORDER BY id ASC LIMIT ?", params,
        ).fetchall()
        tasks = [_task_obj(r) for r in rows]
        next_cursor = None
        if len(tasks) > limit:
            tasks.pop()  # 多取一条仅判有无下一页，不外泄
            next_cursor = tasks[-1]["id"]  # 游标 = 末条返回项（配合 id > cursor）
        return {"tasks": tasks, "next_cursor": next_cursor}
    finally:
        conn.close()


@app.get("/v0/stats/tasks")
async def tasks_stats(request: Request):
    """W-006 A29：任务聚合（按状态/按 assignee/平均完成周期），空库返回零值。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "owner")
        state_rows = conn.execute(
            "SELECT state, COUNT(*) AS n FROM tasks GROUP BY state"
        ).fetchall()
        counts = {r["state"]: r["n"] for r in state_rows}
        by_status = {s: counts.get(s, 0) for s in _TASK_STATES}
        agent_rows = conn.execute(
            "SELECT COALESCE(assignee, '(unassigned)') AS a, COUNT(*) AS n "
            "FROM tasks GROUP BY a ORDER BY a"
        ).fetchall()
        by_agent = {r["a"]: r["n"] for r in agent_rows}
        cycle = conn.execute(
            "SELECT AVG((julianday(updated_at) - julianday(created_at)) * 86400.0) AS avg_s "
            "FROM tasks WHERE state = 'done' AND updated_at IS NOT NULL"
        ).fetchall()
        avg_s = cycle[0]["avg_s"] if cycle else None
        return {
            "total": sum(counts.values()),
            "by_status": by_status,
            "by_agent": by_agent,
            "avg_cycle_seconds": round(avg_s, 3) if avg_s is not None else None,
        }
    finally:
        conn.close()


@app.post("/v0/tasks/batch")
async def tasks_batch(request: Request):
    """W-006 A30：≤50 条单事务批量建任务；任一条非法全回滚；同幂等键重放同一批 id。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "owner")
        body = await request.json()
        items = body.get("tasks")
        idem = body.get("idempotency_key") or request.headers.get("idempotency-key")
        if not isinstance(items, list) or not (1 <= len(items) <= 50) or not idem:
            raise _err(422, config.ERR_VALIDATION)
        ids, titles = [], []
        for it in items:
            if not isinstance(it, dict) or not it.get("id"):
                raise _err(422, config.ERR_VALIDATION)
            if it["id"] in ids:
                raise _err(422, config.ERR_VALIDATION)  # 批内重复 id
            ids.append(it["id"])
            titles.append(it.get("title", ""))
        with db.immediate(conn):
            seen = conn.execute(
                "SELECT task_ids FROM batch_runs WHERE idempotency_key = ?", (idem,)
            ).fetchall()
            if seen:
                return {"task_ids": json.loads(seen[0]["task_ids"]), "replayed": True}
            dup = conn.execute(
                "SELECT id FROM tasks WHERE id IN (%s)" % ",".join("?" * len(ids)), ids
            ).fetchall()
            if dup:
                raise _err(422, config.ERR_VALIDATION)  # 已存在 id：整批回滚
            now = _now()
            for tid, title in zip(ids, titles):
                conn.execute(
                    "INSERT INTO tasks (id,title,state,created_at) VALUES (?,?,'draft',?)",
                    (tid, title, now),
                )
            conn.execute(
                "INSERT INTO batch_runs (idempotency_key,task_ids,agent_id,created_at) "
                "VALUES (?,?,?,?)",
                (idem, json.dumps(ids), agent["agent_id"], now),
            )
        return {"task_ids": ids, "replayed": False}
    finally:
        conn.close()


# ---------------------------------------------------------------- tasks
@app.post("/v0/tasks")
async def tasks_create(request: Request):
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "owner")
        body = await request.json()
        task_id = body.get("id") or body.get("task_id")
        if not task_id:
            raise _err(422, config.ERR_VALIDATION)
        conn.execute(
            "INSERT OR IGNORE INTO tasks (id, title, state, created_at) VALUES (?, ?, 'draft', ?)",
            (task_id, body.get("title", ""), _now()),
        )
        conn.commit()
        return {"task_id": task_id, "state": "draft"}
    finally:
        conn.close()


@app.post("/v0/tasks/{task_id}/assign")
async def tasks_assign(task_id: str, request: Request):
    """派发（delta2 §5：赋权发生在 assign，claim 只转移状态）。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "owner")
        body = await request.json()
        assignee = body.get("assignee")
        if not assignee:
            raise _err(422, config.ERR_VALIDATION)
        with db.immediate(conn):
            rows = conn.execute(
                "UPDATE tasks SET state = 'assigned', assignee = ?, updated_at = ? "
                "WHERE id = ? AND state = 'draft' RETURNING id, state, assignee",
                (assignee, _now(), task_id),
            ).fetchall()
            if not rows:
                raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        return {"task_id": task_id, "state": "assigned", "assignee": assignee}
    finally:
        conn.close()


@app.get("/v0/tasks/{task_id}")
async def tasks_get(task_id: str, request: Request):
    """详情 + 时间线（api-surface §2；W-003）。executor 读权限由 assignee 派生（delta2 §5）。

    timeline：correlation_id ≡ task_id 的全消息（按 id 升序）+ 各消息挂靠的证据聚合
    （c003 §5：全链路一键拉时间线）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        rows = conn.execute(
            "SELECT id, title, state, assignee, claimed_by, cycle, result, created_at "
            "FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchall()
        if not rows:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        row = rows[0]
        if agent["role"] == "executor" and agent["agent_id"] not in (row["assignee"], row["claimed_by"]):
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        timeline = []
        for m in conn.execute(
            "SELECT * FROM messages WHERE correlation_id = ? ORDER BY id ASC",
            (task_id,),
        ).fetchall():
            timeline.append(_msg_obj(conn, m))
        return {"task": dict(row), "timeline": timeline}
    finally:
        conn.close()


@app.post("/v0/tasks/{task_id}/result")
async def tasks_result(task_id: str, request: Request):
    """提交结果（A13 幂等；W-003 判据 c003 §2.1/§5）：仅被领取人可提交；running→review。

    同事务：①落 task.result（client_msg_id 含 cycle，跨轮幂等）；
    ②evidence[] 校验落 evidence 表（hash 不符 422，整事务回滚）；
    ③system 派生 review.request（recipient=architect，payload 带 parent_message_id/cycle）；
    同任务已有未 acked 的旧 review.request 自动 archived（c003 §2.1）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "executor", "owner")
        body = await request.json()
        result = body.get("result", "")
        rows = conn.execute(
            "SELECT state, claimed_by, cycle FROM tasks WHERE id = ?", (task_id,)
        ).fetchall()
        if not rows:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        row = rows[0]
        if row["claimed_by"] != agent["agent_id"]:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        if row["state"] == "review":
            return {"task_id": task_id, "state": "review", "duplicate": True}  # A13 幂等
        if row["state"] != "running":
            raise _err(409, config.ERR_INVALID_TRANSITION)
        with db.immediate(conn):
            conn.execute(
                "UPDATE tasks SET state = 'review', result = ?, updated_at = ? "
                "WHERE id = ? AND state = 'running'",
                (str(result), _now(), task_id),
            )
            result_mid = _insert_message(
                conn, agent["agent_id"], "owner", "task.result",
                {"task_id": task_id, "result": str(result)},
                task_id,  # correlation_id ≡ task_id（delta2 P2-1）
                f"task.result:{task_id}:{row['cycle']}:{agent['agent_id']}",
            )
            stored = _store_evidence(conn, result_mid, agent, body.get("evidence"))
            # 同任务已有未 acked 的 review.request 自动 archived（c003 §2.1）
            conn.execute(
                "UPDATE messages SET status = 'archived' "
                "WHERE type = 'review.request' AND correlation_id = ? AND status = 'pending'",
                (task_id,),
            )
            # system 同事务派生 review.request（c003 §2.1/§5）；UNIQUE(task_id, cycle) 语义由
            # client_msg_id 承载（sender=system 恒定），同 cycle 重放撞 UNIQUE 即防重放
            _insert_message(
                conn, "system", "architect", "review.request",
                {"task_id": task_id, "result_summary": str(result)[:200],
                 "parent_message_id": result_mid,
                 "cycle": row["cycle"]},
                task_id,
                f"review.request:{task_id}:{row['cycle']}",
            )
            review_req_mid = conn.execute(
                "SELECT id FROM messages WHERE client_msg_id = ? AND sender_id = 'system'",
                (f"review.request:{task_id}:{row['cycle']}",),
            ).fetchall()[0]["id"]
        return {"task_id": task_id, "state": "review", "duplicate": False,
                "message_id": result_mid, "review_request_id": review_req_mid,
                "evidence": stored}
    finally:
        conn.close()


# ---------------------------------------------------------------- queue/next
@app.post("/v0/queue/next")
async def queue_next(request: Request):
    """原子领取（executor，delta2 §1.1）。服务端事务内强制 gate（P0-A / A23）。

    BEGIN IMMEDIATE 内裸 SQL 读 release + 单条 UPDATE 状态守卫（assignee 进 WHERE）；
    claim 只转移状态（assigned→running），赋权在 assign（delta2 §5）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "executor")
        caller = agent["agent_id"]

        with db.immediate(conn):
            # 裸 SQL 读 gate（delta2 §1.4）：release=0 → 409，领取被拒
            if db.read_gate_release(conn) != 1:
                raise _err(409, config.ERR_GATE_LOCKED)
            rows = conn.execute(
                "UPDATE tasks SET state = 'running', claimed_by = ?, updated_at = ? "
                "WHERE id = ("
                "  SELECT id FROM tasks"
                "  WHERE state = 'assigned' AND assignee = ?"
                "  ORDER BY created_at, id LIMIT 1"
                ") AND state = 'assigned' AND assignee = ? "
                "RETURNING id, title, state, assignee",
                (caller, _now(), caller, caller),
            ).fetchall()
            if not rows:
                return Response(status_code=204)  # 空队列：即时返回，不阻塞不轮询
            row = rows[0]
            _sys_event(conn, caller, "system.event",
                       {"event": "task.claimed", "task_id": row["id"]},
                       correlation_id=row["id"])
        return {
            "task": {
                "task_id": row["id"],
                "title": row["title"],
                "state": row["state"],
                "assignee": row["assignee"],
            }
        }
    finally:
        conn.close()


# ---------------------------------------------------------------- evidence（c003 §2.3）
EVIDENCE_KINDS = ("diff", "log", "test_report", "file", "url", "screenshot")


def _store_evidence(conn, message_id: int, agent: dict, evidence_list) -> list[dict]:
    """校验并落库 evidence，返回回显（verified/verification 服务端写入，delta1 §3）。

    - inline 非空 → sha256(inline)==hash，不符 422 EVIDENCE_HASH_MISMATCH；过则 verification=inline。
    - content_ref=artifact:<id> → 校验 artifacts.sha256；过则 verification=artifact；
      归属不符（produced_by != sender 且 caller 无 owner/architect 读权）→ 422 ARTIFACT_NOT_OWNED
      （delta2 §7 P1-4）。
    - 外部路径/URL → 允许通过但 verified=false / verification=unverified。
    """
    if evidence_list is None:
        return []
    if not isinstance(evidence_list, list):
        raise _err(422, config.ERR_VALIDATION)
    out = []
    for ev in evidence_list:
        if not isinstance(ev, dict):
            raise _err(422, config.ERR_VALIDATION)
        kind, label = ev.get("kind"), ev.get("label")
        if kind not in EVIDENCE_KINDS or not label:
            raise _err(422, config.ERR_VALIDATION)
        inline = ev.get("inline")
        content_ref = ev.get("content_ref")
        ev_hash = (ev.get("hash") or "").replace("sha256:", "")
        verified, verification = 0, "unverified"
        if inline:
            digest = hashlib.sha256(inline.encode("utf-8")).hexdigest()
            if ev_hash and ev_hash != digest:
                raise _err(422, config.ERR_EVIDENCE_HASH_MISMATCH)
            verified, verification = 1, "inline"
        elif content_ref and content_ref.startswith("artifact:"):
            aid = content_ref.split("artifact:", 1)[1]
            rows = conn.execute(
                "SELECT sha256, produced_by FROM artifacts WHERE id = ?", (aid,)
            ).fetchall()
            if not rows:
                raise _err(422, config.ERR_VALIDATION)
            art = rows[0]
            if ev_hash and ev_hash != art["sha256"]:
                raise _err(422, config.ERR_EVIDENCE_HASH_MISMATCH)
            if (art["produced_by"] != agent["agent_id"]
                    and agent.get("role") not in ("owner", "architect")):
                raise _err(422, config.ERR_ARTIFACT_NOT_OWNED)
            verified, verification = 1, "artifact"
        cur = conn.execute(
            "INSERT INTO evidence (message_id, kind, label, content_ref, inline, hash, "
            "verified, verification, produced_by, produced_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (message_id, kind, label, content_ref, inline, ev_hash or None,
             verified, verification, agent["agent_id"], _now()),
        )
        out.append({"id": cur.lastrowid, "kind": kind, "label": label,
                    "content_ref": content_ref, "verified": bool(verified),
                    "verification": verification})
    return out


def _require_task_state(conn, task_id: str, *states: str) -> dict:
    """取任务并校验状态；不存在 404（越权掩码），非法转移 409 + current_state。"""
    rows = conn.execute(
        "SELECT id, state, assignee, claimed_by, cycle FROM tasks WHERE id = ?", (task_id,)
    ).fetchall()
    if not rows:
        raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
    row = dict(rows[0])
    if row["state"] not in states:
        raise HTTPException(status_code=409, detail={"error": {
            "code": config.ERR_INVALID_TRANSITION, "current_state": row["state"]}})
    return row


# ---------------------------------------------------------------- W-002 verdict / decision
@app.post("/v0/tasks/{task_id}/verdict")
async def tasks_verdict(task_id: str, request: Request):
    """architect 审查结论（c003 §3.2 + W-007 A35 可覆盖）：
    - 必须至少 1 条 Evidence，否则 422（c003 §2.3）。
    - 同 task 同 cycle 可多次 POST：message 追加不删，tasks.latest_verdict_id 指向最新。
    - PASS → 状态不动（auto_done_on_pass=false）；FAIL → review→rejected。
    - 最新为准：若最新为 PASS 且上一条为 FAIL，状态由 rejected 回到 review（改判仅 verdict 覆盖，
      不可逆的 decision 仍只认 owner.reopen，A36）。
    - 非 review/rejected 状态 → 409 INVALID_TRANSITION + current_state。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "owner")
        body = await request.json()
        verdict = str(body.get("verdict", "")).upper()
        if verdict not in ("PASS", "FAIL"):
            raise _err(422, config.ERR_VALIDATION)
        evidence = body.get("evidence")
        if not evidence:
            raise _err(422, config.ERR_VALIDATION)  # review.verdict 须至少 1 条 Evidence
        with db.immediate(conn):
            row = _require_task_state(conn, task_id, "review", "rejected")
            parent = body.get("parent_message_id")
            verdict_mid = _insert_message(
                conn, agent["agent_id"], "owner", "review.verdict",
                {"task_id": task_id, "verdict": verdict,
                 "parent_message_id": parent, "cycle": row["cycle"]},
                task_id, f"verdict:{task_id}:{row['cycle']}:{_now()}",
            )
            stored = _store_evidence(conn, verdict_mid, agent, evidence)
            new_state = "rejected" if verdict == "FAIL" else "review"
            conn.execute(
                "UPDATE tasks SET latest_verdict_id = ?, state = ?, updated_at = ? WHERE id = ?",
                (verdict_mid, new_state, _now(), task_id),
            )
        return {"task_id": task_id, "verdict": verdict,
                "task_state": new_state, "message_id": verdict_mid,
                "latest_verdict_id": verdict_mid, "evidence": stored}
    finally:
        conn.close()


@app.post("/v0/tasks/{task_id}/decision")
async def tasks_decision(task_id: str, request: Request):
    """owner 终裁（c003 §3.2，仅 owner）：
    - approve：review→done。
    - reject：review→rejected。
    - reopen：rejected→draft，同事务 cycle+1 + system.event task.reopened。
    - 非法转移 409 INVALID_TRANSITION + current_state。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")
        body = await request.json()
        decision = body.get("decision")
        if decision not in ("approve", "reject", "reopen"):
            raise _err(422, config.ERR_VALIDATION)
        with db.immediate(conn):
            allowed = {"approve": ("review", "done"), "reject": ("review", "rejected"),
                       "reopen": ("rejected", "draft")}[decision]
            row = _require_task_state(conn, task_id, allowed[0])
            # W-007 A36/A37：本 cycle 已有 owner.decision → 409 不可逆；
            # 唯一豁免 = owner.reopen（cycle+1 改判路径，A37）
            if decision != "reopen":
                prior = conn.execute(
                    "SELECT id FROM messages WHERE correlation_id = ? AND type = 'owner.decision' "
                    "AND json_extract(payload_json, '$.cycle') = ? LIMIT 1",
                    (task_id, row["cycle"]),
                ).fetchall()
                if prior:
                    raise _err(409, config.ERR_INVALID_TRANSITION)
            cur = conn.execute(
                "UPDATE tasks SET state=?, cycle=?, updated_at=? WHERE id=? AND state=? "
                "RETURNING id, state, cycle",
                (allowed[1], row["cycle"] + 1 if decision == "reopen" else row["cycle"],
                 _now(), task_id, allowed[0]),
            ).fetchall()
            if not cur:
                raise _err(409, config.ERR_INVALID_TRANSITION)
            decision_mid = _insert_message(
                conn, agent["agent_id"], "owner", "owner.decision",
                {"task_id": task_id, "decision": decision,
                 "cycle": cur[0]["cycle"]},
                task_id, f"decision:{task_id}:{row['cycle']}:{_now()}",
            )
            if decision == "reopen":
                _sys_event(conn, "owner", "system.event",
                           {"event": "task.reopened", "task_id": task_id,
                            "cycle": cur[0]["cycle"]}, correlation_id=task_id)
        return {"task_id": task_id, "decision": decision,
                "state": cur[0]["state"], "cycle": cur[0]["cycle"],
                "message_id": decision_mid}
    finally:
        conn.close()


# ---------------------------------------------------------------- c010 辩证辩论（框架补齐一期）
_DEBATE_MOVES = ("thesis", "antithesis", "synthesis")
_DEBATE_TYPES = {m: f"debate.{m}" for m in _DEBATE_MOVES}


@app.post("/v0/tasks/{task_id}/debate")
async def tasks_debate(task_id: str, request: Request):
    """辩证辩论（c010 A46–A50）：不同 AI 就同一任务多轮交锋，中枢只传话留痕。

    铁律：不改 task 状态机（本端点禁 UPDATE tasks）、不调模型推理、不做外部出站。
    - move=thesis：无 parent；author=executor/architect。
    - move=antithesis：须引用同任务辩论消息且非自己发；author 与被引用方须不同 agent（A47）。
    - move=synthesis：须引用 antithesis；author=architect/owner（A48）。
    - client_msg_id 幂等（A50）：UNIQUE(sender_id, client_msg_id) 命中返回同一 message_id。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        body = await request.json()
        move = body.get("move")
        content = body.get("content")
        client_msg_id = body.get("client_msg_id")
        role = agent["role"]
        aid = agent["agent_id"]

        # A48 角色约束（先于其它校验，越权明确 403）
        if (move == "synthesis" and role not in ("architect", "owner")) or \
           (move in ("thesis", "antithesis") and role == "owner"):
            raise _err(403, config.ERR_FORBIDDEN_ROLE)
        if move not in _DEBATE_MOVES or not isinstance(content, str) or not content.strip() \
                or not client_msg_id:
            raise _err(422, config.ERR_VALIDATION)

        trow = None  # 幂等分支兜底
        parent_id = body.get("parent_message_id")
        parent_row = None
        if move in ("antithesis", "synthesis"):
            if not isinstance(parent_id, int) or parent_id <= 0:
                raise _err(422, config.ERR_VALIDATION)
            parent_row = conn.execute(
                "SELECT id, sender_id, type FROM messages "
                "WHERE id = ? AND correlation_id = ? AND type IN (?, ?, ?)",
                (parent_id, task_id, _DEBATE_TYPES["thesis"],
                 _DEBATE_TYPES["antithesis"], _DEBATE_TYPES["synthesis"]),
            ).fetchone()
            if not parent_row:
                raise _err(422, config.ERR_VALIDATION)
            # A46 synthesis 须引用 antithesis（引用 thesis 不够）
            if move == "synthesis" and parent_row["type"] != _DEBATE_TYPES["antithesis"]:
                raise _err(422, config.ERR_VALIDATION)
            # A47 不同 AI 交锋：antithesis 不得自驳
            if move == "antithesis" and parent_row["sender_id"] == aid:
                raise _err(422, config.ERR_VALIDATION)

        # 任务存在性（只读）；不在 review 也允许辩论——判据不约束状态，仅约束不改状态
        trow = conn.execute(
            "SELECT id, state, cycle FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if not trow:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)

        payload = {
            "task_id": task_id, "move": move, "content": content,
            "parent_message_id": parent_id,
        }
        refs = {"task_id": task_id, "move": move, "parent_message_id": parent_id}
        with db.immediate(conn):
            # recipient：thesis/antithesis 发给对立角色；synthesis 发给 owner
            if move == "thesis":
                recipient = "architect" if role == "executor" else "executor"
            elif move == "antithesis":
                recipient = "executor" if role == "architect" else "architect"
            else:
                recipient = "owner"
            mid = _insert_message(
                conn, aid, recipient, _DEBATE_TYPES[move], payload,
                task_id, client_msg_id, refs=refs,
            )
        return {"message_id": mid, "duplicate": False,
                "task_state": trow["state"], "move": move, "cycle": trow["cycle"]}
    except Exception as exc:
        # 幂等：UNIQUE(sender_id, client_msg_id) 命中 → 返回原消息（A50）
        if "UNIQUE constraint failed" in str(exc) and "client_msg_id" in str(exc):
            rows = conn.execute(
                "SELECT id, cycle FROM messages WHERE sender_id = ? AND client_msg_id = ?",
                (agent["agent_id"], body.get("client_msg_id")),
            ).fetchall()
            if rows:
                return {"message_id": rows[0]["id"], "duplicate": True,
                        "task_state": trow["state"] if trow else None,
                        "move": move, "cycle": rows[0]["cycle"]}
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------- c011 cognitive division
_COGNITIVE_MOVES = ("logic", "creative", "fusion")
_COGNITIVE_TYPES = {m: f"cognitive.{m}" for m in _COGNITIVE_MOVES}


@app.post("/v0/tasks/{task_id}/cognition")
async def tasks_cognition(task_id: str, request: Request):
    """认知分工（c011 A51–A55）：消息级正交认知画像 + 结构化融合，中枢只登记留痕。

    铁律：不改 task 状态机（禁 UPDATE tasks）、不调模型推理、不做外部出站、不持凭据。
    - move=logic/creative：声明 cognitive.style 须等于 move；author=executor/architect。
    - move=fusion：须引用 1 条 cognitive.logic + 1 条 cognitive.creative，两者 sender 不同（A52）；
      author=architect/owner（A53）；temperature_declared 仅审计不校验（裁定3）。
    - client_msg_id 幂等（复用底座 UNIQUE(sender_id, client_msg_id)）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        body = await request.json()
        move = body.get("move")
        content = body.get("content")
        cognitive = body.get("cognitive")
        client_msg_id = body.get("client_msg_id")
        role = agent["role"]
        aid = agent["agent_id"]

        # A53 角色约束（先于其它校验，越权明确 403）
        if (move == "fusion" and role not in ("architect", "owner")) or \
           (move in ("logic", "creative") and role == "owner"):
            raise _err(403, config.ERR_FORBIDDEN_ROLE)
        if move not in _COGNITIVE_MOVES or not isinstance(content, str) or not content.strip() \
                or not client_msg_id or not isinstance(cognitive, dict):
            raise _err(422, config.ERR_VALIDATION)

        style = cognitive.get("style")
        if style != move:
            raise _err(422, config.ERR_VALIDATION)

        refs_list = body.get("refs") or []
        if move == "fusion":
            # A52：须恰好 2 条引用，一条 logic + 一条 creative，且 sender 不同
            if not isinstance(refs_list, list) or len(refs_list) != 2 or \
                    not all(isinstance(x, int) and x > 0 for x in refs_list):
                raise _err(422, config.ERR_VALIDATION)
            placeholders = ",".join("?" for _ in refs_list)
            rows = conn.execute(
                f"SELECT id, sender_id, type FROM messages "
                f"WHERE id IN ({placeholders}) AND correlation_id = ? "
                f"AND type IN (?, ?)",
                (*refs_list, task_id, _COGNITIVE_TYPES["logic"], _COGNITIVE_TYPES["creative"]),
            ).fetchall()
            by_id = {r["id"]: r for r in rows}
            if len(by_id) != 2:
                raise _err(422, config.ERR_VALIDATION)
            r1, r2 = by_id[refs_list[0]], by_id[refs_list[1]]
            types = {r1["type"], r2["type"]}
            if types != {_COGNITIVE_TYPES["logic"], _COGNITIVE_TYPES["creative"]}:
                raise _err(422, config.ERR_VALIDATION)
            if r1["sender_id"] == r2["sender_id"]:
                raise _err(422, config.ERR_VALIDATION)

        # 任务存在性（只读）
        trow = conn.execute(
            "SELECT id, state, cycle FROM tasks WHERE id = ?", (task_id,)
        ).fetchall()
        if not trow:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        trow = trow[0]

        payload = {
            "task_id": task_id, "move": move, "content": content,
            "cognitive": cognitive,
        }
        refs_obj = {"task_id": task_id, "move": move}
        if move == "fusion":
            refs_obj["refs"] = list(refs_list)
            refs_obj["parent_message_id"] = refs_list[0]  # 兼容 timeline 串联视图
        with db.immediate(conn):
            if move == "fusion":
                recipient = "owner"
            else:
                recipient = "architect" if role == "executor" else "executor"
            mid = _insert_message(
                conn, aid, recipient, _COGNITIVE_TYPES[move], payload,
                task_id, client_msg_id, refs=refs_obj,
            )
        return {"message_id": mid, "duplicate": False,
                "task_state": trow["state"], "move": move, "mode": move, "cycle": trow["cycle"]}
    except Exception as exc:
        if "UNIQUE constraint failed" in str(exc) and "client_msg_id" in str(exc):
            rows = conn.execute(
                "SELECT id, cycle FROM messages WHERE sender_id = ? AND client_msg_id = ?",
                (agent["agent_id"], body.get("client_msg_id")),
            ).fetchall()
            if rows:
                return {"message_id": rows[0]["id"], "duplicate": True,
                        "task_state": None, "move": body.get("move"),
                        "mode": body.get("move"), "cycle": rows[0]["cycle"]}
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------- c013 同窗对话（A56–A60）
# 增量平行通道：不改 task 状态机、不派生 review/verdict、不调模型、不外部出站。
# 发言走 POST /chat/say（落库），推送走 GET /chat/stream（SSE），在线走 presence 心跳。

_CHAT_DEFAULT_CHANNEL = "main"


def _chat_channel(body: dict) -> str:
    ch = body.get("channel") or _CHAT_DEFAULT_CHANNEL
    if not isinstance(ch, str) or not ch.strip() or len(ch) > 64:
        raise _err(422, config.ERR_VALIDATION)
    return ch.strip()


@app.post("/v0/chat/say")
async def chat_say(request: Request):
    """同窗发言（c013 A56）：落 chat.utterance，correlation_id=room:<channel>，幂等。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        body = await request.json()
        text = body.get("text")
        client_msg_id = body.get("client_msg_id")
        if not isinstance(text, str) or not text.strip() or not client_msg_id \
                or not isinstance(client_msg_id, str):
            raise _err(422, config.ERR_VALIDATION)
        ch = _chat_channel(body)

        # 幂等：同 sender + client_msg_id 重放返回首次消息
        dup = conn.execute(
            "SELECT id FROM messages WHERE sender_id = ? AND client_msg_id = ?",
            (agent["agent_id"], client_msg_id),
        ).fetchone()
        if dup:
            return {"message_id": dup["id"], "duplicate": True,
                    "type": "chat.utterance", "channel": ch}

        mid = _insert_message(
            conn, agent["agent_id"], "*", "chat.utterance",
            {"text": text.strip(), "channel": ch},
            f"room:{ch}", client_msg_id,
            refs={"channel": ch, "room": f"room:{ch}"},
        )
        conn.commit()
        return {"message_id": mid, "duplicate": False,
                "type": "chat.utterance", "channel": ch}
    finally:
        conn.close()


@app.get("/v0/chat/history")
async def chat_history(request: Request, channel: str = _CHAT_DEFAULT_CHANNEL,
                       limit: int = 100, after: int = 0):
    """同窗历史发言（c013）：按 channel 拉取，after 为游标（id 大于）。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        limit = max(1, min(limit, 500))
        rows = conn.execute(
            "SELECT * FROM messages WHERE type = 'chat.utterance' "
            "AND correlation_id = ? AND id > ? ORDER BY id ASC LIMIT ?",
            (f"room:{channel}", after, limit),
        ).fetchall()
        return {"channel": channel, "messages": [_msg_obj(conn, r) for r in rows]}
    finally:
        conn.close()


@app.get("/v0/chat/stream")
async def chat_stream(request: Request, channel: str = _CHAT_DEFAULT_CHANNEL, after: int = -1):
    """SSE 实时推送（c013 A57）：发言后 ≤2s 送达；单次流最多 SSE_HOLD_S 秒防泄漏。

    after=-1（默认）：连接建立时取当前 MAX(id) 作游标（只推之后的增量）。
    after>=0：显式游标——前端先拉 history 拿最后 id 再挂流，消除两者间隙的丢消息竞态。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
    finally:
        conn.close()

    room = f"room:{channel}"

    async def gen():
        last_id = after
        if last_id < 0:
            # 隐式游标：连接建立时取当前 MAX(id)，只推之后的增量
            c0 = _conn()
            try:
                r0 = c0.execute(
                    "SELECT MAX(id) AS m FROM messages WHERE type='chat.utterance' AND correlation_id=?",
                    (room,),
                ).fetchone()
                last_id = r0["m"] or 0
            finally:
                c0.close()
        yield ": connected\n\n"
        deadline = asyncio.get_event_loop().time() + config.SSE_HOLD_S
        while asyncio.get_event_loop().time() < deadline:
            c = _conn()
            try:
                rows = c.execute(
                    "SELECT * FROM messages WHERE type='chat.utterance' "
                    "AND correlation_id=? AND id>? ORDER BY id ASC LIMIT 50",
                    (room, last_id),
                ).fetchall()
                for r in rows:
                    last_id = r["id"]
                    yield f"data: {json.dumps(_msg_obj(c, r), ensure_ascii=False)}\n\n"
            finally:
                c.close()
            await asyncio.sleep(0.2)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/v0/presence/beat")
async def presence_beat(request: Request):
    """在线心跳（c013 A58）：刷新 last_seen_at；TTL 判定在线。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        body = await request.json()
        ch = _chat_channel(body)
        conn.execute(
            "INSERT INTO presence (agent_id, role, channel, last_seen_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(agent_id) DO UPDATE SET role=excluded.role, channel=excluded.channel, "
            "last_seen_at=excluded.last_seen_at",
            (agent["agent_id"], agent["role"], ch, _now()),
        )
        conn.commit()
        return {"agent_id": agent["agent_id"], "channel": ch, "ok": True}
    finally:
        conn.close()


@app.get("/v0/presence")
async def presence_list(request: Request, channel: str = _CHAT_DEFAULT_CHANNEL):
    """查在线角色（c013 A58）：TTL 内有心跳者在线。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=config.PRESENCE_TTL_S)).isoformat()
        rows = conn.execute(
            "SELECT agent_id, role, channel, last_seen_at FROM presence "
            "WHERE channel=? AND last_seen_at >= ? ORDER BY role, agent_id",
            (channel, cutoff),
        ).fetchall()
        return {"channel": channel, "ttl_s": config.PRESENCE_TTL_S,
                "agents": [dict(r) for r in rows]}
    finally:
        conn.close()


# ---------------------------------------------------------------- W-002 artifacts
@app.post("/v0/artifacts")
async def artifacts_upload(request: Request):
    """上传工件（delta2 §4.2 解锁）。

    body：{label, sha256, content_b64? | content?}
    - 服务端实算 sha256 与 body 不符 → 422 EVIDENCE_HASH_MISMATCH。
    - 落盘 config.ARTIFACTS_DIR/<id> + artifacts 表（api-surface §5）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        body = await request.json()
        label = body.get("label")
        declared = (body.get("sha256") or "").lower().replace("sha256:", "")
        content_b64 = body.get("content_b64")
        content = body.get("content")
        if not label or not declared or (content_b64 is None) == (content is None):
            raise _err(422, config.ERR_VALIDATION)
        try:
            raw = (base64.b64decode(content_b64) if content_b64 is not None
                   else str(content).encode("utf-8"))
        except Exception:
            raise _err(422, config.ERR_VALIDATION)
        if len(raw) > config.ARTIFACTS_MAX_BYTES:
            raise HTTPException(status_code=413, detail={
                "error": {"code": "ARTIFACT_TOO_LARGE",
                          "max_bytes": config.ARTIFACTS_MAX_BYTES}})
        digest = hashlib.sha256(raw).hexdigest()
        if digest != declared:
            raise _err(422, config.ERR_EVIDENCE_HASH_MISMATCH)
        # W-007 A38：同 sha256 复用既有 artifact id，磁盘仅一份（并发下靠 UNIQUE 兜底）
        existing = conn.execute(
            "SELECT id, size, path FROM artifacts WHERE sha256 = ?", (digest,)
        ).fetchall()
        if existing:
            row = existing[0]
            return {"artifact_id": row["id"], "sha256": digest, "size": row["size"],
                    "content_ref": f"artifact:{row['id']}", "deduplicated": True}
        artifact_id = f"a-{uuid.uuid4().hex[:12]}"
        config.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
        path = config.ARTIFACTS_DIR / artifact_id
        path.write_bytes(raw)
        conn.execute(
            "INSERT INTO artifacts (id, sha256, path, size, produced_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (artifact_id, digest, str(path), len(raw), agent["agent_id"], _now()),
        )
        conn.commit()
        return {"artifact_id": artifact_id, "sha256": digest, "size": len(raw),
                "content_ref": f"artifact:{artifact_id}", "deduplicated": False}
    finally:
        conn.close()


@app.get("/v0/artifacts/{artifact_id}")
async def artifacts_get(artifact_id: str, request: Request):
    """读工件。produced_by 本人或 owner/architect → 200；executor 非本人 → 403 ARTIFACT_NOT_OWNED。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        rows = conn.execute(
            "SELECT id, sha256, path, size, produced_by, created_at "
            "FROM artifacts WHERE id = ?", (artifact_id,)
        ).fetchall()
        if not rows:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        row = rows[0]
        if (row["produced_by"] != agent["agent_id"]
                and agent["role"] not in ("owner", "architect")):
            raise _err(403, config.ERR_ARTIFACT_NOT_OWNED)
        try:
            raw = (Path(row["path"]).read_bytes()
                   if Path(row["path"]).exists() else b"")
        except Exception:
            raw = b""
        return {"artifact": dict(row),
                "content_b64": base64.b64encode(raw).decode("ascii")}
    finally:
        conn.close()


# ---------------------------------------------------------------- W-002 agents 查询 / revoke / DELETE task
@app.get("/v0/agents")
async def agents_list(request: Request):
    """owner-only 列表（审计字段；key_hash 明文/前缀含盐不回显完整 key）。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")
        rows = conn.execute(
            "SELECT agent_id, role, key_prefix, revoked_at, grace_until, created_at "
            "FROM agents ORDER BY created_at, agent_id"
        ).fetchall()
        return {"agents": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.get("/v0/agents/{agent_id}")
async def agents_get(agent_id: str, request: Request):
    """owner 查任意 / 本人自查；越权 403 掩码不泄露存在性。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        if agent["role"] != "owner" and agent["agent_id"] != agent_id:
            raise _err(403, config.ERR_FORBIDDEN_ROLE)
        rows = conn.execute(
            "SELECT agent_id, role, key_prefix, revoked_at, grace_until, created_at "
            "FROM agents WHERE agent_id = ?", (agent_id,)
        ).fetchall()
        if not rows:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        return {"agent": dict(rows[0])}
    finally:
        conn.close()


@app.post("/v0/agents/{agent_id}/revoke")
async def agents_revoke(agent_id: str, request: Request):
    """owner-only 吊销（c002 §2.5）：revoked_at=now，后续请求 401 KEY_REVOKED；
    同事务 system.event key.revoked。对已吊销/不存在 agent 幂等掩码 404。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")
        with db.immediate(conn):
            rows = conn.execute(
                "UPDATE agents SET revoked_at = ?, grace_until = NULL, prev_hash = NULL "
                "WHERE agent_id = ? AND revoked_at IS NULL RETURNING agent_id",
                (_now(), agent_id),
            ).fetchall()
            if not rows:
                raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
            _sys_event(conn, agent_id, "system.event",
                       {"event": "key.revoked", "by": agent["agent_id"]},
                       correlation_id="revoke")
        return {"agent_id": agent_id, "revoked": True}
    finally:
        conn.close()


@app.delete("/v0/tasks/{task_id}")
async def tasks_delete(task_id: str, request: Request):
    """owner-only 删除任务（delta2 §4.2 解锁）。硬删任务行；消息流保留审计。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "owner")
        with db.immediate(conn):
            rows = conn.execute(
                "DELETE FROM tasks WHERE id = ? RETURNING id", (task_id,)
            ).fetchall()
            if not rows:
                raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        return {"task_id": task_id, "deleted": True}
    finally:
        conn.close()


# ---------------------------------------------------------------- messages
@app.post("/v0/messages")
async def messages_send(request: Request):
    """发送。UNIQUE(sender_id, client_msg_id)：重复提交幂等返回同一条（delta2 P1-3）。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        body = await request.json()
        recipient = body.get("recipient_id")
        mtype = body.get("type")
        if mtype in ("review.request", "system.event"):
            # c003 §2.1：system 派生类型客户端手工发 → 422 FORBIDDEN_TYPE
            raise _err(422, config.ERR_FORBIDDEN_TYPE)
        client_msg_id = body.get("client_msg_id")
        if not recipient or not mtype or not client_msg_id:
            raise _err(422, config.ERR_VALIDATION)
        # v0：correlation_id 是线程键 ≡ task_id；refs.task_id 是消息归属（delta2 P2-1）
        correlation_id = body.get("correlation_id") or body.get("refs", {}).get("task_id")
        if not correlation_id:
            raise _err(422, config.ERR_VALIDATION)
        payload = body.get("payload", {})
        if not isinstance(payload, dict):
            raise _err(422, config.ERR_VALIDATION)
        refs = body.get("refs") if isinstance(body.get("refs"), dict) else None
        try:
            mid = _insert_message(
                conn, agent["agent_id"], recipient, mtype, payload,
                correlation_id, client_msg_id, refs=refs,
            )
            conn.commit()
            return {"message_id": mid, "duplicate": False}
        except Exception:
            conn.rollback()
            rows = conn.execute(
                "SELECT id FROM messages WHERE sender_id = ? AND client_msg_id = ?",
                (agent["agent_id"], client_msg_id),
            ).fetchall()
            if not rows:
                raise
            return {"message_id": rows[0]["id"], "duplicate": True}  # 幂等同一条
    finally:
        conn.close()


@app.get("/v0/messages")
async def messages_pull(request: Request, unread_only: bool = True,
                        after: int = 0, auto_ack: bool = False,
                        correlation_id: str | None = None,
                        limit: int = 100):
    """按 recipient 过滤的拉取，id 游标（delta2 §3.2）；correlation_id 线程过滤（c003 §4.3）。

    auto_ack=false（默认）：调用方必须按 message.id 去重（pull 不改变状态）；
    auto_ack=true：同一事务内对返回集批量置 acked（A25）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        limit = max(1, min(int(limit), 200))  # workbuddy-mcp-tools-v0 §4.3：上限 200
        where = "recipient_id = ?" + (" AND correlation_id = ?" if correlation_id else "")
        params = [agent["agent_id"]] + ([correlation_id] if correlation_id else [])
        if unread_only:
            where += " AND status = 'pending'"
        rows = conn.execute(
            f"SELECT * FROM messages WHERE {where} AND id > ? ORDER BY id ASC LIMIT ?",
            (*params, after, limit),
        ).fetchall()
        items = [_msg_obj(conn, r) for r in rows]
        if auto_ack:
            with db.immediate(conn):
                for it in items:
                    conn.execute(
                        "UPDATE messages SET status = 'acked', acked_at = ? "
                        "WHERE id = ? AND recipient_id = ? AND status = 'pending'",
                        (_now(), it["id"], agent["agent_id"]),
                    )
        return {"messages": items, "auto_acked": auto_ack,
                "next_cursor": items[-1]["id"] if items else after}
    finally:
        conn.close()


@app.get("/v0/messages/{message_id}")
async def messages_get(message_id: int, request: Request):
    """单条消息全量字段（C-009 §1.1 / A28）。sender/recipient 本人或 owner/architect 可读；
    executor 越权 404 掩码。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        rows = conn.execute(
            "SELECT * FROM messages WHERE id = ?", (message_id,)
        ).fetchall()
        if not rows:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        r = rows[0]
        if (agent["role"] == "executor"
                and agent["agent_id"] not in (r["sender_id"], r["recipient_id"])):
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        return {"message": _msg_obj(conn, r)}
    finally:
        conn.close()


@app.post("/v0/messages/{message_id}/ack")
async def messages_ack(message_id: int, request: Request):
    """仅 recipient 可 ack；pending→acked；幂等：已 acked 返回 200 与首次 acked_at（delta2 §3.1）。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        rows = conn.execute(
            "SELECT id, status, acked_at FROM messages WHERE id = ? AND recipient_id = ?",
            (message_id, agent["agent_id"]),
        ).fetchall()
        if not rows:
            raise _err(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
        row = rows[0]
        if row["status"] == "acked":
            return {"message_id": message_id, "status": "acked",
                    "acked_at": row["acked_at"], "duplicate": True}
        if row["status"] != "pending":
            raise _err(409, config.ERR_INVALID_TRANSITION)
        with db.immediate(conn):
            conn.execute(
                "UPDATE messages SET status = 'acked', acked_at = ? WHERE id = ?",
                (_now(), message_id),
            )
        return {"message_id": message_id, "status": "acked", "acked_at": _now(),
                "duplicate": False}
    finally:
        conn.close()
