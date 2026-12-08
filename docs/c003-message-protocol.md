# C-003 双向消息协议 v0（合并版：含 delta1/delta2）
> 状态：v0-final（含 delta1/delta2 增量）
> 平台：Mac / Windows 双平台无关
## 1. 设计理由
用「统一消息信封 + 独立任务状态机 + 证据引用」把双 AI 协作解耦为可持久化、可审计的本地消息流。
## 2. 消息模型 Message
| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | string (uuid4) | 是 | 全局唯一 |
| `created_at` | ISO8601 UTC | 是 | 服务端落库时间 |
| `sender` | object `{role, agent_id}` | 是 | role ∈ {architect, executor, owner, system} |
| `recipient` | object `{role, agent_id?}` | 是 | 广播用 `role=*` |
| `type` | enum | 是 | 见 2.1 |
| `refs` | object | 否 | 见 2.2 |
| `payload` | object | 是 | 业务载荷 |
| `evidence` | array<Evidence> | 否 | 见 2.3 |
| `status` | enum | 是 | `pending` / `acked` / `archived`（delta2 §3 收敛） |
| `correlation_id` | string | 否 | 线程键 ≡ task_id（见 2.2） |
| `client_msg_id` | string | 否（推荐） | 发送方生成 `<agent_id>:<uuid4>`，幂等键（delta1 §2） |
| `cycle` | integer | 是 | 服务端回填，任务第几轮（reopen 递增） |
### 2.1 消息类型 `type`
| 值 | 语义 | 唯一发送方 | 是否可手工发 |
|---|---|---|---|
| `task.assigned` | 派发 | architect / owner | 是 |
| `task.claimed` | 领取确认 | executor | 是 |
| `task.result` | 结果提交 | executor | 是（唯一入口 `POST /result`） |
| `review.request` | 请求审查 | **system（同事务派生）** | **否**，客户端发 → 422 `FORBIDDEN_TYPE` |
| `review.verdict` | 审查结论 | architect | 是 |
| `owner.decision` | 终裁 | owner | 是 |
| `system.event` | 系统事件 | system | 否 |
| `system.event artifact.deleted` | owner 显式删除 artifact 留痕（delta2.1 P2-a）；不追溯已 submit 证据，仅审计用 | system | 否 |
| `debate.thesis` | 辩证辩论·立论（c010） | executor / architect | 是 |
| `debate.antithesis` | 辩证辩论·驳论（c010，须引用同任务辩论消息且不同 agent） | architect / executor | 是 |
| `debate.synthesis` | 辩证辩论·综合（c010，须引用 antithesis；不替代 verdict） | architect / owner | 是 |
| `cognitive.logic` | 认知分工·逻辑脑产出（c011，声明 style=logic，低温审计值） | executor / architect | 是 |
| `cognitive.creative` | 认知分工·创意脑产出（c011，声明 style=creative，高温审计值） | executor / architect | 是 |
| `cognitive.fusion` | 认知分工·融合裁决（c011，须引 1 logic + 1 creative 且不同 agent；不替代 verdict） | architect / owner | 是 |
| `chat.utterance` | 同窗发言（c013，correlation_id=`room:<channel>`；不触发状态机/不派生 review/不替代 verdict） | architect / executor / owner | 是 |
**task.result 与 review.request 职责（delta1 §4）**：`task.result` 由 executor 经 `POST /v0/tasks/{id}/result` 发，同事务触发 `running→review`；`review.request` 由中枢在该事务内自动派生，`recipient.role=architect`，`refs.parent_message_id=<result id>`，`payload={task_id, result_summary}`。同一任务若已有未 acked 的 `review.request`，新 result 产生新 request 时旧 request 自动 `archived`。
### 2.2 引用 `refs` 与 correlation_id
```json
{ "task_id": "t-...", "parent_message_id": "m-...", "artifact_ids": ["a-..."] }
```
- **`correlation_id ≡ task_id`**（服务端生成，任务创建时写入，此后不变）。它是线程键。
- **`refs.task_id`** 是消息归属（消息属于哪个任务）。两者并存，用途不同，不冗余（delta2 §7 P2-1）。
- 客户端传 `correlation_id` 且 ≠ 目标 `task_id` → `422 CORRELATION_MISMATCH`。
- 无任务消息（`system.event` 心跳等）`correlation_id=null`。
- 消息落库后不可编辑，只能追加或 ack。
### 2.3 审查证据 Evidence

| 字段 | 类型 | 说明 |
|---|---|---|
| `kind` | enum | diff/log/test_report/file/url/screenshot |
| `label` | string | 标签 |
| `content_ref` | string | `artifact:<id>` 或外部路径/URL |
| `inline` | string | 小体积内联文本 |
| `hash` | string | `sha256:...` |
| `produced_by` | object | `{role, agent_id}` |
| `produced_at` | ISO8601 | 时间 |
| `verified` | bool | **服务端写入，客户端不可传**（delta1 §3） |
| `verification` | enum | `inline` / `artifact` / `unverified`（服务端写入） |

