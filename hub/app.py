# -*- coding: utf-8 -*-
"""W-001 门禁骨架 FastAPI 应用（白名单内：仅 delta2 §4.1 端点级白名单，超集即越界）。

判据落点：
- G1：register owner-only；无 Key → 401；非 owner → 403；body role → 422 ROLE_NOT_CLIENT_SETTABLE。
- delta2 §2.2/§2.3：grant-role 独立端点 + 同事务原子 + roleless 零权限（仅 /healthz、/v0/meta）。
- delta2 §2.4：rotate owner-only；grace 仅限 owner 自旋（5 分钟），非 owner 即时失效。
- delta2 §1.1/§1.2：claim 与 gate/report 均 BEGIN IMMEDIATE；release 服务端计算。
- delta2 §3：status 收敛 pending→acked→archived；pull 不改变状态；ack 幂等返回首次 acked_at。
- delta2 §5：claim 只转移状态，赋权在 assign；executor 读权限由 assignee 派生。
"""
import json

from fastapi import FastAPI, HTTPException, Request, Response

from hub import auth, config, db

app = FastAPI(title="BrainHub hub (W-001 gate skeleton)", version="0.2.0-w001")


def _now() -> str:
    return db.now_iso()


def _conn():
    return db.connect()


def _err(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code}})


def _sys_event(conn, recipient_id: str, event: str, detail: dict, correlation_id: str) -> None:
    """system.event 消息（delta2 §1.2 gate.opened / §2.2 role.granted / §1.1 claim）。"""
    conn.execute(
        "INSERT INTO messages (sender_id, recipient_id, type, payload, correlation_id, "
        "client_msg_id, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
        (
            "system", recipient_id, event,
            json.dumps(detail, ensure_ascii=False),
            correlation_id,
            f"{event}:{recipient_id}:{detail.get('task_id', detail.get('role', ''))}:"
            f"{_now()}",
            _now(),
        ),
    )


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
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        rows = conn.execute(
            "SELECT g1, g2, g3, g4, g5, release, reason FROM gate_state WHERE id = 1"
        ).fetchall()
        row = rows[0]
        return {"g1": row["g1"], "g2": row["g2"], "g3": row["g3"], "g4": row["g4"],
                "g5": row["g5"], "release": row["release"], "reason": row["reason"]}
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
    """详情（A12/A20 断言用）。executor 读权限由 assignee 派生（delta2 §5）。"""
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
        return {"task": dict(row)}
    finally:
        conn.close()


@app.post("/v0/tasks/{task_id}/result")
async def tasks_result(task_id: str, request: Request):
    """提交结果（A13 幂等）：仅被领取人可提交；running→review；重复提交幂等。"""
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "executor", "owner")
        body = await request.json()
        result = body.get("result", "")
        rows = conn.execute(
            "SELECT state, claimed_by FROM tasks WHERE id = ?", (task_id,)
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
            conn.execute(
                "INSERT INTO messages (sender_id, recipient_id, type, payload, "
                "correlation_id, client_msg_id, status, created_at) "
                "VALUES (?, ?, 'task.result', ?, ?, ?, 'pending', ?)",
                (
                    agent["agent_id"], "owner",
                    json.dumps({"task_id": task_id, "result": str(result)}, ensure_ascii=False),
                    task_id,  # correlation_id ≡ task_id（delta2 P2-1）
                    f"task.result:{task_id}:{agent['agent_id']}",
                    _now(),
                ),
            )
        return {"task_id": task_id, "state": "review", "duplicate": False}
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
        try:
            cur = conn.execute(
                "INSERT INTO messages (sender_id, recipient_id, type, payload, "
                "correlation_id, client_msg_id, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (
                    agent["agent_id"], recipient, mtype,
                    json.dumps(payload, ensure_ascii=False),
                    correlation_id, client_msg_id, _now(),
                ),
            )
            conn.commit()
            return {"message_id": cur.lastrowid, "duplicate": False}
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
                        after: int = 0, auto_ack: bool = False):
    """按 recipient 过滤的拉取，id 游标（delta2 §3.2）。

    auto_ack=false（默认）：调用方必须按 message.id 去重（pull 不改变状态）；
    auto_ack=true：同一事务内对返回集批量置 acked（A25）。
    """
    conn = _conn()
    try:
        agent = await auth.get_agent(request, conn)
        auth.require_role(agent, "architect", "executor", "owner")
        if unread_only:
            rows = conn.execute(
                "SELECT id, sender_id, type, payload, correlation_id, status, created_at "
                "FROM messages WHERE recipient_id = ? AND status = 'pending' AND id > ? "
                "ORDER BY id ASC LIMIT 100",
                (agent["agent_id"], after),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, sender_id, type, payload, correlation_id, status, created_at "
                "FROM messages WHERE recipient_id = ? AND id > ? ORDER BY id ASC LIMIT 100",
                (agent["agent_id"], after),
            ).fetchall()
        items = [
            {
                "id": r["id"], "sender_id": r["sender_id"], "type": r["type"],
                "payload": json.loads(r["payload"]), "correlation_id": r["correlation_id"],
                "status": r["status"], "created_at": r["created_at"],
            }
            for r in rows
        ]
        if auto_ack:
            with db.immediate(conn):
                for it in items:
                    conn.execute(
                        "UPDATE messages SET status = 'acked', acked_at = ? "
                        "WHERE id = ? AND recipient_id = ? AND status = 'pending'",
                        (_now(), it["id"], agent["agent_id"]),
                    )
        return {"messages": items, "auto_acked": auto_ack}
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
