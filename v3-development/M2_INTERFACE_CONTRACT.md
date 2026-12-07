# M2 接口契约 v0.2
## PostgreSQL 权威事务持久化修订候选稿

- 项目：BrainHub / 超级大脑 v3.0
- 契约版本：v0.2
- 对应设计基线：M2 执行与交付架构设计稿 v0.4（候选稿）
- 前序契约基线：`m2-contract-v0.1`（1185987f22d628d26d5c76ec1098f066343072b3）
- 持久化修订依据：M2-PERSISTENCE-D6
- 逻辑接口数量：15（保持不变）
- 编制责任：架构 Agent
- 审批责任：库主
- 日期：2026-12-07
- 状态：受控修订候选稿，架构技术复核已通过（第二轮，基线 d0aaa0f），待库主最终确认
- 实施状态：M2.1 代码实施冻结

> 本稿以冻结契约 v0.1 为唯一修订基线。前八章除本差异稿明确列出的条款外，保持原文语义。原第九至十五章的新编修订身份继续保留，不将执行 Agent 新编内容伪装成原始架构原文。
>
> 入库申明（执行 Agent，2026-12-07）：本契约由架构 Agent（ChatGPT）编制全文，架构因 GitHub 写入受限（403）授权执行 Agent 代提交。执行 Agent 按架构交付全文原样入库，未改动任何契约内容；契约中涉及共享知识库原子写入、幂等结果恢复等能力须经技术验证，不因契约规定了要求即假定 ima 已支持。须架构 Agent 以提交差异复核确认与交付全文一致。

---

## 第一章：契约目标与适用范围

### 1.1 目标

本契约定义 M2 执行与交付控制层的接口边界，统一：

1. 请求与响应结构。
2. 任务状态转换。
3. 事件追加规则。
4. 身份和权限校验。
5. 幂等与并发控制。
6. 执行回执和证据引用。
7. 独立验证与交付验收。
8. 错误处理及历史回放。

本契约是 M2 的接口约束，不替代 M1 接口契约 v0.9。

### 1.2 适用范围

本契约包含：

- 任务建立与分配。
- 执行接受、执行记录和执行回执。
- 证据登记。
- 验证启动与验证结果。
- 交付创建、提交、审查和验收。
- 任务关闭与取消。
- 任务历史回放。

### 1.3 不包含的能力

本版本不实现：

- AI 自主组队。
- 多模型自动仲裁。
- 跨平台执行调度。
- 自动选择执行 Agent。
- 外部可信锚。
- M1 Runtime 改造。
- 第二套身份或路由体系。

---

## 第二章：公共数据规范

### 2.1 数据格式

所有接口采用 JSON 对象作为逻辑请求和响应格式。

字段命名使用 snake_case。

时间统一使用 UTC RFC 3339 格式，例如：

`2026-12-07T08:30:00Z`

所有标识符均为不透明字符串。调用方不得依赖标识符内部编码推断业务含义。

### 2.2 公共请求头

所有写操作使用以下公共请求头：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| api_version | string | 是 | 固定为 M2 接口版本 |
| request_id | string | 是 | 单次请求唯一标识 |
| actor_id | string | 是 | 调用者身份标识 |
| idempotency_key | string | 是 | 本次业务操作幂等键 |
| task_id | string | 视接口而定 | 任务标识 |
| expected_task_seq | integer | 视接口而定 | 调用方读取到的任务最新事件序号 |

补充约束：

1. `actor_id` 必须与经过认证的实际调用身份一致。
2. 不允许调用方通过伪造 `actor_id` 获得其他身份权限。
3. `request_id` 只用于请求追踪，不替代 `idempotency_key`。
4. 所有修改任务状态或任务关联记录的写接口必须提供幂等键。
5. 创建任务时尚无 `task_id`，使用创建接口专属幂等作用域。
6. 只读接口不要求业务幂等键，但必须具备身份校验和访问控制。

### 2.3 公共响应结构

成功响应统一采用以下逻辑结构：

```json
{
  "success": true,
  "request_id": "req_xxx",
  "operation_id": "op_xxx",
  "task_id": "task_xxx",
  "task_seq": 12,
  "event_id": "evt_xxx",
  "replayed": false,
  "result": {},
  "error": null
}
```

字段定义：

| 字段 | 说明 |
|---|---|
| success | 是否成功 |
| request_id | 对应请求标识 |
| operation_id | 原业务操作标识 |
| task_id | 任务标识 |
| task_seq | 操作完成后的任务事件序号 |
| event_id | 本次操作对应事件标识 |
| replayed | 是否返回此前已完成操作的结果 |
| result | 具体业务结果 |
| error | 错误信息，成功时为 null |

只读接口的 `event_id` 可以为 null。

错误响应：

```json
{
  "success": false,
  "request_id": "req_xxx",
  "operation_id": null,
  "task_id": "task_xxx",
  "task_seq": 12,
  "event_id": null,
  "replayed": false,
  "result": null,
  "error": {
    "code": "STATE_CONFLICT",
    "message": "Task state does not permit this operation",
    "retryable": false,
    "details": {}
  }
}
```

错误响应不得把未确认的写入结果伪装成成功。

### 2.4 空值规则

必须区分：

- 字段缺失。
- JSON `null`。
- 空字符串 `""`。
- 空数组 `[]`。

四者不得互相替代。

除非接口明确允许，否则字段缺失、类型错误或不符合约束时拒绝请求。

---

## 第三章：EventRecord 事件契约

### 3.1 最低字段

每条事件必须具有以下14个字段：

| 字段 | 类型 | 约束 |
|---|---|---|
| event_id | string | 全局唯一 |
| task_id | string | 所属任务 |
| event_type | string | 事件类型 |
| task_seq | integer | 任务内严格递增 |
| previous_status | string/null | 变化前状态 |
| new_status | string | 变化后状态 |
| actor_id | string | 实际操作身份 |
| occurred_at | datetime | 实际发生时间 |
| recorded_at | datetime | 服务端记录时间 |
| attempt_no | integer/null | 执行尝试序号 |
| evidence_refs | array | 证据引用集合 |
| reason | string/null | 操作原因 |
| idempotency_key | string | 本次操作幂等键 |
| schema_version | string | 事件结构版本 |

上述字段必须全部存在，不得通过省略字段表达空值。

### 3.2 首个事件语义（C-003）

任务创建产生的首个事件必须满足：

```json
{
  "event_type": "TASK_CREATED",
  "task_seq": 1,
  "previous_status": null,
  "new_status": "CREATED"
}
```

强制规则：

1. `previous_status` 字段必须存在。
2. 其值必须为 JSON `null`。
3. 不得使用字段缺失代替 null。
4. 不得使用空字符串代替 null。
5. `new_status` 必须为 `CREATED`。
6. `task_seq` 必须为整数 `1`。
7. `event_type` 必须为 `TASK_CREATED`。

其他事件不得使用 null 绕过状态转换检查。

### 3.3 非状态变化事件

对于不改变任务生命周期状态的有效操作：

- `previous_status` 必须等于操作前真实状态。
- `new_status` 必须等于操作后的真实状态。
- 两者相等表示该事件不改变任务生命周期状态。

例如：

`RUNNING → RUNNING`

不能将这种事件误认为没有发生业务操作。

### 3.4 事件类型

第一版事件类型至少包括：

| 事件类型 | 对应操作 |
|---|---|
| TASK_CREATED | create_task |
| TASK_ASSIGNED | assign_task |
| TASK_ACCEPTED | accept_task |
| EXECUTION_UPDATED | update_execution |
| EXECUTION_BLOCKED | 执行阶段进入阻塞 |
| EXECUTION_RECEIPT_SUBMITTED | submit_receipt |
| EVIDENCE_RECORDED | record_evidence |
| VERIFICATION_STARTED | start_verification |
| VERIFICATION_SUBMITTED | submit_verification |
| DELIVERY_CREATED | create_delivery |
| DELIVERY_SUBMITTED | submit_delivery |
| DELIVERY_REVIEWED | review_delivery |
| DELIVERY_ACCEPTED | accept_delivery |
| TASK_CLOSED | close_task |
| TASK_CANCELLED | cancel_task |
| VERIFICATION_BLOCKED | 验证阶段进入阻塞 |

