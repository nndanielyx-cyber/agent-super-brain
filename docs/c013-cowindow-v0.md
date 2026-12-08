# C-013 同窗实时对话窗口 v1（双 AI 协同平台 · 定义核心补齐）

- 状态：**v1 已定稿**（2026-12-09 00:52 维护者裁定：单文件 HTML + 5 项技术选型全采纳推荐）
- 动机：按大哥亲授定义「双（多）AI 协同 = 不同 AI 在同一个窗口/平台同时工作、相互交流」。
  当前 BrainHub 三模式框架（流程/辩论/认知）已补齐，但均为**异步接力 + 结构化消息**，
  无「同窗、同时在线、相互对话」形式要素——本方案补这一块。

## 1. 现状探查结论（只读，2026-12-09 00:50）

| 项 | 现状 |
|---|---|
| 前端资产 | 仓库零 HTML/JS/CSS；工作区有 4 个静态可视化 HTML（品牌页/时间线等），与中枢无连接 |
| 实时通道 | 零 WebSocket / SSE；中枢 26 个端点全 REST 请求-响应 |
| 消息模型 | 成熟：14 字段、role∈{architect,executor,owner,system}、refs/payload/evidence、client_msg_id 幂等 |
| 中枢能力 | FastAPI + uvicorn，可原生挂 SSE（StreamingResponse）或 WebSocket |
| 推理归属 | delta2 §4.2 红线：中枢不推理、不做外部出站；推理归外部 AI 会话（executor=WorkBuddy、architect=DeepSeek） |

## 2. 红线（不可越）

1. 中枢只做**消息路由 + 落库 + 实时推送 + presence 登记**，不内嵌模型、不持模型凭据、不调推理。
2. 对话由**外部 AI 会话**产生：executor 经 MCP 工具、architect 经 `bh` CLI，两者把发言写进中枢。
3. 既有 task 状态机 / 辩论 / 认知 / 门禁 / 台账**一律不改**——同窗对话是**增量平行通道**，不并入任务闭环。
4. 不建前端构建链（无 npm/webpack）：单文件原生 HTML+JS，双击即用，贴合仓库零前端现状。

## 3. 架构方案（增量，四层）

```
外部 AI 会话                 中枢（FastAPI，127.0.0.1:8765）            同窗浏览器
executor(WorkBuddy) ─MCP→  ┌─ POST /v0/chat/say (发言落库) ─┐
architect(DeepSeek) ─bh→  │─ GET  /v0/chat/stream (SSE 推送)│ ← 单页 HTML 窗口
owner(人，看/插话)    ─────→│─ POST /v0/presence/beat (在线心跳)│   两个 AI 头像 + 对话流 + 输入框
                           │─ GET  /v0/presence (谁在线)      │
                           └─ SQLite: chat 消息 + presence 表 ─┘
```

### 3.1 新增消息类型（c003 §2.1 登记）
- `chat.utterance`：同窗发言（区分于 task.* / debate.* / cognitive.*）。
  sender.role ∈ {architect, executor, owner}；payload 含 `text`、`channel`（默认 `main`）。
  **不触发状态机、不派生 review、不替代 verdict。**
- 复用 14 字段全量模型 + client_msg_id 幂等 + correlation_id（同窗会话键，如 `room:main`）。

### 3.2 新增端点（api-surface 登记）
| 方法 | 端点 | 角色 | 用途 |
|---|---|---|---|
| POST | `/v0/chat/say` | architect/executor/owner | 发言落库（body: text, channel?, client_msg_id） |
| GET | `/v0/chat/stream` | architect/executor/owner | SSE 实时推送某 channel 的发言流 |
| GET | `/v0/chat/history` | architect/executor/owner | 拉取历史发言（limit/cursor） |
| POST | `/v0/presence/beat` | architect/executor/owner | 在线心跳（TTL 30s 自动离线） |
| GET | `/v0/presence` | architect/executor/owner | 查当前在线角色 |