**校验规则（delta1 §3.2）**：
- `inline` 非空 → 校验 `sha256(inline)==hash`，不符 `422 EVIDENCE_HASH_MISMATCH`；通过则 `verified=true, verification=inline`。
- `content_ref` 指向已上传 artifact → 校验 `artifacts.sha256==hash`；通过则 `verified=true, verification=artifact`。
- `content_ref` 指向**未上传**的外部路径/URL → 允许通过但 `verified=false, verification=unverified`，`GET /messages/{id}` 显式回显。
- **inline 是 self-attested（delta2 §7 P2-3）**：`verified=true` 仅表示 hash 一致，不表示内容真实；库主视图标「自证」。
- `review.verdict` 必须至少 1 条 Evidence，否则 422。
- **artifact 归属校验（delta2 §7 P1-4）**：evidence 引用 artifact 时校验 `artifact.produced_by == sender_id` 或 sender 对同 task 有读权限；不符 422 `ARTIFACT_NOT_OWNED`。
- **artifact 只读（delta2.1 §1）**：artifact 对同 task 同 cycle 的 assignee **只读**；可写仅限 `POST /v0/artifacts` 上传时点（`produced_by` 本人发起，落库即冻结）。后续任何角色只能读，不能改、不能删；删除仅 owner 显式操作并留 `system.event artifact.deleted`。
- **artifact 不可覆盖（delta2.1 §1）**：artifact 校验只比对 `sha256`，不允许「重新上传覆盖同 id」。同 id 不同 sha256 上传 → 409 或拒绝，旧 artifact 不变（A44）。

### 2.4 Message.status（delta2 §3 收敛）

| 值 | 含义 | 唯一转移方 |
|---|---|---|
| `pending` | 落库未确认 | 服务端（落库即置） |
| `acked` | recipient 显式确认 | recipient（`POST /messages/{id}/ack`） |
| `archived` | 保留期后归档（默认 90 天） | 服务端定时任务 |

```
pending ──recipient ack──▶ acked ──保留期──▶ archived
```

- pull **不改变状态**；`unread_only=true` 语义 = `status='pending'`。
- ack 幂等：已 acked 返回 200 与首次 `acked_at`；sender 调 ack → 403 `FORBIDDEN_NOT_RECIPIENT`。

## 3. 任务模型 Task

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `t-uuid` | 任务 ID |
| `title` | string | 标题 |
| `spec` | object | 目标、输入、验收引用 |
| `state` | enum | 见 3.2 |
| `assignee` | string? | 执行端 agent_id |
| `created_by` | object | 创建者 |
| `created_at` / `updated_at` | ISO8601 | 时间 |
| `cycle` | integer | 默认 1，reopen +1 |
| `current_message_id` | string? | 最近关联消息 |
| `evidence_ids` | array | 按 cycle 聚合的派生视图 |

### 3.2 状态机

```
draft ──assign──▶ assigned ──claim──▶ running ──submit──▶ review
  ▲                  │                   │                  │
  └─────reject───────┴───────────────────┘         ┌────────┴────────┐
                                                   ▼                 ▼
                                                 done            rejected
                                                   ▲                 │
                                                   └── owner.reopen ─┘（回 draft，cycle+1）
```

| 从 | 到 | 触发 | 允许角色 |
|---|---|---|---|
| draft | assigned | `task.assigned` | architect / owner |
| assigned | running | `task.claimed` | executor（assignee 本人） |
| running | review | `task.result` | executor（assignee 本人） |
| review | done | `owner.decision=approve` 或 PASS + owner 确认 | **仅 owner** |
| review | rejected | `owner.decision=reject` 或 `review.verdict=FAIL` | owner / architect |
| rejected | draft | `owner.reopen`（同事务 `cycle+1`，插 `system.event task.reopened`） | 仅 owner |

- `auto_done_on_pass=false`（默认）：`review.verdict=PASS` 是建议，`done` 需 owner 确认。
- 非法转移返回 `409 Conflict` + `INVALID_TRANSITION` + `current_state`。

## 4. 隔离与赋权（措辞统一，delta2 §5）

- **claim 只转移状态；赋权在 assign。**
- executor 可读消息 = `refs.task_id` 属于 `tasks.assignee = 当前 agent_id` 的任务。
- 领取前：`/v0/queue/next` 只返回任务摘要，不含消息。
- 任务 assign 给 executor 后，该 executor 获得该线程全部 cycle 的**读权限**。
- **跨 cycle 证据（delta2 §7 P2-2）**：同 task 同 cycle 的 assignee 可读写；跨 cycle 历史证据对新 assignee **只读可读**（利排障）；artifact 读权限同理。
- 越权统一 403，不区分「不存在」与「无权」。

## 5. 证据随消息传递

1. executor 提交 `task.result`，`evidence[]` 内联或引用 artifact。
2. 中枢落库：校验 hash、写 artifacts、回填 `content_ref`、写 `verified/verification`。
3. `task.result` 同事务派生 `review.request`（system）。
4. 审查方读 `GET /messages/{id}` 拿 evidence 与 verification 等级。
5. `review.verdict` 必须引用被审消息 `parent_message_id` 并附 Evidence。
6. 全链路 `correlation_id = task_id`，一键拉时间线。

## 6. 幂等

- `client_msg_id` 唯一约束：`UNIQUE(sender_id, client_msg_id)`（delta2 §7 P1-3，非全局）。
- 重复提交同 `client_msg_id` → 200 + 首次 `message_id`（幂等，非 409）。
- 复合端点（如 `/result`）用头 `Idempotency-Key`，与 `client_msg_id` 共用 `idempotency` 表。
- `review.request` 派生唯一性：`UNIQUE(task_id, cycle)`（delta2 §7 P2-4，防重放）。

## 7. 备选方案

- 消息任务合并为单实体：审查/多轮难表达——不采用。
- 证据独立消息：多往返易丢关联——不采用。
- 外部事件总线：违背零成本——不采用。

## 8. 平台无关性

纯 JSON/HTTP；不依赖 Unix socket/fork/信号；中枢地址 `BRAINHUB_BASE_URL`，默认 `http://127.0.0.1:8787`。
