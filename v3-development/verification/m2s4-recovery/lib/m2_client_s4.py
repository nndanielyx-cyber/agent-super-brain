#!/usr/bin/env python3
"""S3 持久化实现 —— 应用层统一事务写入参考实现（非生产代码）。

按冻结契约 M2_INTERFACE_CONTRACT 第五章/第九章 + 设计稿 M2_DESIGN 4.3-4.7：
- 关键写入只能经由 m2 受控事务函数（create_task_tx / write_task_event），
  应用层不持有业务表的直接 DML 权限（S2 权限基线）。
- 本模块用 Python 标准库 subprocess 封装 psql（环境无 psycopg 驱动，不联网装包），
  以 m2_app2 角色执行，展示调用方视角的幂等恢复 / 并发冲突 / Outbox 语义。

本模块不改变任何数据库对象，不执行 DDL/DML 直写；只 SELECT 与调用受控函数。
"""
import json
import os
import subprocess

PSQL = "/opt/homebrew/opt/postgresql@17/bin/psql"
HOST = "127.0.0.1"
PORT = os.environ.get("S4_PG_PORT", "5438")
ROLE = "m2_app2"
DB = os.environ.get("S4_DB", "m2s4")


def _run(sql: str, role: str = ROLE, db: str = DB):
    """执行 SQL，返回 (rc, stdout)。role 默认 app；不打印密码。"""
    cmd = [PSQL, "-h", HOST, "-p", PORT, "-U", role, "-d", db,
           "-v", "ON_ERROR_STOP=1", "-tAc", sql]
    env = os.environ.copy()
    p = subprocess.run(cmd, capture_output=True, text=True, env=env)
    out = p.stdout.strip()
    if not out and p.stderr.strip():
        out = p.stderr.strip()  # 错误路径（如 TASK_SEQUENCE_CONFLICT）需可被 caller 断言
    return p.returncode, out


def create_task(task_id, title, actor, idem_key, fingerprint):
    """创建任务：调用 create_task_tx，返回解析后的 jsonb。"""
    sql = ("SELECT m2.create_task_tx('%s','%s','%s','%s','%s')"
           % (task_id, title, actor, idem_key, fingerprint))
    rc, out = _run(sql)
    return rc, _parse(out)


def write_event(interface, task_id, actor, idem_key, fingerprint,
                event_type, prev, new, expected_seq):
    """统一事务写入：调用 write_task_event，事件/投影/幂等/Outbox 同事务。"""
    prev_sql = "NULL::jsonb" if prev in (None, "NULL", "null") else "'%s'::jsonb" % prev
    sql = ("SELECT m2.write_task_event('%s','%s','%s','%s','%s','%s',%s,'%s',%s)"
           % (interface, task_id, actor, idem_key, fingerprint, event_type,
              prev_sql, new, expected_seq))
    rc, out = _run(sql)
    return rc, _parse(out)


def recover_by_key(scope, interface, task_id, actor, idem_key):
    """幂等恢复核对（演示性直读）：以 m2_app2 直读幂等表，按 S2 最小权限应被拒绝；
    生产恢复路径只能走 write_task_event 的同键重放（见 create_task/write_event）。"""
    tid = "NULL" if task_id in (None, "NULL", "null") else "'%s'" % task_id
    sql = ("SELECT response_snapshot FROM m2.idempotency_record "
           "WHERE scope='%s' AND interface_name='%s' AND task_id=%s "
           "AND actor_id='%s' AND idempotency_key='%s'"
           % (scope, interface, tid, actor, idem_key))
    return _run(sql)


def _parse(out):
    if not out:
        return {"_empty": True}
    try:
        return json.loads(out)
    except Exception:
        return {"_raw": out}


if __name__ == "__main__":
    """CLI 入口：把参考实现的方法暴露为子进程可调用的命令。"""
    import sys
    args = sys.argv[1:]
    if not args:
        print(json.dumps({"error": "no command"}))
        sys.exit(2)
    cmd = args[0]
    try:
        if cmd == "create_task":
            rc, obj = create_task(*args[1:6])
        elif cmd == "write_event":
            # interface, task_id, actor, idem_key, fingerprint, event_type, prev, new, expected_seq
            if len(args) != 10:
                raise ValueError("write_event expects 9 args, got %d" % (len(args) - 1))
            rc, obj = write_event(args[1], args[2], args[3], args[4], args[5],
                                  args[6], args[7], args[8], int(args[9]))
        elif cmd == "recover_by_key":
            rc, out = recover_by_key(*args[1:6])
            print(out)
            sys.exit(rc)
        else:
            print(json.dumps({"error": "unknown command", "cmd": cmd}))
            sys.exit(2)
    except Exception as exc:
        print(json.dumps({"error": "client_exception", "detail": str(exc)}))
        sys.exit(3)
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(0 if rc == 0 else 1)