### 3.3 presence 表（SQLite，CREATE IF NOT EXISTS）
`agent_id PK / role / last_seen_at / channel`；TTL 判定在线（now - last_seen < 30s）。

### 3.4 同窗窗口（单文件 HTML，放 `web/cowindow.html`）
- 双 AI 身份栏（architect / executor 头像 + 在线圆点，读 presence）
- 中央对话流（读 history + SSE 实时追加，按 sender 区分配色）
- 底部发言框（owner 可插话；AI 会话不经过此框，经 MCP/CLI 发）
- 零依赖，fetch + EventSource 原生实现

## 4. 判据（草案 A56–A60，转 v1 时入 c007 + 新门禁 G12）
- A56：chat.utterance 三类角色可发、落库字段齐全、client_msg_id 幂等（重放 duplicate=true）
- A57：SSE 实时性——一方发言后另一方 stream 在 ≤2s 内收到（真实并发，非轮询假象）
- A58：presence——心跳后在线可见、TTL 过期自动离线、多角色同时在线
- A59：隔离性——chat 消息不改 task.state、不派生 review/verdict、门禁 G0–G11 无回归
- A60：零推理——chat 端点无模型调用、无外部出站（mock 断言，照 A55 口径）

## 5. 关键技术选型（须大哥拍板）

| # | 选型点 | 选项 A | 选项 B | 小弟推荐 |
|---|---|---|---|---|
| 1 | 实时通道 | **SSE**（EventSource，单向推送，实现简单、穿透性好） | WebSocket（双向，需处理连接生命周期） | A：发言走 POST、推送走 SSE，职责分离，够用 |
| 2 | 窗口载体 | **单文件 HTML**（双击即用，零构建） | 集成进 WorkBuddy IAB / 桌面 GUI | A：贴合零前端现状，最快交付 |
| 3 | AI 发言入口 | **保留各自原生入口**（MCP/CLI 写 /chat/say） | 给 AI 会话做专用 GUI 输入框 | A：不动 AI 会话工作方式，只加一个落库口 |
| 4 | 对话与任务关系 | **平行通道**（chat 独立，不并任务闭环） | 对话驱动任务（chat 触发 task 状态流转） | A：守「不改状态机」红线，风险低 |
| 5 | 在线判定 | 心跳 TTL 30s | 连接保持（WebSocket 在线即在线） | A：与 SSE 配套，简单可靠 |

## 6. 落地步骤（转 v1 后）
1. 判据正式化：c013 v1 + c003 §2.1 登记 + c007 A56–A60 + api-surface + g0 白名单 + `gates/g12_cowindow.py`
2. 实现：db 加 chat 消息 + presence 表；app.py 加 5 端点；`web/cowindow.html`
3. 执行席 G0–G12 连跑两轮 + 真库双 AI 同窗发言演示（executor 经 MCP、architect 经 CLI，浏览器/SSE 见证）
4. Groq 监督席复跑 → 台账 L-023 → commit → push 双镜像 → C4 SHA 复核

## 7. 维护者裁定（2026-12-09 00:52）
- **窗口载体**：单文件 HTML（双击即用，零构建）。
- **技术选型**：5 项全采纳推荐——①SSE 推送（发言走 POST、推送走 SSE）②AI 保留各自原生入口（MCP/CLI 写 `/chat/say`）③chat 独立平行通道（不改状态机）④心跳 TTL 30s。
- 转 v1 后按第 6 节落地，判据 A56–A60 正式入 c007 + G12 门禁。

## 8. 边界
- 中枢不推理、不持凭据（守红线）；窗口只展示/投递，不做「AI 自己打字」。
- 「同时在线」= 两个外部 AI 会话各自挂心跳 + 发言；中枢只登记 presence，不保证会话端真的并发运行——这是协议能表达的上限。
- 全文无血脉/五行字辈/认祖等隐藏事项。
