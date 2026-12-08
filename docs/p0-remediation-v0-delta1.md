# P0 修复补丁 delta1（G2 缺口闭环）

> 状态：草案 v0（待库主裁定）
> 作者：主架构师（DeepSeek）
> 触发：c008 门禁 G2 判据「correlation_id 定义 + Message.status 枚举 + client_msg_id 幂等」
> 范围：只补 G2 缺口，不改 G1/G3/G4 已闭环方案

> ⚠️ delta2 修订标注（2026-12-08）
> 本文为历史记录。以下条目已被 `p0-remediation-v0-delta2.md` 覆盖，以 delta2 为准：
> - §1.1 Message.status：**删除 `delivered`**，收敛为 `pending→acked→archived`（delta2 §3）
> - §2.2 client_msg_id 唯一约束：由全局唯一改为 **`UNIQUE(sender_id, client_msg_id)`**（delta2 §7 P1-3）
> - §4.2 review.request 派生唯一性：补 **`UNIQUE(task_id, cycle)`**（delta2 §7 P2-4）
> - §3.3 inline 证据：补「**self-attested**」明示（delta2 §7 P2-3）
> 其余条目仍有效。

## 0. 缺口清单

| ID | 缺口 | 来源 | 落点 |
|---|---|---|---|
| D1-1 | Message.status 枚举已列值，转移方与规则未定义 | c008 §1 P0-2 | §1 |
| D1-2 | 信封无 client_msg_id，超时重试会重复落库 | c008 §1 P1-1 + G2 判据 | §2 |
| D1-3 | hash 校验对纯 content_ref 证据空转，可伪造 | c008 §1 P1-2 | §3 |
| D1-4 | task.result 与 review.request 职责重叠 | c008 §1 P1-3 | §4 |

## 1. D1-1 Message.status 枚举与转移

**理由一行**：状态必须有唯一转移方，否则 unread_only / ack / 重投三处逻辑各自为政。

### 1.1 枚举（替换 C-003 §2 status 字段说明）

| 值 | 含义 | 唯一转移方 |
|---|---|---|
| `pending` | 服务端落库，目标尚未拉取 | 服务端（落库即置） |
| `delivered` | 目标 agent 首次拉取命中 | 服务端（pull 命中时自动更新） |
| `acked` | 目标 agent 显式确认 | recipient（`POST /v0/messages/{id}/ack`） |
| `archived` | 保留期后归档（默认 90 天） | 服务端定时任务（可配置关闭） |

> **delta2 修订**：`delivered` 已删除，最终枚举为 `pending→acked→archived`，见 delta2 §3。

### 1.2 转移规则

```
pending ──pull命中──▶ delivered ──recipient ack──▶ acked ──保留期──▶ archived
   │                      │
   └──────ack（跳过 delivered 也允许）──▶ acked
```

- 只有 recipient 能 ack；sender 调 ack → `403 FORBIDDEN_NOT_RECIPIENT`。
- `unread_only=true` 语义 = `status IN ('pending','delivered')`，等价于「未 acked」。
- 无任务消息（`correlation_id=null`）同样走此状态机，不特殊处理。
- 幂等：ack 已 acked 的消息返回 200 与首次 `acked_at`，不重复写。
- 重投：pull 不改变 `delivered` 状态，只更新时间戳；真正的「已读」由 ack 触发。

> **delta2 修订**：pull 不改变状态；`unread_only` 语义 = `status='pending'`；永久重投由 `auto_ack` 参数处置，见 delta2 §3.2。

### 1.3 备选方案

- **备选 A**：去掉 delivered，只有 pending/acked——简单，但无法区分「已拉取未确认」——不采用。
- **备选 B**：sender 也能 ack（表示「我发的你收到没」）——语义混乱——不采用。

## 2. D1-2 client_msg_id 幂等键

**理由一行**：发送方超时重试必须幂等，否则同一条 task.result 会落两条、触发两次 review。

### 2.1 信封增字段（替换 C-003 §2 表格，追加行）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `client_msg_id` | string | 否（推荐） | 发送方生成，`<agent_id>:<uuid4>`；同一发送方内唯一 |

### 2.2 唯一约束与幂等语义

- DB：`UNIQUE(sender_role, sender_id, client_msg_id)`，`client_msg_id` 非空时生效。
- 重复提交同 `client_msg_id` → `200` + 首次 `message_id`，不重复落库（幂等，**不是 409**）。
- 缺省 `client_msg_id` → 服务端生成并回填，等于放弃幂等保护，日志告警。
- 与 `Idempotency-Key` 关系：`/v0/messages` 用 `client_msg_id`；`/v0/tasks/{id}/result` 等复合端点用头 `Idempotency-Key`，两者共用同一幂等表 `idempotency(key, message_id, created_at)`。

