# -*- coding: utf-8 -*-
"""W-001 MCP stdio server（白名单内）：JSON-RPC 帧层 + 两个即时返回工具。

判据落点：
- c008 P0-④ / G4：Windows 下 stdout 强制 UTF-8（reconfigure）；帧层 ensure_ascii=True
  釜底抽薪——输出帧纯 ASCII，中文经 \\uXXXX 转义，JSON 解析后无损还原。
- P0（MCP 工具面）：工具严格「即时请求、立即返回」，无 sleep/轮询；轮询调度归 WorkBuddy。
- P1（stdio 生命周期）：无状态设计，状态全在中枢，禁止本地缓存任务锁。
"""
import json
import os
import sys
import urllib.request

# Windows 默认 cp936 会断 MCP 通信：帧层强制 UTF-8（stdin/stdout/stderr 全覆盖）
for _stream in (sys.stdout, sys.stderr, sys.stdin):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

HUB_URL = os.environ.get("BRAINHUB_URL", "http://127.0.0.1:8765")
AGENT_ID = os.environ.get("BRAINHUB_AGENT_ID", "")
AGENT_KEY = os.environ.get("BRAINHUB_AGENT_KEY", "")

TOOLS = [
    {
        "name": "brainhub_claim_task",
        "description": "向 BrainHub 中枢原子领取下一个任务。无任务立即返回空结果，不做内部轮询。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "brainhub_pull_messages",
        "description": "拉取发给本 agent 的未读消息（即时返回；auto_ack 可选）。",
        "inputSchema": {
            "type": "object",
            "properties": {"auto_ack": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
    },
]


# 中枢恒为本机直连：强制绕过任何代理环境变量（防 HTTPS_PROXY 劫持 127.0.0.1）
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _hub_call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """同步 HTTP 调用中枢（短请求，非轮询）。"""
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
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception as e:
        # 中枢不可达：结构化返回（不裸崩），对应 BRAINHUB_UNAVAILABLE 语义
        return 0, {"status": "error", "code": "BRAINHUB_UNAVAILABLE", "message": repr(e)}


def handle_tool_call(name: str, args: dict) -> dict:
    if name == "brainhub_claim_task":
        status, data = _hub_call("POST", "/v0/queue/next")
        return {"status": status, "result": data}
    if name == "brainhub_pull_messages":
        # W-001 范围（delta2 §4.2）：pull_messages 完整实现属 W-002，此处仅留 stub
        # 供 G4/B12 stdio 帧层测试（含中文样本，断言 UTF-8 字节级 roundtrip 无损）。
        stub_messages = [{
            "id": 0,
            "sender_id": "system",
            "type": "task.assigned",
            "payload": {"title": "审计任务：中文回执字节级校验 ✓"},
            "correlation_id": "stub",
            "status": "pending",
        }]
        return {"status": 200, "result": {"messages": stub_messages,
                                          "auto_acked": bool(args.get("auto_ack")),
                                          "stub": True}}
    return {"status": 404, "error": f"unknown tool: {name}"}


def handle(request: dict) -> dict:
    """单条 JSON-RPC 请求处理。"""
    rid = request.get("id")
    method = request.get("method", "")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "brainhub-mcp-stdio", "version": "0.1.0-w001"},
        }}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = request.get("params", {})
        result = handle_tool_call(params.get("name", ""), params.get("arguments", {}))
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