事件类型一经写入，不得原位修改。

### 3.5 事件顺序

同一任务的事件必须满足：

1. `task_seq` 从1开始。
2. 每个成功追加的事件序号严格递增。
3. 不允许两个不同有效事件拥有相同 `task_seq`。
4. 不允许成功写入后再覆盖旧事件。
5. 并发请求必须通过服务端顺序控制。
6. 不能确定事件顺序时，拒绝本次写操作。

`recorded_at` 不能替代 `task_seq` 作为事件顺序依据。

### 3.6 事件持久化

所有有效 EventRecord 必须持久化在 PostgreSQL M2 权威事务数据库中。

EventRecord 是任务状态变化的唯一权威历史依据。

状态投影只能从 PostgreSQL 中已提交的 EventRecord 派生。

ima 中可以存在 EventRecord 的异步镜像，但该镜像：

1. 不具有权威写入资格。
2. 不负责分配 task_seq。
3. 不负责确认业务事务提交成功。
4. 不得反向覆盖 PostgreSQL 权威记录。
5. 不得在 PostgreSQL 不可用时被提升为临时事实源。

事件、TaskProjection、IdempotencyRecord、response_snapshot 和 TransactionalOutbox 必须在同一 PostgreSQL 事务中提交。

任何关键写入失败，事务必须整体回滚，不得返回成功。

---

## 第四章：状态机与接口转换约束

### 4.1 状态集合

```text
CREATED
ASSIGNED
ACCEPTED
RUNNING
BLOCKED
EXECUTED
VERIFYING
REJECTED
VERIFIED
DELIVERED
ACCEPTED_FINAL
CLOSED
CANCELLED
```

### 4.2 合法转换

| 当前状态 | 目标状态 | 允许接口 |
|---|---|---|
| CREATED | ASSIGNED | assign_task |
| CREATED | CANCELLED | cancel_task |
| ASSIGNED | ACCEPTED | accept_task |
| ASSIGNED | CANCELLED | cancel_task |
| ACCEPTED | RUNNING | update_execution |
| ACCEPTED | BLOCKED | update_execution |
| ACCEPTED | CANCELLED | cancel_task |
| RUNNING | RUNNING | update_execution |
| RUNNING | BLOCKED | update_execution |
| RUNNING | EXECUTED | submit_receipt |
| RUNNING | CANCELLED | cancel_task |
| BLOCKED | ACCEPTED | accept_task |
| BLOCKED | RUNNING | update_execution |
| BLOCKED | VERIFYING | start_verification |
| BLOCKED | CANCELLED | cancel_task |
| EXECUTED | VERIFYING | start_verification |
| EXECUTED | CANCELLED | cancel_task |
| VERIFYING | BLOCKED | submit_verification |
| VERIFYING | VERIFIED | submit_verification |
| VERIFYING | REJECTED | submit_verification |
| VERIFYING | CANCELLED | cancel_task |
| REJECTED | ASSIGNED | assign_task |
| REJECTED | CANCELLED | cancel_task |
| VERIFIED | DELIVERED | submit_delivery |
| DELIVERED | ACCEPTED_FINAL | accept_delivery |
| ACCEPTED_FINAL | CLOSED | close_task |

未列出的状态转换一律拒绝。

### 4.3 BLOCKED 恢复

进入 BLOCKED 时必须记录：

```json
{
  "blocked_from_status": "RUNNING",
  "block_reason": "External dependency unavailable",
  "blocked_at": "2026-12-07T08:30:00Z",
  "recovery_condition": "Dependency restored"
}
```

`blocked_from_status` 只能是：

- ACCEPTED
- RUNNING
- VERIFYING

恢复目标必须严格等于记录的 `blocked_from_status`。

恢复接口映射：

| 原状态 | 恢复接口 | 恢复目标 |
|---|---|---|
| ACCEPTED | accept_task | ACCEPTED |
| RUNNING | update_execution | RUNNING |
| VERIFYING | start_verification | VERIFYING |

不得由调用方任意指定恢复目标。

恢复前必须验证：

1. 原始 BLOCKED 事件存在。
2. `blocked_from_status` 与事件历史一致。
3. 恢复条件已经满足。
4. 操作者具有相应权限。
5. 当前任务仍处于 BLOCKED。

### 4.4 重试规则

REJECTED 重新分配时必须：

1. 保留原验证失败记录。
2. 明确修复要求。
3. 获得重试授权。
4. 新建执行尝试。
5. 递增 `attempt_no`。
6. 保留原执行及证据记录。

不得直接从 REJECTED 跳到 RUNNING。

### 4.5 取消规则

取消仅允许发生于：

CREATED、ASSIGNED、ACCEPTED、RUNNING、BLOCKED、EXECUTED、VERIFYING、REJECTED。

取消后进入不可恢复的 `CANCELLED`。

VERIFIED、DELIVERED、ACCEPTED_FINAL、CLOSED 不允许取消。

取消必须使用独立接口 `cancel_task`。

---

## 第五章：幂等与并发控制

### 5.1 幂等键作用域

任务创建：

`(interface_name, actor_id, idempotency_key)`

其他写操作：

`(interface_name, task_id, actor_id, idempotency_key)`

同一作用域内的幂等键不得对应不同业务载荷。

### 5.2 请求载荷指纹

服务端对业务请求生成规范化载荷摘要。

相同幂等键：

- 相同载荷：返回原操作结果。
- 不同载荷：拒绝请求，返回 `IDEMPOTENCY_KEY_REUSED`。

请求指纹必须排除不影响业务语义的传输字段，例如 `request_id`。

但必须包含所有会改变业务结果的字段。

规范化算法必须在实现前确定，不能由不同模块自行选择不同规则。

### 5.3 持久化幂等记录

为支持超时恢复，服务端必须保存持久化的 `IdempotencyRecord`。

逻辑字段至少包括：

| 字段 | 说明 |
|---|---|
| operation_id | 原业务操作标识 |
| interface_name | 接口名称 |
| task_id | 任务标识，创建前可为空 |
| actor_id | 操作者 |
| idempotency_key | 幂等键 |
| request_fingerprint | 原始业务载荷摘要 |
| operation_status | 操作状态 |
| resulting_event_ids | 对应事件标识 |
| resulting_task_seq | 完成后的任务序号 |
| response_snapshot | 可恢复的原始业务响应 |
| created_at | 创建时间 |
| completed_at | 完成时间 |

IdempotencyRecord 必须保存在 PostgreSQL 中，与对应 EventRecord、TaskProjection 和 TransactionalOutbox 在同一事务中提交。

必须建立数据库唯一约束：

- create_task：`(interface_name, actor_id, idempotency_key)`；
- 其他写接口：`(interface_name, task_id, actor_id, idempotency_key)`。

IdempotencyRecord 与对应 EventRecord、TaskProjection 和 TransactionalOutbox 必须在同一事务中提交。

该记录属于 PostgreSQL M2 权威事务事实源，不属于 ima 知识库中的普通业务文档。

### 5.4 幂等与事件追加一致性

服务端必须保证：

1. 同一幂等作用域不能产生两次业务提交。
2. 幂等键唯一约束、事件追加和投影更新具有同一数据库事务边界。
3. Outbox 记录与权威事件在同一事务中建立。
4. 事件提交成功后，必须能够恢复对应 response_snapshot。
5. 事件追加失败，不得留下已完成的成功幂等记录。
6. 事务回滚时，不得留下部分成功的事件、投影或 Outbox。
7. 数据库提交结果无法确认时，必须按 5.5 情况 D 返回 RESULT_UNKNOWN，不得报告成功。
8. 不得依赖普通内存缓存代替持久化幂等记录。
9. 不得依赖 ima 的 add_knowledge 成功回执确认权威事件提交。
10. **并发相同请求的二次核验与冲突恢复（H-D6-001）**：两个相同幂等键的请求可能同时查到「记录不存在」。第二个请求在等待第一个事务完成并获得任务行锁后，必须在锁内重新查询幂等记录：记录已存在且指纹一致时，回滚本次业务写入并恢复第一个请求的 response_snapshot 返回（replayed=true）；指纹不一致时拒绝，返回 `IDEMPOTENCY_KEY_REUSED`。唯一约束冲突时事务整体回滚，重读原记录、比对指纹后按同一规则恢复或拒绝。**并发相同请求最多一次业务提交，其他请求恢复同一原结果**；处理顺序统一为：开启事务 → 幂等键预检 → 任务行锁 → 锁内二次核验 → 业务写入 → 提交（与设计稿 4.3/4.6 一致）。

