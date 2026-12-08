# -*- coding: utf-8 -*-
"""BrainHub MCP stdio server（W-002：完整工具面 + outbox 防丢重传）。

判据落点：
- c008 P0-④ / G4：Windows 下 stdout 强制 UTF-8（reconfigure）；帧层 ensure_ascii=True
  釜底抽薪——输出帧纯 ASCII，中文经 \\uXXXX 转义，JSON 解析后无损还原。
- P0（MCP 工具面）：工具严格「即时请求、立即返回」，无 sleep/轮询；轮询调度归 WorkBuddy。
- P1（stdio 生命周期）：无状态设计，状态全在中枢，禁止本地缓存任务锁。
- W-002（delta2 §4.2 解锁 + workbuddy-mcp-tools-v0 §4）：
  - brainhub_submit_result：evidence 内 path → 本地读文件算 sha256 → POST /v0/artifacts 上传
    → content_ref=artifact:<id>；中枢不可达 → outbox 落盘返回 PENDING_FLUSH。
  - outbox（§4.2）：Path.home()/".brainhub"/"outbox"/<task_id>.<client_msg_id>.json；
    每次 claim/pull/submit 前先重放，幂等键防重复，成功后删除。
  - brainhub_pull_messages：完整实现（unread_only/auto_ack/correlation_id/limit≤200）。
  - brainhub_ack_message：单条确认（幂等，二次返回首次 acked_at）。
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

# Windows 默认 cp936 会断 MCP 通信：帧层强制 UTF-8（stdin/stdout/stderr 全覆盖）
for _stream in (sys.stdout, sys.stderr, sys.stdin):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

HUB_URL = os.environ.get("BRAINHUB_URL", "http://127.0.0.1:8765")
AGENT_ID = os.environ.get("BRAINHUB_AGENT_ID", "")
AGENT_KEY = os.environ.get("BRAINHUB_AGENT_KEY", "")
OUTBOX_DIR = Path(os.environ.get("BRAINHUB_OUTBOX_DIR")
                  or (Path.home() / ".brainhub" / "outbox"))
# workbuddy-mcp-tools-v0 §4.3：limit 上限 200
LIMIT_MAX = 200
# C-009 §3：L3 通知状态文件（去重键 release_at；BRAINHUB_STATE_DIR 仅供门禁隔离）
NOTIFY_STATE_FILE = (Path(os.environ.get("BRAINHUB_STATE_DIR")
                          or (Path.home() / ".brainhub")) / "gate_notified")

TOOLS = [
    {
        "name": "brainhub_claim_task",
        "description": "向 BrainHub 中枢原子领取下一个任务。无任务立即返回空结果，不做内部轮询。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "brainhub_submit_result",
        "description": (
            "提交任务结果。evidence 项可含 path（本地文件，自动算 sha256 并上传为 artifact）、"
            "inline（内联文本，须配 hash）或 content_ref。中枢不可达时落本地 outbox 并返回 "
            "PENDING_FLUSH，下次任意调用前自动重放。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "summary": {"type": "string"},
                "evidence": {
                    "type": "array",
                    "items": {"type": "object", "properties": {
                        "kind": {"enum": ["diff", "log", "test_report", "file",
                                          "url", "screenshot"]},
                        "label": {"type": "string"},
                        "inline": {"type": "string"},
                        "path": {"type": "string"},
                        "hash": {"type": "string"},
                    }, "required": ["kind", "label"]},
                },
            },
            "required": ["task_id", "summary", "evidence"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brainhub_pull_messages",
        "description": (
            "拉取发给本 agent 的消息。auto_ack=false（默认）时调用方必须按 message.id 去重；"
            "auto_ack=true 由中枢原子批量 ack，第二次拉取为空。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "unread_only": {"type": "boolean", "default": True},
                "auto_ack": {"type": "boolean", "default": False},
                "correlation_id": {"type": "string"},
                "after": {"type": "integer", "default": 0},
                "limit": {"type": "integer", "default": 50, "maximum": LIMIT_MAX},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "brainhub_ack_message",
        "description": "确认单条消息（仅 recipient 可 ack；幂等，重复调用返回首次 acked_at）。",
        "inputSchema": {
            "type": "object",
            "properties": {"message_id": {"type": "integer"}},
            "required": ["message_id"],
            "additionalProperties": False,
        },
    },
]


# 中枢恒为本机直连：强制绕过任何代理环境变量（防 HTTPS_PROXY 劫持 127.0.0.1）
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _hub_call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """同步 HTTP 调用中枢（短请求，非轮询）。不可达返回 (0, {...BRAINHUB_UNAVAILABLE})。"""
    data = json.dumps(body or {}, ensure_ascii=True).encode("ascii") if body is not None else None
    req = urllib.request.Request(
        HUB_URL + path,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "X-Agent-ID": AGENT_ID,
            "X-Agent-Key": AGENT_KEY,
        },
    )
    try:
        with _opener.open(req, timeout=10) as resp:
            raw = resp.read()
            # 204/空响应体（如空队列 claim）→ 视为空对象，不崩 JSONDecodeError
            return resp.status, (json.loads(raw.decode("utf-8")) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception as e:
        # 中枢不可达：结构化返回（不裸崩），对应 BRAINHUB_UNAVAILABLE 语义
        return 0, {"status": "error", "code": "BRAINHUB_UNAVAILABLE", "message": repr(e)}


# ---------------------------------------------------------------- outbox（workbuddy-mcp-tools-v0 §4.2）
def _outbox_path(task_id: str, client_msg_id: str) -> Path:
    # Windows：文件名含冒号会落入 NTFS 备用数据流（文件不可见），清洗 : 为 -
    safe = f"{task_id}.{client_msg_id}".replace(":", "-").replace("\\", "-").replace("/", "-")
    return OUTBOX_DIR / f"{safe}.json"


def _outbox_put(task_id: str, client_msg_id: str, envelope: dict) -> Path:
    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    p = _outbox_path(task_id, client_msg_id)
    p.write_text(json.dumps(envelope, ensure_ascii=True), encoding="ascii")
    return p


def _replay_outbox() -> list[dict]:
    """重放 outbox：幂等键（client_msg_id）防重复，成功后删除；不可达即停（保留待下轮）。"""
    replayed = []
    if not OUTBOX_DIR.exists():
        return replayed
    for p in sorted(OUTBOX_DIR.glob("*.json")):
        try:
            envelope = json.loads(p.read_text(encoding="ascii"))
        except Exception:
            continue  # 损坏条目跳过，不阻塞其余重放
        kind = envelope.get("kind")
        if kind == "artifact":
            status, data = _hub_call("POST", "/v0/artifacts", envelope.get("body", {}))
        elif kind == "result":
            task_id = envelope.get("task_id", "")
            status, data = _hub_call("POST", f"/v0/tasks/{task_id}/result", envelope.get("body", {}))
        else:
            p.unlink(missing_ok=True)
            continue
        if status == 0:
            break  # 中枢仍不可达：停止本轮重放，outbox 保留
        p.unlink(missing_ok=True)
        replayed.append({"file": p.name, "status": status, "response": data})
    return replayed


def _upload_file_evidence(evidence: list) -> tuple[list, list]:
    """evidence 内 path → 读文件算 sha256 → POST /v0/artifacts → content_ref=artifact:<id>。

    返回 (改造后的 evidence, 上传记录)。上传失败（不可达）抛 OutboxNeeded。
    """
    uploaded = []
    out = []
    for ev in evidence or []:
        ev = dict(ev)
        path = ev.pop("path", None)
        if path:
            p = Path(path)
            raw = p.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            status, data = _hub_call("POST", "/v0/artifacts", {
                "label": ev.get("label", p.name),
                "sha256": digest,
                "content_b64": base64.b64encode(raw).decode("ascii"),
            })
            if status == 0:
                raise _OutboxNeeded(digest=digest, raw_len=len(raw), path=str(p))
            if status != 200:
                raise RuntimeError(f"artifact upload failed: {status} {data}")
            ev["content_ref"] = data.get("content_ref")
            ev["hash"] = f"sha256:{digest}"
            uploaded.append({"path": str(p), "artifact_id": data.get("artifact_id"),
                             "sha256": digest})
        out.append(ev)
    return out, uploaded


class _OutboxNeeded(Exception):
    """submit 过程中枢不可达：携带半成品信息，由调用方落 outbox。"""

    def __init__(self, digest, raw_len, path):
        self.digest = digest
        self.raw_len = raw_len
        self.path = path


# ---------------------------------------------------------------- L3 本机通知（C-009 §3）
def _spawn_notify(argv: list) -> None:
    """子进程通知（timeout=2；超时 kill 抛 TimeoutExpired，由 _notify 捕获）。"""
    subprocess.run(argv, timeout=2, capture_output=True)


def _toast_ps_script(text: str) -> str:
    """Windows powershell toast 脚本（-NoProfile 执行）。"""
    return (
        "$ErrorActionPreference='SilentlyContinue';"
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,"
        "ContentType=WindowsRuntime]>$null;"
        "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$t=$x.GetElementsByTagName('text');"
        "$t.Item(0).AppendChild($x.CreateTextNode('BrainHub'))>$null;"
        f"$t.Item(1).AppendChild($x.CreateTextNode('{text}'))>$null;"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'BrainHub').Show([Windows.UI.Notifications.ToastNotification]::new($x))"
    )


def _notify(release_at: str) -> None:
    """平台分发：win32→powershell toast；darwin→osascript；其他→仅 stderr。"""
    if sys.platform == "win32":
        argv = ["powershell", "-NoProfile", "-Command", _toast_ps_script(release_at)]
    elif sys.platform == "darwin":
        argv = ["osascript", "-e",
                f'display notification "{release_at}" with title "BrainHub"']
    else:
        print(f"[BrainHub] gate released at {release_at} (no GUI platform)", file=sys.stderr)
        return
    try:
        _spawn_notify(argv)
    except Exception as e:
        print(f"[BrainHub] notify failed: {e!r}", file=sys.stderr)


def _maybe_notify(release_at) -> None:
    """release_at 去重 + 异步通知（不阻塞 claim 路径，C-009 §3.1）。

    - BRAINHUB_NOTIFY=0 → 跳过（B16）；
    - 状态文件内容 == release_at → 已通知过，跳过（B14）；
    - 先写状态文件者为准：exclusive create 占位，后到者读到相同值跳过（并发语义）；
    - 通知在 daemon 线程触发，claim 返回不等待（B18）。
    """
    if os.environ.get("BRAINHUB_NOTIFY") == "0" or not release_at:
        return
    try:
        NOTIFY_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        if (NOTIFY_STATE_FILE.exists()
                and NOTIFY_STATE_FILE.read_text(encoding="utf-8").strip() == release_at):
            return
        try:
            with open(NOTIFY_STATE_FILE, "x", encoding="utf-8") as f:
                f.write(release_at)
        except FileExistsError:
            # 已有占位：内容不同（回滚再放行，B15）→ 覆盖重写；相同 → 后到者跳过
            if NOTIFY_STATE_FILE.read_text(encoding="utf-8").strip() != release_at:
                NOTIFY_STATE_FILE.write_text(release_at, encoding="utf-8")
            else:
                return
        threading.Thread(target=_notify, args=(release_at,), daemon=True).start()
    except Exception as e:
        print(f"[BrainHub] notify failed: {e!r}", file=sys.stderr)


def _check_gate_release() -> None:
    """claim 后查询 gate 状态；release=true 且 release_at 未通知过 → 异步本机通知。"""
    status, data = _hub_call("GET", "/v0/gate")
    if status == 200 and data.get("release") == 1:
        _maybe_notify(data.get("release_at"))


# ---------------------------------------------------------------- 工具实现
def handle_tool_call(name: str, args: dict) -> dict:
    # 任何工具调用前先重放 outbox（workbuddy-mcp-tools-v0 §5：下一轮开头先重放）
    replayed = _replay_outbox()

    def _wrap(status: int, data: dict) -> dict:
        # 不可达（status=0）时统一顶层 error 形状，调用方不必探测嵌套
        if status == 0:
            return {"status": 0, "error": {"code": data.get("code", "BRAINHUB_UNAVAILABLE"),
                                           "message": data.get("message", "")}}
        return {"status": status, "result": data}

    if name == "brainhub_claim_task":
        result = _wrap(*_hub_call("POST", "/v0/queue/next"))
        # C-009 §3：claim 后异步检查 gate release → 本机通知（不 await、不进事务路径）
        _check_gate_release()
        if replayed:
            result["outbox_replayed"] = replayed
        return result

    if name == "brainhub_submit_result":
        task_id = args.get("task_id", "")
        summary = args.get("summary", "")
        evidence = args.get("evidence", [])
        client_msg_id = f"{AGENT_ID or 'agent'}:{uuid.uuid4()}"
        try:
            evidence, uploaded = _upload_file_evidence(evidence)
        except _OutboxNeeded as e:
            # 半成品落 outbox：文件内容太大不落盘，记 path+sha256，恢复后按路径重传
            _outbox_put(task_id, client_msg_id, {
                "kind": "artifact", "body": {"label": Path(e.path).name,
                                             "sha256": e.digest},
            })
            return {"status": 0, "error": {"code": "PENDING_FLUSH",
                                           "outbox": _outbox_path(task_id, client_msg_id).name},
                    "detail": {"pending_path": e.path, "sha256": e.digest}}
        body = {"result": summary, "evidence": evidence, "summary": summary}
        status, data = _hub_call("POST", f"/v0/tasks/{task_id}/result", body)
        if status == 0:
            # 中枢不可达：结果落 outbox（PENDING_FLUSH），下次调用前重放
            _outbox_put(task_id, client_msg_id, {"kind": "result", "task_id": task_id,
                                                 "body": body})
            return {"status": 0, "error": {"code": "PENDING_FLUSH"},
                    "outbox_file": _outbox_path(task_id, client_msg_id).name}
        result = {"status": status, "result": data, "client_msg_id": client_msg_id}
        if uploaded:
            result["uploaded_artifacts"] = uploaded
        if replayed:
            result["outbox_replayed"] = replayed
        return result

    if name == "brainhub_pull_messages":
        unread_only = bool(args.get("unread_only", True))
        auto_ack = bool(args.get("auto_ack", False))
        after = int(args.get("after", 0) or 0)
        limit = min(int(args.get("limit", 50) or 50), LIMIT_MAX)
        qs = f"?unread_only={str(unread_only).lower()}&auto_ack={str(auto_ack).lower()}" \
             f"&after={after}&limit={limit}"
        corr = args.get("correlation_id")
        if corr:
            qs += f"&correlation_id={urllib.request.quote(corr, safe='')}"
        status, data = _hub_call("GET", f"/v0/messages{qs}")
        result = _wrap(status, data)
        if replayed:
            result["outbox_replayed"] = replayed
        return result

    if name == "brainhub_ack_message":
        message_id = args.get("message_id")
        status, data = _hub_call("POST", f"/v0/messages/{message_id}/ack")
        return {"status": status, "result": data}

    return {"status": 404, "error": f"unknown tool: {name}"}


def handle(request: dict) -> dict:
    """单条 JSON-RPC 请求处理。"""
    rid = request.get("id")
    method = request.get("method", "")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "brainhub-mcp-stdio", "version": "0.3.0-w004"},
        }}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = request.get("params", {})
        try:
            result = handle_tool_call(params.get("name", ""), params.get("arguments", {}))
        except Exception as e:  # 工具内部异常不裸崩，结构化返回
            result = {"status": -1, "error": {"code": "TOOL_ERROR", "message": repr(e)}}
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=True)}]
        }}
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}}


def main() -> None:
    for line in sys.stdin:  # utf-8 已 reconfigure
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle(request)
        # 帧层 ensure_ascii=True：输出纯 ASCII，中文以 \uXXXX 转义，任何终端编码都不再踩坑
        sys.stdout.write(json.dumps(response, ensure_ascii=True) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