> **delta2 修订**：唯一约束改为 `UNIQUE(sender_id, client_msg_id)`（去掉 sender_role，因为 sender_id 已含角色信息且全局唯一），见 delta2 §7 P1-3。

### 2.3 备选方案

- **备选 A**：重复提交返回 409——调用方需自行去重，MCP 侧要写重试分支——不采用。
- **备选 B**：不做幂等，靠客户端不重试——submit 断网必重试，不可行——不采用。

## 3. D1-3 证据 hash 校验分级

**理由一行**：中枢没有 content_ref 的字节，就无法验证 hash；必须显式标记「未验证」，不许假装通过。

### 3.1 Evidence 增字段（替换 C-003 §2.3）

| 字段 | 类型 | 说明 |
|---|---|---|
| `verified` | bool | 服务端写入，客户端不可传 |
| `verification` | enum | `inline`（内联内容校验）/ `artifact`（已上传产物校验）/ `unverified`（纯 content_ref，无字节） |

### 3.2 校验规则

- `inline` 非空 → 校验 `sha256(inline)==hash`，不符 `422 EVIDENCE_HASH_MISMATCH`，`verified=true, verification=inline`。
- `content_ref` 指向已上传 artifact（`POST /v0/artifacts` 返回 id）→ 校验 `artifacts.sha256==hash`，不符同上，`verified=true, verification=artifact`。
- `content_ref` 指向**未上传**的外部路径/URL → **允许通过，但** `verified=false, verification=unverified`，响应体与 `GET /messages/{id}` 中显式回显。
- `review.verdict` 证据全为 `unverified` → 允许，但库主视图标红；`task.result` 同理。
- c008 指出「伪造证据可通过」——本分级不假装防伪造，只做**可识别**；真正防伪造靠 artifact 上传后校验。

### 3.3 备选方案

- **备选 A**：一律要求先传 artifact——重、强制两步——不采用。
- **备选 B**：纯 content_ref 直接拒——阻断大文件场景——不采用。

> **delta2 修订**：补一条明示——`verification=inline` 为 **self-attested**，`verified=true` 仅表示 hash 一致，不表示内容真实；库主视图标「自证」，见 delta2 §7 P2-3。

## 4. D1-4 task.result 与 review.request 职责

**理由一行**：两个类型都由人手工发就会出现「谁发、发几次」的歧义；必须一个由执行端发、一个由中枢派生。

### 4.1 职责划分（替换 C-003 §2.1 相关行）

| 类型 | 发送方 | 触发 | 是否可手工发 |
|---|---|---|---|
| `task.result` | executor（本人） | `POST /result`，随 `running→review` 转移 | **唯一入口**，MCP 工具封装 |
| `review.request` | **system** | 中枢在 `task.result` 落库的**同事务**自动派生 | **禁止客户端发**，客户端发 → `422 FORBIDDEN_TYPE` |
| `review.verdict` | architect | 审查结论 | 允许 |
| `owner.decision` | owner | 终裁 | 允许 |

### 4.2 派生规则

- `task.result` 落库成功 → 同事务插入 `review.request`，`recipient.role=architect`，`refs.parent_message_id=<result 消息 id>`，`payload={task_id, result_summary}`。
- 若同一任务已有未 acked 的 `review.request`，新 result 产生新 request，旧 request 自动 `archived`（避免堆积）。
- 备选（不采用）：review.request 由 architect 手工发——延迟且易漏。

> **delta2 修订**：补唯一性约束 `UNIQUE(task_id, cycle)` 防重放，见 delta2 §7 P2-4。

## 5. 对既有文档的增量变更

| 文档 | 变更 |
|---|---|
| `c003-message-protocol.md` §2 表格 | 增 `client_msg_id`；status 说明改引用本文 §1.1 |
| `c003-message-protocol.md` §2.1 | `review.request` 发送方改 `system`，标注禁止客户端发 |
| `c003-message-protocol.md` §2.3 | Evidence 增 `verified/verification`；补 §3.2 校验规则 |
| `api-surface-v0.md` §2.4 | `/messages` 增 `client_msg_id` 幂等语义；ack 权限改 recipient-only |
| `api-surface-v0.md` §4 | `messages` 增 `client_msg_id`、`acked_at`；新增 `idempotency` 表 |
| `c007-acceptance-addendum.md` | 追加 A19/A20/A21/A22 |

## 6. 待裁定项（不阻塞门禁）

原 4 项不变，新增 2 项（**delta2 已裁定，见 delta2 §10**）：

5. `Message.status` 是否保留 `delivered`（delta2 裁定：**删除**）。
6. `review.request` 自动派生后是否自动 `archived` 旧 request（默认是）。