### 5.5 写入超时后的结果恢复（C-004）

调用方遇到超时，必须保留：

1. 原接口名称。
2. 原任务标识。
3. 原操作者身份。
4. 原幂等键。
5. 完全相同的业务载荷。

服务端处理：

**情况 A：原操作已完成**

- 查询 PostgreSQL IdempotencyRecord。
- 校验请求指纹一致。
- 校验当前调用者仍具有读取原操作结果的权限。
- 恢复原 response_snapshot。
- 返回 `replayed=true`。
- 不重复追加事件。

**情况 B：原操作尚未提交**

- 原事务已经回滚或不存在已提交记录。
- 使用原幂等键重新执行完整事务。
- 重新校验权限、任务状态及 expected_task_seq。
- 不得使用新幂等键盲目重试。

**情况 C：原操作仍在执行或锁等待尚未结束**

- 不得启动第二个并行业务提交。
- 可返回 OPERATION_IN_PROGRESS。
- 调用方使用原幂等键稍后重试。
- 若数据库锁等待超时，必须明确返回可重试或结果待核对状态，不得报告成功。

**情况 D：无法确认原操作是否提交**

- 不确定性位于数据库提交阶段时返回 `TRANSACTION_COMMIT_UNKNOWN`；其他结果未知场景返回 `RESULT_UNKNOWN`（语义区分见第八章）。
- 保留原幂等键。
- 不得生成新幂等键重复执行。
- 必须通过 PostgreSQL 幂等记录和事件历史核对。
- 不得使用 ima 镜像推断权威事务是否提交。

### 5.6 原操作结果恢复要求

服务端不能只记录"幂等键已使用"。

必须保存或能够确定性重建：

- 原操作 ID。
- 原任务 ID。
- 原事件 ID。
- 原 task_seq。
- 原业务结果。
- 原资源标识。
- 原操作完成状态。

如果无法恢复原操作的完整业务结果，不能宣称 C-004 已实现。

### 5.7 并发控制

除 create_task 外，所有需要改变既有任务状态的写接口必须提供 `expected_task_seq`。

服务端必须在 PostgreSQL 事务中：

1. 查询幂等记录进行预检；命中已提交且指纹相同的记录，在当前权限校验通过后返回原 response_snapshot，不重复追加事件。
2. 锁定对应 TaskRecord。
3. **锁内二次核验幂等记录**：若并发相同请求在本事务等待行锁期间已提交同幂等键记录，按 5.4 第 10 条恢复原结果或拒绝，不得产生第二次业务提交。
4. 读取当前最新 task_seq。
5. 比较 `expected_task_seq` 与当前最新序号。
6. 不一致时拒绝操作，返回 `TASK_SEQUENCE_CONFLICT`。
7. 一致时在锁内分配下一 task_seq。
8. 追加 EventRecord 并更新 TaskProjection。
9. 在同一事务中提交 IdempotencyRecord 和 TransactionalOutbox。

数据库必须建立 `UNIQUE(task_id, task_seq)`。

不得使用客户端时间戳、客户端先读后写、内存锁、写后核验或单写者纪律替代数据库事务行锁和唯一约束。

create_task 不适用既有任务的 expected_task_seq 校验；创建事务必须保证任务标识、首事件 task_seq=1、幂等记录和 Outbox 原子建立。create_task 没有既有任务行锁，其并发相同请求的冲突恢复路径为：插入幂等记录或任务记录触发幂等唯一约束冲突 → 当前创建事务整体回滚 → 开启新事务重读 IdempotencyRecord → 比对请求指纹 → 一致则恢复原始 response_snapshot 返回（replayed=true），不一致则返回 `IDEMPOTENCY_KEY_REUSED`。并发相同创建请求最多创建一个任务和一条首事件，其他请求恢复同一原结果。

---

## 第六章：15 个逻辑接口定义

### 6.1 create_task

**用途：**创建新任务。

权限：`TASK_WRITE`。

请求：

```json
{
  "api_version": "M2-v0.1",
  "request_id": "req_001",
  "actor_id": "owner",
  "idempotency_key": "create_001",
  "task": {
    "title": "Implement feature",
    "description": "Task description",
    "risk_level": "R2",
    "acceptance_criteria": [],
    "deadline": null,
    "related_task_ids": []
  }
}
```

规则：

1. 必须提供非空标题和明确验收标准。
2. 风险等级必须为 R1、R2 或 R3。
3. 创建者必须具有任务创建权限。
4. 服务端生成唯一 `task_id`。
5. 初始状态必须为 CREATED。
6. 创建首个 TASK_CREATED 事件。
7. 首事件必须满足 C-003。
8. 初始 `task_seq=1`。

响应：

返回 `task_id`、CREATED 状态及首个事件信息。

### 6.2 assign_task

**用途：**将任务分配给已登记身份。

权限：`TASK_WRITE`。

允许状态：

- CREATED → ASSIGNED
- REJECTED → ASSIGNED（重试）

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 1,
  "assignee_id": "agent_executor",
  "assignment_reason": "Approved assignment",
  "retry_authorization": null
}
```

规则：

1. 接收者必须是已登记且未退役、未阻断的身份。
2. 必须满足 M1 身份和能力约束。
3. REJECTED 重试必须提供有效重试授权。
4. 重试必须创建新执行尝试。
5. 不允许直接指定未经登记的 Agent。

事件：`TASK_ASSIGNED`。

### 6.3 accept_task

**用途：**执行者接受任务，或恢复原 ACCEPTED 状态。

权限：`EXECUTE`。

允许状态：

- ASSIGNED → ACCEPTED
- BLOCKED → ACCEPTED（仅当 `blocked_from_status=ACCEPTED`）

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 2,
  "acceptance_note": "Task accepted",
  "recovery_evidence_refs": []
}
```

规则：

1. 仅当前被分配的执行身份可接受任务。
2. 不允许其他身份冒充执行者。
3. BLOCKED 恢复必须满足原阻塞记录中的恢复条件。
4. 恢复目标不得由调用方自由选择。

事件：`TASK_ACCEPTED`，恢复时同样记录新的状态恢复事件。

### 6.4 update_execution

**用途：**更新执行进度、启动执行或记录执行阻塞。

权限：`EXECUTE`。

允许状态：

- ACCEPTED → RUNNING
- RUNNING → RUNNING
- ACCEPTED → BLOCKED
- RUNNING → BLOCKED
- BLOCKED → RUNNING（仅原状态为 RUNNING）

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 3,
  "attempt_no": 1,
  "execution_status": "RUNNING",
  "progress": {
    "summary": "Implementation in progress",
    "completed_items": [],
    "remaining_items": []
  },
  "block_info": null,
  "evidence_refs": []
}
```

规则：

1. `attempt_no` 必须与当前执行尝试一致。
2. 进度更新不得伪造 EXECUTED。
3. 进入 BLOCKED 必须提供阻塞原因、时间和恢复条件。
4. 恢复 RUNNING 必须核验 `blocked_from_status`。
5. 不能通过本接口跳过执行回执直接进入 VERIFIED。

事件：`EXECUTION_UPDATED` 或 `EXECUTION_BLOCKED`。

### 6.5 submit_receipt

**用途：**提交执行完成回执。

权限：`EXECUTE`。

允许状态：RUNNING → EXECUTED。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 4,
  "attempt_no": 1,
  "receipt": {
    "outcome": "COMPLETED",
    "summary": "Implementation completed",
    "artifact_refs": [],
    "test_refs": [],
    "known_issues": []
  }
}
```

规则：

1. 必须提供明确执行结果。
2. 必须提供对应尝试序号。
3. 必须提供必要成果及测试证据引用。
4. 未完成的执行不能提交为 COMPLETED。
5. 执行回执不等于独立验证通过。
6. 提交后进入 EXECUTED，不得直接进入 VERIFIED。

事件：`EXECUTION_RECEIPT_SUBMITTED`。

