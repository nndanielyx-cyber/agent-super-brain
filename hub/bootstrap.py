# -*- coding: utf-8 -*-
"""W-001 首启引导（白名单内）：owner 引导密钥生成并打印，仅此一次。

判据来源（c008 P0-① / delta2）：
- 注册必须 owner Key 调用；owner 引导密钥由首次启动脚本生成并打印，不入 API。
- 新 key 仅响应体出现一次，禁入日志、禁入库明文（只存 hash + prefix）。
"""
from datetime import datetime, timezone

from hub import auth, db


def bootstrap(db_path: str | None = None) -> str:
    """初始化数据库；agents 空表时创建 owner 并打印引导密钥。

    返回 raw owner key（仅调用方持有）；库内只存 SHA-256 哈希 + 前缀。
    """
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT agent_id FROM agents WHERE agent_id = 'owner'"
        ).fetchall()
        if rows:
            return ""  # 已引导过：不重复生成、不重打印
        raw_key, key_id, key_hash = auth.new_agent_key(prefix="bh_owner")
        conn.execute(
            "INSERT INTO agents (agent_id, key_id, key_prefix, key_hash, role, created_at) "
            "VALUES ('owner', ?, ?, ?, 'owner', ?)",
            (key_id, raw_key[:12], key_hash,
             datetime.now(timezone.utc).isoformat(timespec="milliseconds")),
        )
        conn.commit()
    finally:
        conn.close()
    # 唯一一次明文出现：stdout 引导打印。任何日志框架不得记录该值。
    print(f"[brainhub-bootstrap] BRAINHUB_OWNER_KEY={raw_key} (store it now; never shown again)")
    return raw_key
