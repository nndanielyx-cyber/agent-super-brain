# WorkBuddy MCP 工具面 v0（合并版：含 delta2 增量）

> 宿主：WorkBuddy 5.12.3（Mac 实测 / Windows 待实测）
> 注册：`mcp.json` → `mcpServers` → command+args 本地进程（stdio）

## 1. 设计理由

本地 stdio MCP server 暴露原子工具，封装中枢 REST，执行端零改造、零常驻。

## 2. MCP 注册（双平台）

**Mac `~/.workbuddy/mcp.json`**
```json
{"mcpServers":{"brainhub":{
  "command":"python3",
  "args":["/Users/<you>/agent-super-brain/mcp/stdio_server.py"],
  "env":{"BRAINHUB_BASE_URL":"http://127.0.0.1:8787","BRAINHUB_API_KEY":"<exec-key>",
         "BRAINHUB_AGENT_ID":"workbuddy-mac","PYTHONUTF8":"1","PYTHONIOENCODING":"utf-8"}}}}
```

**Windows `%USERPROFILE%\.workbuddy\mcp.json`**
```json
{"mcpServers":{"brainhub":{
  "command":"C:\\Users\\<you>\\AppData\\Local\\Programs\\Python\\Python312\\python.exe",
  "args":["C:\\Users\\<you>\\agent-super-brain\\mcp\\stdio_server.py"],
  "env":{"BRAINHUB_BASE_URL":"http://127.0.0.1:8787","BRAINHUB_API_KEY":"<exec-key>",
         "BRAINHUB_AGENT_ID":"workbuddy-win","PYTHONUTF8":"1","PYTHONIOENCODING":"utf-8"}}}}
```

- Windows 用解释器**全路径**（规避 WindowsApps 假 python）。
- 注册后需在 WorkBuddy 连接器页手动信任才生效（B1 含此人工动作）。

## 3. 进程内 UTF-8 强制（P0-4）

```python
import sys, io, json
sys.stdin  = io.TextIOWrapper(sys.stdin.buffer,  encoding="utf-8", errors="strict")
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="strict",
                              newline="\n", line_buffering=True)
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
    sys.stdout.flush()
```

- `ensure_ascii=True`：JSON-RPC 帧纯 ASCII，中文以 `\uXXXX` 转义，语义不变。
- stdout 只走协议帧；日志只走 stderr。
- 无状态设计：状态全在中枢，禁止本地缓存任务锁（多会话并行多实例安全）。

## 4. 工具清单

### 4.1 `brainhub_claim_task`

```json
{"type":"object","properties":{
  "agent_id":{"type":"string"},
  "wait_seconds":{"type":"integer","minimum":0,"default":0}
},"required":[]}
```

**调用顺序（先查后领）**：
1. `GET /v0/gate`；`release=false` → `{task:null, reason:"GATE_LOCKED", gates:{...}}`，**不调 queue/next**。
2. `release=true` → `POST /v0/queue/next?agent_id=`；204 → `{task:null, reason:"QUEUE_EMPTY"}`；200 → `{task:{...}}`。

`wait_seconds`：客户端短轮询，**硬上限 30s**，超限立即返回空队列。

输出：
```json
{"task":{"id":"t-abc","title":"...","spec":{...},"state":"running"}}
// 或
{"task":null,"reason":"GATE_LOCKED|QUEUE_EMPTY","gates":{...}}
```

### 4.2 `brainhub_submit_result`

```json
{"type":"object","properties":{
  "task_id":{"type":"string"},
  "summary":{"type":"string"},
  "evidence":{"type":"array","items":{"type":"object","properties":{
    "kind":{"enum":["diff","log","test_report","file","url","screenshot"]},
    "label":{"type":"string"},"inline":{"type":"string"},
    "path":{"type":"string"},"hash":{"type":"string"}},"required":["kind","label"]}}
},"required":["task_id","summary","evidence"]}
```

输出：
```json
{"task_id":"t-abc","state":"review","message_id":"m-result-1"}
{"error":{"code":"PENDING_FLUSH"}}  // 中枢不可达，outbox 已落盘
```

**outbox**：submit 不可达时落 `Path.home()/".brainhub"/"outbox"/<task_id>.<cycle>.json`，返回 `PENDING_FLUSH`；下次 claim/pull 前先重放，幂等键防重复，成功后删除。

### 4.3 `brainhub_pull_messages`

```json
{"type":"object","properties":{
  "since":{"type":"string","format":"date-time"},
  "correlation_id":{"type":"string"},
  "unread_only":{"type":"boolean","default":true},
  "auto_ack":{"type":"boolean","default":false},
  "limit":{"type":"integer","default":50,"maximum":200}
}}
```

- `auto_ack=false`（默认）：**调用方必须按 message.id 去重**（工具 description 写明）。
- `auto_ack=true`：中枢原子批量 ack，第二次为空。
- 输出：`{"items":[{id,type,payload,evidence,status}],"next_cursor":"..."}`。

### 4.4 `brainhub_ack_message`

```json
{"type":"object","properties":{"message_id":{"type":"string"}},"required":["message_id"]}
```

## 5. 调用时序

```
[定时触发] → pull(unread_only, auto_ack=false) → 按 id 去重处理
   → claim: GET /v0/gate → true → POST /v0/queue/next
   → 执行 → submit_result（不可达 → outbox PENDING_FLUSH）
   → 下一轮开头先重放 outbox
```

## 6. 错误处理

| 场景 | 返回 |
|---|---|
| 中枢不可达 | `BRAINHUB_UNAVAILABLE`，本轮跳过 |
| gate 未放行 | `GATE_LOCKED`，不重试 |
| 队列空 | `QUEUE_EMPTY` |
| 403 越权 | `FORBIDDEN` |
| 409 状态冲突 | `INVALID_TRANSITION` |
| 证据 hash 不符 | `EVIDENCE_HASH_MISMATCH` |
| artifact 非本人 | `ARTIFACT_NOT_OWNED` |
| submit 不可达 | `PENDING_FLUSH`（outbox） |

## 7. 平台无关性

stdio 传输；路径 `pathlib`；临时文件 `tempfile.gettempdir()`；无 fork/信号/Unix socket；UTF-8 强制双保险。