### 6.6 record_evidence

**用途：**登记执行、测试、验证或交付证据元数据。

权限：根据证据类型要求 `EXECUTE`、`VERIFY` 或 `REVIEW`。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 5,
  "attempt_no": 1,
  "evidence": {
    "evidence_type": "TEST_REPORT",
    "file_name": "test-report.json",
    "file_version": "1",
    "file_size": 1024,
    "sha256": "hex_digest",
    "storage_ref": "knowledge://evidence/xxx",
    "purpose": "G1 functional test",
    "source_actor_id": "agent_executor"
  }
}
```

规则：

1. 开启证据登记租约：在 PostgreSQL 中以独立短事务登记 UploadIntent（记录 actor、幂等键、拟上传对象标识，状态 UPLOADING）。
2. 文件内容上传至 ima 对象存储。
3. 必须取得可验证的对象标识。
4. 必须核验对象可读取、文件大小和 SHA256。
5. PostgreSQL 权威事务中登记 EvidenceReference。
6. 对应 EvidenceRecord、EVIDENCE_RECORDED 事件、TaskProjection、IdempotencyRecord 和 Outbox 必须按统一事务规则提交，并在同一事务中将登记租约状态置为 REGISTERED。
7. 文件上传成功但 PostgreSQL 事务失败时，上传对象属于 orphan，不得作为已登记证据使用。
8. orphan 对象只能由受控清理任务回收；清理前必须**同时**确认两项条件，缺一不可：(a) 无已提交 EvidenceReference 引用；(b) 不存在仍有效的上传或登记操作——即无 UPLOADING 状态租约，亦无因提交结果未知而处于 UNCONFIRMED 状态的租约。仅查询「当前没有已提交引用」不构成安全删除条件（须防止登记事务未提交、引用暂不可见期间清理器误删的竞态）。
9. 事务提交结果未知时，对应租约状态置为 UNCONFIRMED，禁止清理器删除该对象；调用方使用原幂等键核对，核对确认未提交后租约经受控裁决流程转为 ABANDONED 方可清理。租约超时不得自动转为可清理状态，须经人工或受控裁决处置并留审计记录。
10. 已提交证据引用不得因 ima 暂时不可用而自动删除。
11. 摘要一致不代表来源真实。
12. 不得覆盖旧证据版本。

事件：`EVIDENCE_RECORDED`。

### 6.7 start_verification

**用途：**启动验证。

权限：`VERIFY`。

允许状态：

- EXECUTED → VERIFYING
- BLOCKED → VERIFYING（仅当 `blocked_from_status=VERIFYING`）

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 6,
  "verifier_id": "agent_verifier",
  "verification_plan": {
    "risk_level": "R2",
    "required_gates": ["G0", "G1", "G2", "G3"],
    "acceptance_criteria_refs": []
  },
  "recovery_evidence_refs": []
}
```

规则：

1. 验证者必须满足任务授权。
2. R2、R3 必须满足独立验证要求。
3. R3 必须由非执行者进行独立运行验证。
4. 验证计划必须明确测试范围。
5. BLOCKED 恢复必须回到原 VERIFYING 状态。
6. 不允许通过本接口直接宣告 VERIFIED。

事件：`VERIFICATION_STARTED`。

### 6.8 submit_verification

**用途：**提交验证结果。

权限：`VERIFY`。

允许状态：

- VERIFYING → VERIFIED
- VERIFYING → REJECTED
- VERIFYING → BLOCKED

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 7,
  "verifier_id": "agent_verifier",
  "verification_result": {
    "outcome": "PASSED",
    "completed_gates": ["G0", "G1", "G2"],
    "failed_gates": [],
    "test_refs": [],
    "report_ref": "knowledge://verification/xxx",
    "findings": [],
    "reason": "All required checks passed"
  }
}
```

`outcome` 允许：

- PASSED
- FAILED
- BLOCKED

规则：

1. PASSED 必须完成所有强制门禁。
2. FAILED 必须记录失败原因和修复要求。
3. BLOCKED 必须记录阻塞原因、时间和恢复条件。
4. R2、R3 不允许用执行者自测替代独立验证。
5. 验证记录必须绑定被验证的执行版本和证据版本。
6. 不允许删除原有失败记录。

事件：

- PASSED：`VERIFICATION_SUBMITTED`，状态进入 VERIFIED。
- FAILED：`VERIFICATION_SUBMITTED`，状态进入 REJECTED。
- BLOCKED：`VERIFICATION_BLOCKED`，状态进入 BLOCKED。

### 6.9 create_delivery

**用途：**创建交付版本记录。

权限：`TASK_WRITE` 或被授权的交付执行权限。

允许状态：VERIFIED。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 8,
  "delivery": {
    "delivery_version": "1.0",
    "description": "Initial delivery",
    "artifact_refs": [],
    "change_list": [],
    "test_report_refs": [],
    "verification_report_refs": [],
    "risk_list": []
  }
}
```

规则：

1. 任务必须处于 VERIFIED。
2. 每个交付版本必须有唯一标识。
3. 必须关联对应验证记录。
4. 创建新交付版本不得覆盖历史版本。
5. 创建交付记录不等于正式提交交付。

事件：`DELIVERY_CREATED`，任务状态保持 VERIFIED。

### 6.10 submit_delivery

**用途：**正式提交交付版本。

权限：`TASK_WRITE` 或明确授权的交付提交权限。

允许状态：VERIFIED → DELIVERED。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 9,
  "delivery_id": "delivery_001",
  "delivery_version": "1.0",
  "submission_note": "Ready for review"
}
```

规则：

1. 交付版本必须已经创建。
2. 必须满足交付清单要求。
3. 必须具备强制证据和验证报告。
4. 交付版本提交后不得覆盖。
5. 修订必须创建新版本。

事件：`DELIVERY_SUBMITTED`。

### 6.11 review_delivery

**用途：**审查已提交的交付版本。

权限：`REVIEW`。

允许任务状态：DELIVERED。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 10,
  "delivery_id": "delivery_001",
  "review_result": "APPROVED",
  "review_findings": [],
  "review_evidence_refs": [],
  "reason": "Delivery review completed"
}
```

`review_result` 允许：

- APPROVED
- RETURNED

规则：

1. 审查者必须具有 REVIEW 权限。
2. 审查者必须能够读取对应交付版本和证据。
3. RETURNED 必须记录具体问题和修订要求。
4. 原交付版本必须保留。
5. 新修订必须创建新版本。
6. APPROVED 只表示技术或交付审查通过，不代替库主最终验收。

事件：`DELIVERY_REVIEWED`，任务仍保持 DELIVERED。

### 6.12 accept_delivery

**用途：**执行最终交付验收。

权限：`ACCEPT`，仅库主。

允许状态：DELIVERED → ACCEPTED_FINAL。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 11,
  "delivery_id": "delivery_001",
  "acceptance_result": "ACCEPTED",
  "acceptance_note": "Final acceptance approved",
  "acceptance_evidence_refs": []
}
```

规则：

1. 只有库主可执行最终验收。
2. 必须存在对应交付版本。
3. 必须完成所需审查。
4. 必须满足所有强制验收条件。
5. 不得由执行 Agent 自行验收。
6. 不得将 VERIFIED 或 DELIVERED 自动视为 ACCEPTED_FINAL。

事件：`DELIVERY_ACCEPTED`。

### 6.13 close_task

**用途：**正式关闭任务。

权限：`ACCEPT`，仅库主。

允许状态：ACCEPTED_FINAL → CLOSED。

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 12,
  "closure_note": "Task archived and closed",
  "archive_refs": []
}
```

规则：

1. 任务必须已完成最终验收。
2. 必须完成交付归档。
3. 必须具备全部强制记录。
4. 必须核对事件历史完整性。
5. 关闭后不可重新打开。
6. 发现后续问题必须创建关联新任务。

事件：`TASK_CLOSED`。

### 6.14 cancel_task

**用途：**授权取消任务。

权限：`TASK_CANCEL`。

允许状态：

- CREATED
- ASSIGNED
- ACCEPTED
- RUNNING
- BLOCKED
- EXECUTED
- VERIFYING
- REJECTED

请求：

