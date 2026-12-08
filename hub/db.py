# -*- coding: utf-8 -*-
"""W-001 SQLite 层（白名单内）：WAL + busy_timeout + BEGIN IMMEDIATE 事务。

判据来源：
- delta2 §1.1：BEGIN IMMEDIATE 内裸 SQL 读 gate_state.release，单条 UPDATE 状态守卫。
- c008 G3：PRAGMA journal_mode=wal、busy_timeout>0。
- delta2 §1.4：事务内读 gate 用裸 SQL，禁 ORM 会话缓存。
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from hub import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id    TEXT PRIMARY KEY,
    key_id      TEXT NOT NULL,
    key_prefix  TEXT NOT NULL,      -- 审计用前缀，禁存明文
    key_hash    TEXT NOT NULL,      -- 仅 SHA-256
    prev_hash   TEXT,               -- owner 自旋 rotate 的旧 key 哈希（宽限窗口内有效）
    role        TEXT,               -- NULL = roleless（默认零权限，delta2 §2.3）
    revoked_at  TEXT,
    grace_until TEXT,               -- 仅 owner 自旋 rotate：旧 key 宽限截止
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '',
    state      TEXT NOT NULL DEFAULT 'draft'
               CHECK (state IN ('draft','assigned','running','review','done','cancelled','rejected')),
    assignee   TEXT,               -- 赋权发生在 assign；claim 只转移状态（delta2 §5）
    claimed_by TEXT,
    cycle      INTEGER NOT NULL DEFAULT 1,
    result     TEXT,
    updated_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gate_state (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    g1 TEXT, g2 TEXT, g3 TEXT, g4 TEXT, g5 TEXT,   -- PASS/FAIL（delta2 §1.2 单行表）
    release    INTEGER NOT NULL DEFAULT 0,          -- 服务端计算，不接受客户端写
    release_at TEXT,
    reason     TEXT,
    updated_at TEXT,
    updated_by TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id      TEXT NOT NULL,
    recipient_id   TEXT NOT NULL,
    type           TEXT NOT NULL,
    payload        TEXT NOT NULL DEFAULT '{}',
    correlation_id TEXT NOT NULL,   -- v0：线程键 ≡ task_id；refs.task_id 为消息归属（delta2 P2-1）
    client_msg_id  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','acked','archived')),
    acked_at       TEXT,
    created_at     TEXT NOT NULL,
    UNIQUE (sender_id, client_msg_id)  -- delta2 P1-3：约束粒度 (sender_id, client_msg_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_recipient_status ON messages (recipient_id, status, id);

-- W-002（delta2 §4.2 解锁）：证据与工件（api-surface §5 表结构）
CREATE TABLE IF NOT EXISTS artifacts (
    id          TEXT PRIMARY KEY,        -- a-<uuid>
    sha256      TEXT NOT NULL,
    path        TEXT NOT NULL,
    size        INTEGER NOT NULL DEFAULT 0,
    produced_by TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id   INTEGER NOT NULL,       -- 挂靠消息（FK messages.id）
    kind         TEXT NOT NULL,          -- diff/log/test_report/file/url/screenshot
    label        TEXT NOT NULL,
    content_ref  TEXT,                   -- artifact:<id> 或外部路径/URL
    inline       TEXT,
    hash         TEXT,                   -- sha256:...
    verified     INTEGER NOT NULL DEFAULT 0,   -- 服务端写入，客户端不可传（delta1 §3）
    verification TEXT NOT NULL DEFAULT 'unverified',  -- inline/artifact/unverified
    produced_by  TEXT,
    produced_at  TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(db_path: str | None = None) -> sqlite3.Connection:
    """新建连接并设置并发 PRAGMA（每连接生效，故在连接时执行）。"""
    conn = sqlite3.connect(db_path or config.DB_PATH, timeout=config.SQLITE_TIMEOUT_S)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(f"PRAGMA busy_timeout={config.SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        # gate 种子行：默认 release=0（未过门禁不许领取）
        conn.execute(
            "INSERT OR IGNORE INTO gate_state (id, release, reason, updated_at, updated_by) "
            "VALUES (1, 0, 'init: gates not reported', ?, 'system')",
            (now_iso(),),
        )
        conn.commit()
    finally:
        conn.close()


@contextmanager
def immediate(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE 事务上下文：串行化写路径，消除 TOCTOU（delta2 §1.1/§1.2）。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def read_gate_release(conn: sqlite3.Connection) -> int:
    """事务内裸 SQL 读 gate release（禁 ORM 会话缓存，delta2 §1.4）。

    必须用 fetchall 耗尽游标：fetchone 半途而废会让 sqlite 读事务滞留，
    连接锁死在旧 WAL 快照上（W-001 实测踩坑：并发领取方读到陈旧任务池）。
    """
    rows = conn.execute("SELECT release FROM gate_state WHERE id = 1").fetchall()
    return rows[0]["release"] if rows else 0
