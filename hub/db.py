# -*- coding: utf-8 -*-
"""W-001 SQLite 层（白名单内）：WAL + busy_timeout + BEGIN IMMEDIATE 事务。

判据来源：
- delta2 §1.1：BEGIN IMMEDIATE 内裸 SQL 读 gate_state.release，单条 UPDATE 状态守卫。
- c008 G3：PRAGMA journal_mode=wal、busy_timeout>0。
- delta2 §1.4：事务内读 gate 用裸 SQL，禁 ORM 会话缓存。
"""
import random
import sqlite3
import time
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
    latest_verdict_id INTEGER,   -- W-007 A35：同 task 同 cycle 最新 verdict（message id）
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
    sender_role    TEXT,            -- C-009 §1.1 #3（c003 §2 sender.role）
    recipient_id   TEXT,            -- C-009 §1.1 #6：可为 null
    recipient_role TEXT,            -- C-009 §1.1 #5
    type           TEXT NOT NULL,
    payload_json   TEXT NOT NULL DEFAULT '{}',
    refs_json      TEXT,            -- C-009 §1.1 #8：可为 null
    correlation_id TEXT NOT NULL,   -- v0：线程键 ≡ task_id；refs.task_id 为消息归属（delta2 P2-1）
    client_msg_id  TEXT NOT NULL,
    cycle          INTEGER NOT NULL DEFAULT 1,   -- C-009 §1.1 #14
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','acked','archived')),
    acked_at       TEXT,
    created_at     TEXT NOT NULL,
    UNIQUE (sender_id, client_msg_id)  -- delta2 P1-3：约束粒度 (sender_id, client_msg_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_recipient_status ON messages (recipient_id, status, id);
CREATE INDEX IF NOT EXISTS idx_messages_status_acked ON messages (status, acked_at);  -- C-009 §2.1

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

-- W-006（A30）：批量建任务幂等键 → 本批 task_id 列表（单事务写入）
CREATE TABLE IF NOT EXISTS batch_runs (
    idempotency_key TEXT PRIMARY KEY,
    task_ids        TEXT NOT NULL,       -- JSON 数组，按请求顺序
    agent_id        TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

-- c013（A58）同窗在线心跳：TTL 判定在线，channel 维度隔离
CREATE TABLE IF NOT EXISTS presence (
    agent_id     TEXT PRIMARY KEY,
    role         TEXT NOT NULL,
    channel      TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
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


# Windows WAL -shm 重建竞态根治（G6 A34 偶发 readonly，L-020/L-021 留痕）：
# WAL 模式下最后一个连接关闭会删除 -wal/-shm，下一个连接 BEGIN IMMEDIATE
# 撞重建窗口报 SQLITE_READONLY_CANTINIT（报 readonly 而非 busy，绕过 busy_timeout，
# 同连接重试无效——句柄指向已删除 inode）。持有一个常开连接即可让 -shm 永不删除。
# 幂等：重复调用复用同一锚定连接。调用方：生产 startup + G6 门禁（lifespan=off 需显式调）。
_WAL_ANCHOR: sqlite3.Connection | None = None


def pin_wal() -> sqlite3.Connection:
    """锚定一个常开连接，杜绝 WAL -shm 反复删除/重建导致的瞬时 readonly。"""
    global _WAL_ANCHOR
    if _WAL_ANCHOR is None:
        _WAL_ANCHOR = connect()
    return _WAL_ANCHOR


def _migrate_messages(conn: sqlite3.Connection) -> None:
    """旧库迁移到 C-009 §1.1 全量列（payload→payload_json、补 role/refs/cycle）。

    幂等：已迁移列跳过。payload_json 拷贝完成后尝试 DROP 旧 payload 列
    （sqlite ≥3.35 支持；失败则保留旧列，不阻塞）。
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
    if not cols:
        return
    need_payload_json = "payload" in cols and "payload_json" not in cols
    for ddl, col in (
        ("ALTER TABLE messages ADD COLUMN payload_json TEXT NOT NULL DEFAULT '{}'", "payload_json"),
        ("ALTER TABLE messages ADD COLUMN sender_role TEXT", "sender_role"),
        ("ALTER TABLE messages ADD COLUMN recipient_role TEXT", "recipient_role"),
        ("ALTER TABLE messages ADD COLUMN refs_json TEXT", "refs_json"),
        ("ALTER TABLE messages ADD COLUMN cycle INTEGER NOT NULL DEFAULT 1", "cycle"),
    ):
        if col not in cols:
            conn.execute(ddl)
    if need_payload_json:
        conn.execute("UPDATE messages SET payload_json = payload")
        try:
            conn.execute("ALTER TABLE messages DROP COLUMN payload")
        except Exception:
            pass  # 旧 sqlite 不支持 DROP COLUMN：保留旧列不阻塞（判据 A29 在新库上验证）


def _migrate_tasks(conn: sqlite3.Connection) -> None:
    """W-007：老库补 latest_verdict_id 列（A35 verdict 最新为准）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if "latest_verdict_id" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN latest_verdict_id INTEGER")


def init_db(db_path: str | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        _migrate_messages(conn)
        _migrate_tasks(conn)
        # gate 种子行：默认 release=0（未过门禁不许领取）
        conn.execute(
            "INSERT OR IGNORE INTO gate_state (id, release, reason, updated_at, updated_by) "
            "VALUES (1, 0, 'init: gates not reported', ?, 'system')",
            (now_iso(),),
        )
        conn.commit()
    finally:
        conn.close()


# Windows SQLite 并发写竞态：BEGIN IMMEDIATE 偶发 "attempt to write a readonly
# database"（报 readonly 而非 locked/busy，绕过 busy_timeout）。短退避 + 抖动重试
# 可消除；仅对瞬时写错误重试，业务错误照常抛出。
_IMMEDIATE_RETRIES = 6
_IMMEDIATE_BACKOFF_BASE_S = 0.002
_IMMEDIATE_BACKOFF_CAP_S = 0.02
_TRANSIENT_WRITE_TOKENS = ("readonly", "locked", "busy")


def _is_transient_write_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in _TRANSIENT_WRITE_TOKENS)


@contextmanager
def immediate(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE 事务上下文：串行化写路径，消除 TOCTOU（delta2 §1.1/§1.2）。

    BEGIN 阶段对 Windows 并发写瞬时 readonly/locked 做短退避重试（生产加固）；
    yield 内业务错误不重试，照常 rollback + raise。
    """
    last_exc = None
    for attempt in range(_IMMEDIATE_RETRIES):
        try:
            conn.execute("BEGIN IMMEDIATE")
            last_exc = None
            break
        except sqlite3.OperationalError as exc:
            if not _is_transient_write_error(exc):
                raise
            last_exc = exc
            if attempt < _IMMEDIATE_RETRIES - 1:
                delay = min(_IMMEDIATE_BACKOFF_BASE_S * (2 ** attempt), _IMMEDIATE_BACKOFF_CAP_S)
                time.sleep(delay + random.uniform(0, delay))
    if last_exc is not None:
        raise last_exc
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