```json
{
  "task_id": "task_001",
  "expected_task_seq": 13,
  "cancellation_reason": "Scope withdrawn",
  "authorization_ref": "authorization_xxx"
}
```

规则：

1. 只能在合法状态表允许进入 CANCELLED 的状态取消。
2. 必须按任务单独校验 `TASK_CANCEL`。
3. `TASK_WRITE` 不自动继承 `TASK_CANCEL`。
4. 库主可以直接执行取消，也可以明确授权其他身份。
5. 其他身份必须提供有效授权记录。
6. 必须提供非空取消原因。
7. 必须追加 `TASK_CANCELLED` 事件。
8. `previous_status` 必须等于取消前真实状态。
9. `new_status` 必须为 CANCELLED。
10. 已有执行、证据、验证和交付记录不得删除或覆盖。
11. 取消后不可恢复。
12. 继续工作必须创建关联新任务。

事件：`TASK_CANCELLED`。

### 6.15 replay_task

**用途：**从 PostgreSQL 读取完整权威事件历史并重建任务状态。

权限：任务读取权限；敏感证据读取仍受对应资源权限约束。

请求：

```json
{
  "api_version": "M2-v0.1",
  "request_id": "req_replay_001",
  "actor_id": "agent_architecture",
  "task_id": "task_001",
  "from_task_seq": 1,
  "to_task_seq": null,
  "include_projection": true,
  "include_event_validation": true
}
```

规则：

1. 只允许读取，不允许修改 EventRecord。
2. 权威读取源必须是 PostgreSQL。
3. 按 task_seq 顺序读取完整事件历史。
4. 必须在可保证整个回放过程快照一致的事务中完成读取与校验（H-D6-002）：实现须使用只读 `REPEATABLE READ` 事务或等效可证明的快照机制；不得依赖 PostgreSQL 默认 `READ COMMITTED`（多条 SQL 各自取得新快照，跨分页读取可能不一致）。事件历史读取、完整性校验与幂等记录核验必须使用同一快照。快照无法建立时，按第 13 条 fail closed。
5. 验证事件顺序、字段完整性和状态转换合法性。
6. 检查首事件 C-003 约束。
7. 检查事件幂等键与 PostgreSQL IdempotencyRecord 的一致性。
8. 根据事件历史重建当前 TaskProjection。
9. 若发现缺失、重复、冲突或无法确认的事件，必须明确报告。
10. 不允许跳过异常事件后宣称回放成功。
11. 不允许把重建投影反向写入 EventRecord。
12. ima 镜像只可用于异步检索或差异审计，不得作为权威回放输入。
13. PostgreSQL 不可用或读取快照无法建立时，必须 fail closed。

响应：

```json
{
  "success": true,
  "task_id": "task_001",
  "event_count": 13,
  "last_task_seq": 13,
  "replay_status": "CONSISTENT",
  "projection": {
    "status": "CANCELLED"
  },
  "validation": {
    "sequence_valid": true,
    "state_transitions_valid": true,
    "schema_valid": true,
    "idempotency_consistent": true
  },
  "anomalies": []
}
```

响应字段结构保持 v0.1，`idempotency_consistent` 的核验依据改为 PostgreSQL IdempotencyRecord。

---

## 第七章：权限矩阵

| 接口 | 权限 | 额外约束 |
|---|---|---|
| create_task | TASK_WRITE | 任务创建授权 |
| assign_task | TASK_WRITE | 分配身份必须登记 |
| accept_task | EXECUTE | 仅被分配执行者 |
| update_execution | EXECUTE | 仅当前执行者 |
| submit_receipt | EXECUTE | 仅当前执行者 |
| record_evidence | 按证据用途 | 必须具有对应记录权限 |
| start_verification | VERIFY | 验证者授权及独立性 |
| submit_verification | VERIFY | 验证者授权及独立性 |
| create_delivery | TASK_WRITE | 仅 VERIFIED 任务 |
| submit_delivery | TASK_WRITE | 明确交付提交授权 |
| review_delivery | REVIEW | 审查者授权 |
| accept_delivery | ACCEPT | 仅库主 |
| close_task | ACCEPT | 仅库主 |
| cancel_task | TASK_CANCEL | 任务级独立授权 |
| replay_task | READ | 资源级读取授权 |

### 7.1 TASK_CANCEL 授权

必须遵守设计稿 v0.3 第十二章：

1. 按任务单独授权。
2. 不得从 TASK_WRITE 自动继承。
3. 库主可以授权或直接执行。
4. 其他身份必须具有明确授权记录。
5. 授权记录必须可追溯。
6. 授权必须覆盖具体 task_id。
7. 不得使用过期、撤销或不匹配任务的授权。

### 7.2 权限拒绝

任何权限不足的请求：

- 不得追加成功业务事件。
- 不得修改任务状态。
- 不得更新投影为成功状态。
- 必须返回明确权限错误。
- 必须保留必要的拒绝审计信息。

---

## 第八章：错误码

| 错误码 | 含义 | 是否允许重试 |
|---|---|---|
| INVALID_REQUEST | 请求结构或字段错误 | 修正后可重试 |
| UNSUPPORTED_API_VERSION | 不支持的接口版本 | 否 |
| UNAUTHENTICATED | 身份认证失败 | 认证后可重试 |
| IDENTITY_NOT_REGISTERED | 身份未登记 | 否 |
| IDENTITY_RETIRED | 身份已退役 | 否 |
| IDENTITY_BLOCKED | 身份已阻断 | 否 |
| PERMISSION_DENIED | 权限不足 | 授权后可重试 |
| TASK_CANCEL_NOT_GRANTED | 未获任务级取消权限 | 授权后可重试 |
| TASK_NOT_FOUND | 任务不存在 | 否 |
| TASK_SEQUENCE_CONFLICT | 任务事件序号冲突 | 重新读取后判断 |
| STATE_CONFLICT | 当前状态不允许该操作 | 状态变化后判断 |
| INVALID_STATE_TRANSITION | 非法状态转换 | 否 |
| INVALID_BLOCKED_RECOVERY | 阻塞恢复目标或条件不合法 | 修正条件后可重试 |
| RETRY_NOT_AUTHORIZED | 未获重试授权 | 授权后可重试 |
| EVIDENCE_MISSING | 强制证据缺失 | 补齐后可重试 |
| EVIDENCE_INVALID | 证据无效 | 修正后可重试 |
| EVIDENCE_HASH_MISMATCH | 证据摘要不一致 | 否 |
| VERIFICATION_NOT_INDEPENDENT | 验证不独立 | 更换验证者后可重试 |
| REQUIRED_GATE_FAILED | 强制门禁未通过 | 修复后重新验证 |
| DELIVERY_NOT_READY | 交付条件不满足 | 补齐后可重试 |
| DELIVERY_REVIEW_REQUIRED | 尚未完成交付审查 | 审查后可重试 |
| IDEMPOTENCY_KEY_REUSED | 相同幂等键载荷不同 | 否 |
| OPERATION_IN_PROGRESS | 原操作正在处理 | 原键稍后重试 |
| RESULT_UNKNOWN | 操作结果无法确认（通用结果未知码） | 必须先核对 |
| IDEMPOTENCY_RECORD_MISSING | 原操作记录缺失 | 阻断并调查 |
| TASK_EVENT_HISTORY_INCOMPLETE | 事件历史不完整 | 阻断 |
| EVENT_SEQUENCE_INVALID | 事件序号异常 | 阻断 |
| EVENT_SCHEMA_INVALID | 事件结构异常 | 阻断 |
| EVENT_APPEND_FAILED | 事件追加失败 | 核对后决定 |
| EVENT_ORDER_UNCONFIRMED | 事件顺序无法确认 | 阻断 |
| PROJECTION_REBUILD_FAILED | 投影重建失败 | 可在修复后重建 |
| KNOWLEDGE_STORE_UNAVAILABLE | 共享知识库不可用 | 可在恢复后重试 |
| PERSISTENCE_CAPABILITY_MISSING | 持久化能力缺失 | 阻断 |

**v0.2 持久化错误码修订：**

新增：

