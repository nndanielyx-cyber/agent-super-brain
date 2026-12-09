#!/usr/bin/env python3
"""S3 Outbox 异步投递参考实现（非生产代码）。

设计稿 4.5：Outbox 与权威事件同事务写入；异步 Worker 投递到 ima；
投递失败保留 PENDING 待重试；重试不重新生成业务事件（以 event_id 幂等）。

本 Worker 用 m2_admin 连接演示状态流转（应用层 app 角色无 outbox 表 DML 权限），
仅更新 status/delivered_at，不改 payload、不增删事件。ima 投递为本地 mock（不连生产）。
"""
import os
import subprocess

PSQL = "/opt/homebrew/opt/postgresql@17/bin/psql"
HOST, PORT, ROLE = "127.0.0.1", "5437", "m2_admin"
DB = os.environ.get("S3_DB", "m2s3")


def _sql(sql, role=ROLE):
    p = subprocess.run(
        [PSQL, "-h", HOST, "-p", PORT, "-U", role, "-d", DB,
         "-v", "ON_ERROR_STOP=1", "-tAc", sql],
        capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def pending():
    """列出待投递 Outbox（按 event_id 幂等键）。"""
    return _sql("SELECT event_id||'|'||task_id FROM m2.transactional_outbox "
                "WHERE status='PENDING' ORDER BY outbox_id")


def deliver_once(event_id):
    """幂等投递：仅把 PENDING -> DELIVERED；重复调用不改状态、不新增事件。"""
    return _sql("UPDATE m2.transactional_outbox SET status='DELIVERED', "
                "delivered_at=now() WHERE event_id='%s' AND status='PENDING' "
                "RETURNING event_id" % event_id)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "deliver":
        rc, out = deliver_once(sys.argv[2])
        print("DELIVER_RC=%s DELIVERED=%s" % (rc, out or "none"))
    else:
        rc, out = pending()
        print("PENDING_RC=%s" % rc)
        for line in out.splitlines():
            if line:
                print("PENDING=" + line)
