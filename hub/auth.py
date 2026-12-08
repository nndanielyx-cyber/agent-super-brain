# -*- coding: utf-8 -*-
"""W-001 鉴权层（白名单内）：双头校验 + role 判定 + roleless 零权限 + 错误码枚举。

判据来源：
- X-Agent-ID + X-Agent-Key 双头校验（c008 评审）。
- delta2 §2.3：roleless（role NULL）仅放行 /healthz 与 /v0/meta，其余 403 ROLE_NOT_GRANTED。
- delta2 §2.4：owner 自旋 rotate 宽限——宽限窗口内旧 key 仍有效，过期 401。
- c008 P1：403 响应带错误码枚举，不泄露资源存在性。
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request

from hub import config, db

HEADER_ID = "X-Agent-ID"
HEADER_KEY = "X-Agent-Key"


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def new_agent_key(prefix: str = "bh") -> tuple[str, str, str]:
    """生成 (raw_key, key_id, key_hash)。raw_key 仅此一次返回，禁入日志/禁入库存明文。

    key_prefix 审计前缀由调用点按 raw_key[:12] 自取（与 app.py/bootstrap.py 约定一致）。
    """
    raw = f"{prefix}_{secrets.token_hex(16)}"
    return raw, f"k{secrets.token_hex(4)}", hash_key(raw)


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code}})


def _within_grace(row, raw_key: str) -> bool:
    """owner 自旋宽限：prev_hash 匹配且仍在宽限窗口内。"""
    if not row["prev_hash"] or not row["grace_until"]:
        return False
    if not hmac.compare_digest(hash_key(raw_key), row["prev_hash"]):
        return False
    until = datetime.fromisoformat(row["grace_until"])
    return datetime.now(timezone.utc) < until


async def get_agent(request: Request, conn) -> dict:
    """解析双头并校验。失败：缺头/未知/不匹配/已吊销/宽限过期 → 401 UNAUTHORIZED。"""
    agent_id = request.headers.get(HEADER_ID)
    raw_key = request.headers.get(HEADER_KEY)
    if not agent_id or not raw_key:
        raise _error(401, config.ERR_UNAUTHORIZED)
    # fetchall 耗尽游标，防止读事务滞留锁死 WAL 快照（W-001 实测踩坑）
    rows = conn.execute(
        "SELECT agent_id, key_hash, prev_hash, role, revoked_at, grace_until "
        "FROM agents WHERE agent_id = ?",
        (agent_id,),
    ).fetchall()
    row = rows[0] if rows else None
    if row is None:
        raise _error(401, config.ERR_UNAUTHORIZED)
    ok_current = hmac.compare_digest(hash_key(raw_key), row["key_hash"])
    ok_grace = _within_grace(row, raw_key)
    if not (ok_current or ok_grace):
        raise _error(401, config.ERR_UNAUTHORIZED)
    if row["revoked_at"] is not None and not ok_grace:
        # c002 §2.5：revoke 后旧 key → 401 KEY_REVOKED（可排障、不泄露其余信息）
        raise _error(401, config.ERR_KEY_REVOKED)
    return {"agent_id": row["agent_id"], "role": row["role"]}


def require_role(agent: dict, *roles: str) -> None:
    """roleless 一律 403 ROLE_NOT_GRANTED（delta2 §2.3）；角色不在允许集 → 403 FORBIDDEN_ROLE。"""
    role = agent.get("role")
    if role is None:
        raise _error(403, config.ERR_ROLE_NOT_GRANTED)
    if role not in roles:
        raise _error(403, config.ERR_FORBIDDEN_ROLE)


def issue_and_revoke(conn, aid: str, role: str | None, grace: bool = False) -> dict:
    """grant-role/rotate 同事务原子（delta2 §2.2）：新 key 签发 + 旧 key 失效 + 角色更新。

    grace=True 仅限 owner 自旋（delta2 §2.4）：旧哈希存 prev_hash，宽限期内仍可验证。
    调用方须已处于 immediate 事务；任一步失败由 immediate 整体 ROLLBACK（旧 key 仍有效）。
    """
    rows = conn.execute(
        "SELECT key_hash FROM agents WHERE agent_id = ?", (aid,)
    ).fetchall()
    if not rows:
        raise _error(404, config.ERR_FORBIDDEN_NOT_FOUND_MASKED)
    old_hash = rows[0]["key_hash"]
    raw_key, key_id, key_hash = new_agent_key(prefix="bh")
    grace_until = (
        (datetime.now(timezone.utc) + timedelta(seconds=config.OWNER_ROTATE_GRACE_S))
        .isoformat() if grace else None
    )
    conn.execute(
        "UPDATE agents SET key_hash = ?, prev_hash = ?, key_id = ?, key_prefix = ?, "
        "revoked_at = NULL, grace_until = ?, role = COALESCE(?, role) WHERE agent_id = ?",
        (key_hash, old_hash if grace else None, key_id, raw_key[:12], grace_until, role, aid),
    )
    if not grace:
        # 非 owner 自旋：旧 key 即时失效（delta2 §2.4）
        conn.execute(
            "UPDATE agents SET revoked_at = ? WHERE agent_id = ? AND key_hash = ?",
            (db.now_iso(), aid, old_hash),
        )
    return {"raw_key": raw_key, "key_id": key_id}