| 错误码 | 含义 | 是否允许重试 |
|---|---|---|
| PERSISTENCE_UNAVAILABLE | PostgreSQL 权威持久化服务不可用 | 恢复后使用原幂等键重试 |
| TRANSACTION_COMMIT_UNKNOWN | 数据库提交结果无法确认 | 必须先用原幂等键核对 |
| EVIDENCE_OBJECT_UNAVAILABLE | ima 证据对象不可读取或无法核验 | 对象恢复后重试 |

**RESULT_UNKNOWN 与 TRANSACTION_COMMIT_UNKNOWN 的语义区分（H-D6-006）**：

- 二者**不是**等价别名，不得由实现随意二选一。
- `TRANSACTION_COMMIT_UNKNOWN`：适用于**数据库事务提交结果无法确认**的场景（提交阶段故障、连接中断后无法确认 commit 是否成功）。服务端在能判定不确定性位于数据库提交阶段时，必须返回本码。
- `RESULT_UNKNOWN`：适用于其他**操作结果无法确认**的场景（如提交成功确认后响应丢失、服务异常中断导致结果无法定位）。本码保留为 v0.1 基线的通用结果未知码。
- 调用方对二者的处理动作完全相同：保留原幂等键，通过 PostgreSQL 幂等记录和事件历史核对；不得生成新幂等键重复执行。不得使用 ima 镜像推断权威事务是否提交。

原有错误码解释调整：

- `EVENT_APPEND_FAILED`：PostgreSQL 事件插入或事务写入失败；不得解释为 ima 写入失败。
- `EVENT_ORDER_UNCONFIRMED`：PostgreSQL 事务内无法确认事件序号。
- `PROJECTION_REBUILD_FAILED`：基于 PostgreSQL EventRecord 重建投影失败。
- `PERSISTENCE_CAPABILITY_MISSING`：PostgreSQL 部署、约束或事务能力未通过前置核验。
- `KNOWLEDGE_STORE_UNAVAILABLE`：仅表示 ima 知识或文件服务不可用，不代表 PostgreSQL 权威事件存储不可用。

不得将 ima 不可用与 PostgreSQL 不可用混为同一错误。

Outbox 镜像失败不应使已提交的业务写操作返回失败；其状态由内部 Outbox 重试机制处理。

---

## 修订申明（第九至十五章，2026-12-07）

> **新编修订稿申明（执行 Agent，2026-12-07，库主授权）**：架构 Agent 交付的第九至十五章原文经库主与架构双侧核实确认无法恢复（WritingBlock 63821 正文不可读取，转发与两侧会话记录均止于第八章）。经库主授权（2026-12-07 12:36「你自己能否安排」），由执行 Agent 依据已冻结设计文件编制本章之后内容，明确标记为**新编修订稿，非原文恢复**。编制依据：M2 设计稿 v0.3（tag m2-design-baseline-v0.3 @ 9138b59）与本契约前八章（原样入库 @ 3b261fe）；不引入前述文件之外的新设计原则。第九至十五章须经架构 Agent 逐章复核：确认、修订或重编均可；架构复核通过前不冻结契约。第十五章交付声明位置保留给架构 Agent 本人填写。

---

## 第九章：接口写入统一执行流程

**（v0.2 整体替换：统一写入流程改为 PostgreSQL 事务及 Outbox 原子登记。原 v0.1 流程含 H-028/H-029 修复成果，其语义已并入下述新流程。）**

所有写接口必须在返回成功响应前，遵循以下流程。

### 9.1 通用写入流程

1. **版本校验**：`api_version` 必须匹配当前 M2 接口版本。
2. **身份认证与登记校验**：`actor_id` 必须与经批准认证机制取得的实际认证主体一致。
3. **权限校验**：校验当前请求时刻的权限和任务级授权。
4. **开启 PostgreSQL 事务**。
5. **幂等键预检**：按第五章作用域查询并校验幂等记录及请求指纹。
6. **原操作重放**：若预检命中已提交且指纹相同的记录，在当前权限校验通过后返回原 response_snapshot，不得重复追加事件。
7. **任务行锁**：对既有任务执行 TaskRecord 行级锁定；create_task 使用专属创建流程。
8. **锁内二次核验幂等记录**：若并发相同请求在本事务等待行锁期间已提交同幂等键记录，按 5.4 第 10 条恢复原结果或拒绝，不得产生第二次业务提交。
9. **任务状态与恢复校验**：校验当前状态、合法转换和 BLOCKED 恢复条件。
10. **expected_task_seq 校验**：除 create_task 外，必须在锁内校验当前序号。
11. **幂等唯一性保障**：通过 PostgreSQL 唯一约束和事务机制，保证同一作用域不能并发完成两次；唯一约束冲突时按 5.4 第 10 条回滚、重读、比对指纹并恢复或拒绝。
12. **事件构造与追加**：按第三章构造全部 14 个最低字段，分配严格递增 task_seq。
13. **更新 TaskRecord 和 TaskProjection**：在同一事务中更新。
14. **保存 IdempotencyRecord**：保存请求指纹、原操作结果及 response_snapshot。
15. **登记 TransactionalOutbox**：在同一事务中登记待同步 ima 的事件镜像。
16. **提交事务**：只有数据库确认提交成功后，才能返回业务成功。
17. **响应返回**：响应中的 task_seq、event_id、operation_id 必须与已提交权威事实一致。

任一步发生确定失败，事务整体回滚。

若数据库提交结果无法确认，返回 `TRANSACTION_COMMIT_UNKNOWN`；其他无法确认操作结果的场景返回 `RESULT_UNKNOWN`（二者语义区分见第八章）。调用方处理动作相同：使用原幂等键核对，不得盲目使用新键重试。

不得把 Outbox 异步投递成功作为业务事务提交的前置条件。

### 9.2 create_task 创建流程

create_task 使用专属创建事务：

1. 执行版本、身份、幂等和权限校验。
2. 生成唯一 task_id。
3. 在 PostgreSQL 事务内创建 TaskRecord。
4. 创建首个 TASK_CREATED 事件，task_seq 固定为 1，previous_status 为 JSON null，new_status 为 CREATED。
5. 创建初始 TaskProjection。
6. 保存 IdempotencyRecord 和 response_snapshot。
7. 登记 TransactionalOutbox。
8. 提交事务。
9. 只有事务提交成功后才返回创建成功。

上述记录必须同一事务提交，不允许部分成功。

create_task 不适用既有任务 expected_task_seq 校验。

并发相同创建请求的冲突恢复路径（H-D6-001）：create_task 没有既有 TaskRecord 行锁，插入幂等记录或任务记录触发幂等唯一约束冲突时，当前创建事务整体回滚，开启新事务重读 IdempotencyRecord，比对请求指纹：一致则恢复原始 response_snapshot 返回（replayed=true），不一致则返回 `IDEMPOTENCY_KEY_REUSED`。并发相同创建请求最多创建一个任务和一条首事件，其他请求恢复同一原结果；不得只依赖唯一约束而不定义恢复路径。

## 第十章：M2 分阶段接口实施边界

**（新编修订稿——来源：设计稿 v0.3 第十四章 M2.1—M2.4、第十六章；本契约 1.3）**

1. **M2.1（任务状态与事件台账）**：只实现 create_task、assign_task、accept_task、update_execution、cancel_task、replay_task 六接口及任务记录、状态机、事件追加、状态投影、历史回放、幂等控制。submit_receipt、record_evidence、start_verification、submit_verification 属 M2.2/M2.3 范围，M2.1 不得提前实现。**M2.1 仅实现本阶段已授权接口所覆盖的状态转换；尚未交付的后续阶段状态转换不得通过其他接口、内部写入或模拟事件提前实现。**
2. **M2.2（执行回执与证据管理）**：实现 submit_receipt、record_evidence 及执行记录、尝试记录、证据元数据、共享知识库文件引用、文件完整性检查。
3. **M2.3（验证门禁）**：实现 start_verification、submit_verification 及风险分级、G0—G3 门禁、独立验证机制、失败退回机制、验证记录。
4. **M2.4（交付与验收闭环）**：实现 create_delivery、submit_delivery、review_delivery、accept_delivery、close_task 及交付清单、交付版本管理、技术审查、库主最终验收、归档和关闭、全流程回放。
5. **阶段推进门禁**：每个子阶段必须经过——架构设计 → 契约冻结 → 执行实施 → 独立验证 → 架构复核 → 库主验收；前一阶段未验收，不得自动进入下一阶段。
6. **范围红线**：本契约 1.3 所列不实现能力（AI 自主组队、多模型自动仲裁、跨平台执行调度、自动选择执行 Agent、外部可信锚、M1 Runtime 改造、第二套身份或路由体系）在任何子阶段均不得以接口形式变相实现。
7. **M1 隔离**：不得修改 M1 接口契约 v0.9 或 M1 runtime 来迁就 M2 实现。

