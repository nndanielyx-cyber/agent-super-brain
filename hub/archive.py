# -*- coding: utf-8 -*-
"""C-009 §2：archived 90 天定时归档（进程内 asyncio，不依赖 OS 定时器）。

- BRAINHUB_ARCHIVE_DAYS（默认 90；0=禁用）——每轮循环重读（门禁可切换）；
- BRAINHUB_ARCHIVE_TEST_SECONDS（仅测试）：非 0 时以秒为阈值，覆盖 DAYS；
- 判定：status='acked' AND acked_at < now - 阈值 → 'archived'；
- 幂等：WHERE status='acked'，已 archived 不再变；
- 批量 ≤1000 行 BEGIN IMMEDIATE，防长事务（busy_timeout 兜底，不与 claim 争锁）；
- 每批 stderr 一行：[BrainHub] archived N messages；
- 索引 (status, acked_at) 见 db.SCHEMA。
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from hub import db

INTERVAL_S = 3600  # 每 1 小时检查一次（C-009 §2.1）
BATCH = 1000       # 单批上限，防长事务

_task: asyncio.Task | None = None


def _threshold_and_interval() -> tuple[float, float]:
    """每轮重读环境变量：返回 (阈值秒, 检查间隔秒)。"""
    test_s = (os.environ.get("BRAINHUB_ARCHIVE_TEST_SECONDS") or "").strip()
    if test_s:
        try:
            t = float(test_s)
        except ValueError:
            t = 0.0
        if t > 0:
            return t, max(t, 0.5)
    days = int(os.environ.get("BRAINHUB_ARCHIVE_DAYS", "90"))
    return days * 86400.0, float(INTERVAL_S)


def run_once(threshold_s: float | None = None) -> int:
    """单轮归档（可独立调用做幂等断言 A33）。返回归档行数；禁用（阈值 0）返回 0。"""
    if threshold_s is None:
        threshold_s, _ = _threshold_and_interval()
    if threshold_s <= 0:
        return 0  # DAYS=0：禁用归档（A31）
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=threshold_s)).isoformat(
        timespec="milliseconds")
    conn = db.connect()
    try:
        total = 0
        while True:
            with db.immediate(conn):
                cur = conn.execute(
                    "UPDATE messages SET status = 'archived' "
                    "WHERE id IN (SELECT id FROM messages WHERE status = 'acked' "
                    "AND acked_at IS NOT NULL AND acked_at < ? LIMIT ?)",
                    (cutoff, BATCH),
                )
                n = cur.rowcount
            total += n
            if n < BATCH:
                break
        if total:
            print(f"[BrainHub] archived {total} messages", file=sys.stderr)
        return total
    finally:
        conn.close()


def _review_timeout_threshold() -> float:
    """W-007 A42：review 超时阈值秒；BRAINHUB_REVIEW_TIMEOUT_HOURS 默认 72。
    测试钩子 BRAINHUB_REVIEW_TIMEOUT_TEST_SECONDS 覆盖（0 = 禁用）。
    """
    test_s = (os.environ.get("BRAINHUB_REVIEW_TIMEOUT_TEST_SECONDS") or "").strip()
    if test_s:
        try:
            t = float(test_s)
        except ValueError:
            t = 0.0
        return t if t > 0 else 0.0
    hours = float(os.environ.get("BRAINHUB_REVIEW_TIMEOUT_HOURS", "72"))
    return hours * 3600.0


def review_timeout_step() -> int:
    """W-007 A42：review 状态超阈值 → 写 system.event(review.timeout) 给 architect + owner。
    任务状态不变。幂等键 review.timeout:{task}:{cycle};{recipient}（同轮同人只发一次）。
    返回写入事件数。复用 archived 的 asyncio 循环，不新起后台任务。
    """
    threshold = _review_timeout_threshold()
    if threshold <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=threshold)).isoformat(
        timespec="milliseconds")
    conn = db.connect()
    sent = 0
    try:
        rows = conn.execute(
            "SELECT id, cycle, updated_at FROM tasks "
            "WHERE state = 'review' AND updated_at IS NOT NULL AND updated_at < ?",
            (cutoff,),
        ).fetchall()
        for t in rows:
            for recipient in ("architect", "owner"):
                cmid = f"review.timeout:{t['id']}:{t['cycle']}:{recipient}"
                with db.immediate(conn):
                    dup = conn.execute(
                        "SELECT id FROM messages WHERE sender_id = 'system' AND client_msg_id = ?",
                        (cmid,),
                    ).fetchall()
                    if dup:
                        continue
                    payload = {"event": "review.timeout", "task_id": t["id"],
                               "cycle": t["cycle"], "recipient": recipient}
                    conn.execute(
                        "INSERT INTO messages (sender_id, sender_role, recipient_id, "
                        "recipient_role, type, payload_json, refs_json, correlation_id, "
                        "client_msg_id, cycle, status, created_at) "
                        "VALUES ('system','system',?,?,?,?,?,?,?,?,'pending',?)",
                        (recipient, recipient, "system.event",
                         json.dumps(payload, ensure_ascii=False),
                         json.dumps({"task_id": t["id"]}, ensure_ascii=False),
                         t["id"], cmid, t["cycle"], db.now_iso()),
                    )
                sent += 1
        if sent:
            print(f"[BrainHub] review.timeout events: {sent}", file=sys.stderr)
        return sent
    finally:
        conn.close()


def loop_step() -> float:
    """执行一轮判定，返回下次检查间隔秒（asyncio 循环与测试钩子共用）。"""
    threshold, interval = _threshold_and_interval()
    if threshold > 0:
        run_once(threshold)
    review_timeout_step()
    return interval


async def _loop() -> None:
    while True:
        interval = await asyncio.to_thread(loop_step)
        await asyncio.sleep(interval)


def start() -> None:
    """幂等启动后台循环（须在运行中的事件循环内调用，FastAPI startup）。"""
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_loop())


def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        _task = None