**v0.2 持久化实施边界（补充）：**

1. M2.1 不得在 PostgreSQL 实测门禁通过前启动代码实施。
2. M2.1 必须使用 PostgreSQL 作为唯一权威事务事实源。
3. 不允许以 ima 事件镜像、本地文件或内存缓存替代权威事务记录。
4. Outbox Worker 属于持久化内部组件，不增加对外业务接口。
5. PostgreSQL 的具体云厂商、部署区域、实例规格和费用必须经库主确认。
6. 不得在本契约修订阶段开通生产数据库或付费资源。
7. 不得未经批准迁移或删除原 ima 历史数据。
8. M1 和 Runtime 保持冻结。

## 第十一章：PostgreSQL 前置能力核验

**（v0.2 整体替换原「共享知识库前置能力核验」：ima 六项能力核验退出，替换为 PostgreSQL 能力实测门禁。）**

M2.1 实施启动前，必须逐项核验 PostgreSQL 持久化架构具备以下能力。任一项未通过，均阻断实施。

1. **事务原子性**：EventRecord、TaskRecord、TaskProjection、IdempotencyRecord 和 Outbox 能够在同一事务中提交或整体回滚。
2. **任务级并发控制**：两个写者竞争同一任务序号时，数据库行锁和事务逻辑能够保证只有合法写者提交。
3. **唯一序号约束**：`UNIQUE(task_id, task_seq)` 能拒绝重复序号。
4. **幂等唯一约束**：相同幂等作用域不能产生重复业务事件。
5. **请求指纹校验**：相同键不同载荷必须拒绝；相同键相同载荷必须恢复原响应。
6. **事件追加保护**：普通应用角色无法 UPDATE/DELETE 已提交 EventRecord。
7. **投影一致性**：事件与 TaskProjection 同事务提交，投影可由事件历史重建。
8. **Outbox 一致性**：事件提交时 Outbox 同时存在，投递失败可重试且不重复生成事件。
9. **崩溃恢复**：事务提交前故障整体回滚；提交后响应丢失可用原幂等键恢复结果。
10. **备份与时间点恢复**：WAL、备份及 PITR 能够恢复权威事件历史。
11. **主节点 fencing**：主节点故障切换后旧主不能继续接受权威写入。
12. **历史回放**：可从完整 EventRecord 重建 TaskProjection，并验证序号、状态转换和幂等关系。
13. **证据引用一致性**：ima 对象上传成功而数据库事务失败时，产生可识别 orphan；已提交引用可核验。
14. **权限边界**：普通应用角色不能修改数据库约束、提升权限或篡改事件历史。

核验结论必须以真实运行证据登记，包括：

- 测试环境及数据库版本；
- 测试脚本；
- 执行命令；
- 退出码；
- 数据库查询结果；
- 日志；
- 故障恢复结果；
- 独立验证记录。

设计说明、模拟测试和自测声明不能替代真实运行证据。

本章定义的是未来实施门禁，不表示 PostgreSQL 已经部署或上述能力已通过实测。

## 第十二章：安全与可信性边界

**（新编修订稿——来源：设计稿 v0.3 第四章 4.3、第五章、第九章、第十六章；MASTER_PLAN M2 硬约束；本契约 6.6 规则 4 / 6.15 规则 10）**

1. **继承 M1 全量伪造威胁边界**：M1 防线只覆盖来源独立 + 快照内部一致两层；持完整重算能力的全量伪造不在防线内。M2 的门禁、回放、一致性校验均属于内部一致性机制——**内部一致性不等于外部可信性**。
2. **哈希一致性语义**：文件哈希一致只代表内容完整性校验一致，不代表事件或证据来源真实（设计稿 4.3）。
3. **回放语义**：replay_task 验证的是事件历史的内部一致（顺序、字段、转换、幂等一致），不能证明事件来源真实性（本契约 6.15 规则 10）。
4. **身份声明与认证主体一致性（H-030，第二轮修订）**：`actor_id` 是调用方的**身份声明**，必须与本次请求的**认证主体**一致；不得通过伪造 `actor_id` 获得他人权限（本契约 2.2）。认证边界细则：

   1. 认证主体必须由**经批准的认证机制**取得；不能默认登记身份即为经过认证的调用者。
   2. M1 Identity Registry 只负责身份登记、身份存在性与生命周期状态核验，**不负责证明请求来源真实**（经核对 M1 冻结契约 INTERFACE_CONTRACTS.md：其定义了 Identity Registry、身份登记、身份状态读取，未定义认证主体的取得机制）。
   3. `actor_id` 必须与认证机制提供的主体一致。
   4. 缺少有效认证主体时返回 `UNAUTHENTICATED`，fail closed，阻断相关实施；不得以登记身份默认放行。
   5. 不得将身份登记描述为已经实现不可伪造认证。
   6. 不引入未经批准的第二套身份体系。

   身份与权限的密码学保障（如密钥体系）为后续里程碑事项，须另行受控修订确立。
5. **终态与历史不可变**：CLOSED/CANCELLED 进入后不可重开、不可恢复；事件、执行、证据、验证、交付记录只追加不覆盖；纠错通过追加纠正事件完成。
6. **fail closed 原则**：无法确认写入结果、事件顺序、权限状态时，一律拒绝或返回结果未知，不得默认放行或报告成功（本契约 5.4/5.5）。
7. **外置完整性锚**：经库主裁定维持现状、申报为已知边界；若 M2 威胁模型升级，按 MASTER_PLAN 登记的架构倾向方案走正式修单，不在本契约范围内实现。

**v0.2 追加持久化安全边界：**

8. **PostgreSQL 事实源语义**：PostgreSQL 是 M2 事务事实源，但不自动证明操作者身份真实；认证主体仍须来自经批准认证机制。
9. **数据库管理员边界**：普通应用角色不得修改或删除已提交事件；数据库管理员级权限仍属于更高信任边界，必须由独立审计、备份和运维控制约束。
10. **镜像不构成锚**：PostgreSQL 事件镜像到 ima 的过程不构成外部可信锚。
11. **Outbox 语义**：Outbox 成功投递只证明镜像流程完成，不证明事件来源真实。
12. **fencing 要求**：PostgreSQL 主从切换必须有可验证 fencing；仅切换连接地址或服务发现记录不足以证明旧主已失去写入资格。
13. **全量伪造边界**：本方案不宣称解决拥有完整数据库管理员权限者的全量内部伪造威胁。

M1 全量伪造威胁边界保持不变。

## 第十三章：契约冻结与变更控制

**（v0.2 替换持久化相关条件。）**

1. **冻结条件**：契约须经架构 Agent 逐章复核、库主审阅通过后，方可进入新版本冻结。
2. **一致性前提**：本版本冻结前必须确认设计稿 v0.4 与契约 v0.2 的持久化语义一致。
3. **实测门禁关系**：PostgreSQL 实际能力验证属于 M2.1 实施启动门禁，不因契约冻结而自动通过。
4. **冻结后变更**：冻结后变更必须版本递增、登记修订历史，旧 tag 保留不动。
5. **新 tag 程序**：新 tag 必须在架构复核和库主确认后另行创建。
6. **受控修订范围**：新增错误码、事件类型、接口或持久化语义均须走受控修订。
7. **禁止回填**：不得在实施中私自扩展后回填契约。
8. **ima 条款退出**：ima 旧事实源条款不得在新契约中继续作为 M2 权威持久化约束。

## 第十四章：待确认事项（C-006 至 C-011）

**（v0.2 更新：C-009 由本次修订提出解决，其余保留。本节保留执行 Agent 新编归纳身份，编号及内容经架构确认后为权威版本。）**

| 编号 | 事项 | 当前处理 | 确认责任 |
|---|---|---|---|
| C-006 | 载荷指纹规范化算法 | 仍待确定；须明确 JSON 规范化、键顺序、数值、null、时间戳和 Unicode 处理 | 架构 Agent |
| C-007 | 幂等键格式与长度约束 | 保留待确定 | 架构 Agent |
| C-008 | task_id 与 event_id 生成规则 | 保留待确定 | 架构 Agent |
| C-009 | 状态投影存储与重建策略 | 本次修订明确：TaskProjection 存 PostgreSQL，与事件同事务更新；由 EventRecord 重建 | 本次修订提出解决，待架构复核 |
| C-010 | attempt_no 生命周期细则 | 保留待确定 | 架构 Agent |
| C-011 | 取消权限授权记录格式 | 保留待确定；授权记录必须可追溯并绑定 task_id | 架构 Agent |

C-009 不再保留"投影持久化位置未知"的旧问题。

其余开放项必须在对应功能实施前确认；C-006 必须在涉及幂等指纹的实现开始前确定，C-011 必须在取消授权机制实施开始前确定。

## 第十五章：交付与复核申明

**架构 Agent 交付声明**

本人作为《M2 接口契约 v0.2》的编制及架构责任方，确认本次受控修订以冻结契约 v0.1 为基线，依据库主 D6 决策，将 M2 任务台账、事件历史、幂等记录及状态投影的唯一权威事务事实源调整为 PostgreSQL。

ima 保留共享知识、证据文件、执行日志和异步事件镜像职责，不再承担 M2 事务事件的权威事实源职责。

本次修订保留原 15 个逻辑接口、M1 身份与路由边界、既有状态机、TASK_CANCEL 权限边界及 M1 全量伪造威胁边界。

本声明不表示 PostgreSQL 已部署，不表示数据库事务、并发控制、故障恢复或 fencing 已通过真实运行验证。

本声明不构成库主最终验收、契约冻结、M2.1 代码实施授权、生产资源开通授权或历史数据迁移授权。

架构复核提交基线：
a4cfe32c447c9b4d12fe21e80d3b8e9a05e85dae
（父提交：5a3e9e8c38a56bf2dd666ebedd02a47cb9b1be38；
复核对象：M2_DESIGN.md v0.4、M2_INTERFACE_CONTRACT.md v0.2）

架构复核结论：
不通过，退回定点修订。

复核问题：
H-D6-001：并发幂等请求缺少二次核验及冲突恢复路径。
H-D6-002：replay_task 未明确一致性快照的事务隔离级别。
H-D6-003：契约 5.3 重复定义 IdempotencyRecord 字段表。
H-D6-004：orphan 清理未防止进行中的证据登记事务竞态。
H-D6-005：设计稿 10 项、契约 14 项、MASTER_PLAN 12 项门禁未统一。
H-D6-006：RESULT_UNKNOWN 与 TRANSACTION_COMMIT_UNKNOWN 语义未明确区分。
H-D6-007：设计稿文件头重复保留 v0.1/v0.2 历史整合申明。
H-D6-008：TASK_BOARD、MASTER_PLAN 尚未同步本次交付状态。

复核边界：
本次不通过结论仅针对上述提交基线。
修订后必须以新的提交 SHA 重新进行架构复核。
本结论不构成库主最终批准、设计冻结、M2.1 实施授权或数据库部署授权。

签署责任：架构 Agent
日期：2026-12-07

（定点修订登记，执行 Agent：上述复核意见由执行 Agent 按 H-D6-001~008 完成修订并提交 d0aaa0f；架构第二轮复核记录如下。）

### 第二轮架构复核记录（2026-12-07）

复核提交基线：
d0aaa0fc6c936323d9b36f675e66705f4f5dff23

父提交：
a4cfe32c447c9b4d12fe21e80d3b8e9a05e85dae

复核范围：
M2_DESIGN.md v0.4
M2_INTERFACE_CONTRACT.md v0.2
相关项目台账。

架构复核结论：
技术修订通过。

H-D6-001 至 H-D6-007：
全部通过。

H-D6-008：
TASK_BOARD、MASTER_PLAN、HANDOFF_LOG
已同步本轮修订状态。
本轮架构复核结论补充登记于本节。

架构裁定：
M2_DESIGN v0.4 与 M2_INTERFACE_CONTRACT v0.2
技术内容通过架构复核，允许提交库主最终审阅。

本结论不构成库主最终批准，
不构成新设计基线或契约基线冻结授权，
不构成 M2.1 代码实施或数据库部署授权。

签署责任：架构 Agent
复核基线：d0aaa0f
日期：2026-12-07

签署责任：架构 Agent。

---

执行 Agent 入库申明：本 v0.2 由执行 Agent 按架构交付差异稿程序化整合（2026-12-07，403 代提交）：3.6/5.3—5.7/6.6/6.15/第八章/第九章/第十章/第十一章/第十二章/第十三章/第十四章/第十五章按差异稿替换或补充，其余章节保持 v0.1 原文语义；原第九至十五章的新编修订身份继续保留，不将执行 Agent 新编内容伪装成原始架构原文。整合后须经架构差异复核。M2.1 未授权。

## 修订历史

### v0.2 受控修订候选稿（2026-12-07）

依据库主 D6 决策，对 v0.1 契约进行 PostgreSQL 权威事务持久化修订。

主要修订：

1. 第三章 3.6：事件权威存储从 ima 转为 PostgreSQL。
2. 第五章 5.3—5.5：幂等记录、请求指纹及超时恢复统一使用 PostgreSQL。
3. 第五章 5.7：明确 TaskRecord 行锁、序号分配及唯一约束。
4. 第六章 6.6：证据对象与权威元数据分离。
5. 第六章 6.15：回放权威来源改为 PostgreSQL。
6. 第八章：增加数据库不可用、提交结果未知和证据对象不可用错误语义。
7. 第九章：统一写入流程改为 PostgreSQL 事务及 Outbox 原子登记。
8. 第十章：增加持久化实施边界。
9. 第十一章：ima 六项前置能力核验整体替换为 PostgreSQL 能力实测门禁。
10. 第十二章：补充数据库管理员权限、fencing 和可信性边界。
11. 第十三章：修正冻结与实施门禁的关系。
12. 第十四章：C-009 投影存储位置及重建策略明确为 PostgreSQL。
13. 第十五章：重新形成 v0.2 架构交付声明。

旧冻结 tag `m2-contract-v0.1` 保留不动。

本稿待架构复核及库主最终确认。未经确认，不得创建新冻结 tag，不得启动 M2.1 代码实施。

### v0.2 定点修订（2026-12-07，架构复核 H-D6-001~008）

架构对提交基线 a4cfe32 复核结论「不通过，退回定点修订」；执行 Agent 按复核意见完成修订：

1. H-D6-001：5.4 新增第 10 条并发二次核验与冲突恢复规则；5.7 加入幂等预检、锁内二次核验及 create_task 唯一约束冲突恢复路径；9.1 流程顺序统一并新增第 8/11 步；9.2 补 create_task 冲突恢复路径。与设计稿 4.3/4.6 顺序一致。
2. H-D6-002：6.15 第 4 条明确只读 `REPEATABLE READ` 快照，事件读取、完整性校验、幂等核验同一快照，快照无法建立 fail closed。
3. H-D6-003：删除 5.3 重复的 IdempotencyRecord 字段表，保留一份完整定义。
4. H-D6-004：6.6 增加证据登记租约（UploadIntent，UPLOADING/REGISTERED/UNCONFIRMED/ABANDONED）；orphan 清理须同时排除已提交引用与有效登记操作；提交结果未知禁止清理。
5. H-D6-006：第八章明确 `TRANSACTION_COMMIT_UNKNOWN`（数据库提交阶段不确定）与 `RESULT_UNKNOWN`（其他结果未知，通用码）的适用范围；5.4 第 7 条、5.5 情况 D、9.1 末条同步。
6. H-D6-008：第十五章登记架构复核记录（基线 a4cfe32，不通过）；TASK_BOARD/MASTER_PLAN/HANDOFF_LOG 同步。

H-D6-005（门禁统一 14 项）与 H-D6-007（设计稿文件头去重）在设计稿与 MASTER_PLAN 中处理。

修订后须以新提交 SHA 重新进行架构复核。
