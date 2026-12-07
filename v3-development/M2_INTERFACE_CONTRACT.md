# M2 接口契约 v0.1

- 项目：BrainHub / 超级大脑 v3.0
- 契约版本：v0.1
- 对应设计基线：M2 执行与交付架构设计稿 v0.3
- 逻辑接口数量：15
- 编制责任：架构 Agent
- 审批责任：库主
- 日期：2026-12-07
- 状态：架构草案，待架构自审、库主审阅及正式冻结
- 实施状态：M2.1 尚未授权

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

所有有效事件必须进入共享知识库对应任务的事件记录集合。

状态投影只能从事件历史派生。

投影失败不得删除已持久化事件。

事件写入失败不得返回成功。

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

该记录属于共享知识库中的持久化业务操作记录，不构成第二套任务事实源。

任务状态仍以 EventRecord 为唯一历史依据。

### 5.4 幂等与事件追加一致性

幂等记录、业务记录和对应事件必须具有可验证的一致性。

服务端必须保证：

1. 同一幂等作用域不能并发完成两次。
2. 幂等键占用和业务事件追加不能出现不可恢复的分离。
3. 事件追加成功后，必须能恢复对应操作结果。
4. 事件追加失败，不得留下已完成的成功操作记录。
5. 服务端崩溃恢复后，不能把已成功操作误判为未执行。
6. 不能确认提交结果时，必须返回结果未知或阻断，而非成功。

如果底层共享知识库不能提供满足要求的一致性机制，必须阻断相应实施，不得依赖普通内存缓存代替持久化保证。

### 5.5 写入超时后的结果恢复（C-004）

调用方遇到超时，必须：

1. 保留原接口名称。
2. 保留原任务标识。
3. 保留原操作者身份。
4. 保留原幂等键。
5. 保留完全相同的业务载荷。
6. 使用原幂等键重试，不得生成新键盲目重试。

服务端处理流程：

**情况 A：原操作已完成**

- 查找持久化幂等记录。
- 校验载荷指纹一致。
- 读取原事件和关联业务记录。
- 恢复原始响应快照。
- 返回原操作结果。
- `replayed=true`。
- 不重复追加事件。

**情况 B：原操作尚未提交**

- 在可靠的幂等占用机制下重新执行。
- 重新校验身份、权限和状态。
- 使用原幂等键完成操作。
- 追加事件并保存结果。

**情况 C：操作正在执行**

- 返回 `OPERATION_IN_PROGRESS`。
- 调用方使用原幂等键稍后重试。
- 不允许创建第二个并行操作。

**情况 D：无法确认原操作是否提交**

- 返回 `RESULT_UNKNOWN`。
- 标记为不可确认。
- 不得报告成功。
- 不得以新幂等键重新发起相同操作。
- 必须先通过完整事件历史和持久化幂等记录完成核对。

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

服务端在追加事件前比较：

`expected_task_seq == 当前最新 task_seq`

不一致时拒绝操作，返回 `TASK_SEQUENCE_CONFLICT`。

服务端不得自动覆盖较新的任务状态。

并发顺序控制必须由持久化层或可靠的原子协调机制提供，不能仅依赖客户端时间戳。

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

1. 必须有唯一证据 ID。
2. 文件名、版本、大小、摘要和存储引用必须完整。
3. 存储引用必须能够被授权读取。
4. 摘要一致不代表来源真实。
5. 文件版本更新必须产生新的证据记录。
6. 不得覆盖旧证据。
7. 不得登记无法核实的文件作为已验证证据。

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

**用途：**读取完整事件历史并重建任务状态。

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

1. 只允许读取，不允许修改事件。
2. 按 `task_seq` 顺序读取完整事件历史。
3. 验证事件顺序、字段完整性和状态转换合法性。
4. 检查首事件 C-003 约束。
5. 检查事件幂等键与操作记录的一致性。
6. 根据事件历史重建当前状态投影。
7. 若发现缺失、重复、冲突或无法确认的事件，必须明确报告。
8. 不允许跳过异常事件后宣称回放成功。
9. 不允许把重建投影反向写入事件历史。
10. 回放不能证明事件来源真实性。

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
| RESULT_UNKNOWN | 操作结果无法确认 | 必须先核对 |
| IDEMPOTENCY_RECORD_MISSING | 原操作记录缺失 | 阻断并调查 |
| TASK_EVENT_HISTORY_INCOMPLETE | 事件历史不完整 | 阻断 |
| EVENT_SEQUENCE_INVALID | 事件序号异常 | 阻断 |
| EVENT_SCHEMA_INVALID | 事件结构异常 | 阻断 |
| EVENT_APPEND_FAILED | 事件追加失败 | 核对后决定 |
| EVENT_ORDER_UNCONFIRMED | 事件顺序无法确认 | 阻断 |
| PROJECTION_REBUILD_FAILED | 投影重建失败 | 可在修复后重建 |
| KNOWLEDGE_STORE_UNAVAILABLE | 共享知识库不可用 | 可在恢复后重试 |
| PERSISTENCE_CAPABILITY_MISSING | 持久化能力缺失 | 阻断 |

---

## 修订申明（第九至十五章，2026-12-07）

> **新编修订稿申明（执行 Agent，2026-12-07，库主授权）**：架构 Agent 交付的第九至十五章原文经库主与架构双侧核实确认无法恢复（WritingBlock 63821 正文不可读取，转发与两侧会话记录均止于第八章）。经库主授权（2026-12-07 12:36「你自己能否安排」），由执行 Agent 依据已冻结设计文件编制本章之后内容，明确标记为**新编修订稿，非原文恢复**。编制依据：M2 设计稿 v0.3（tag m2-design-baseline-v0.3 @ 9138b59）与本契约前八章（原样入库 @ 3b261fe）；不引入前述文件之外的新设计原则。第九至十五章须经架构 Agent 逐章复核：确认、修订或重编均可；架构复核通过前不冻结契约。第十五章交付声明位置保留给架构 Agent 本人填写。

---

## 第九章：接口写入统一执行流程

**（新编修订稿——来源：本契约 2.2/2.3/3.5/4.2/5.4/5.5/5.7 及设计稿 v0.3 第四章/第八章）**

所有写接口必须在返回任何响应前，按以下顺序完整执行校验与写入流程。任一步失败即终止并返回对应错误码，不得跳步，不得在失败后返回成功。

1. **版本校验**：`api_version` 必须匹配当前 M2 接口版本；不匹配返回 `UNSUPPORTED_API_VERSION`。
2. **身份认证与登记校验**：`actor_id` 必须与经过认证的实际调用身份一致；未登记、已退役、已阻断身份分别返回 `IDENTITY_NOT_REGISTERED`、`IDENTITY_RETIRED`、`IDENTITY_BLOCKED`。
3. **幂等记录查询（仅查询与分类，不得返回业务结果）**：按 5.1 作用域查询持久化 IdempotencyRecord，仅作分类标记——命中且载荷指纹一致→标记为「原操作重放候选」（H-028：本步不得返回任何原操作业务结果，重放返回见第 6 步）；命中但载荷不同→返回 `IDEMPOTENCY_KEY_REUSED`；操作进行中→返回 `OPERATION_IN_PROGRESS`；无法确认提交状态→按 5.5 情况 D 返回 `RESULT_UNKNOWN`。
4. **权限校验（当前权限持续有效）**：按第七章权限矩阵校验接口权限与额外约束（含 TASK_CANCEL 任务级授权、验证独立性）；校验对象是**当前请求时刻**调用者的权限——历史操作成功不意味着当前权限仍然有效；不足返回 `PERMISSION_DENIED` 或对应专项错误码。
5. **任务与状态校验**：除 `create_task` 外（见下方创建流程），`task_id` 必须存在（否则 `TASK_NOT_FOUND`）；当前状态必须允许目标转换（第四章 4.2，否则 `INVALID_STATE_TRANSITION` 或 `STATE_CONFLICT`）；BLOCKED 恢复必须满足 4.3 全部验证条件。
6. **原操作重放返回**：第 3 步标记为重放候选且第 4 步权限校验通过时，按 5.5 情况 A 返回原结果（`replayed=true`，含原 response_snapshot）。重放**不得**重新执行状态转换校验与事件追加——原操作可能已改变任务状态，重放与新操作执行必须严格区分；当前调用者无权访问该操作或任务时，一律 `PERMISSION_DENIED`，不得返回原业务结果。
7. **并发顺序校验**：`expected_task_seq` 必须等于当前最新 `task_seq`，否则返回 `TASK_SEQUENCE_CONFLICT`（5.7）。
8. **幂等占用登记**：在可靠一致性边界内登记幂等键占用（5.3/5.4）；占用与后续事件追加不得出现不可恢复的分离。
9. **事件构造与追加**：按第三章构造 EventRecord（14 字段齐全、task_seq 严格递增、previous_status/new_status 记录真实前后状态）；追加失败返回 `EVENT_APPEND_FAILED`，不得更新成功状态。
10. **结果记录持久化**：写入/更新 IdempotencyRecord（含 response_snapshot，满足 5.6 原操作结果恢复要求）；失败时不得留下已完成的成功操作记录（5.4）。
11. **响应返回**：按 2.3 统一结构返回；`task_seq`、`event_id` 必须与已持久化事实一致；任何无法确认写入结果的情形必须 fail closed（5.4 第 6 条）。

只读接口（replay_task）不执行第 3、8、9、10 步，但必须执行身份、权限与任务存在性校验。

### 9.1 create_task 创建流程（H-029）

`create_task` 不适用第 5 步任务存在性校验，必须走以下专属创建流程：

1. 调用时不存在 `task_id`；不要求预先提供，`TASK_NOT_FOUND` 校验不适用。
2. 使用创建接口专属幂等作用域（2.2 补充约束第 5 条：`(interface_name, actor_id, idempotency_key)`）。
3. `task_id` 由服务端生成（6.1 规则 4）。
4. 任务记录、首个事件（`task_seq=1`，满足 C-003）与幂等结果记录必须原子性建立；三者不得出现部分成功的中间状态。
5. 创建流程同样必须执行第 1—4 步（版本、身份、幂等查询、权限校验），重放返回同样遵守第 6 步。
6. **expected_task_seq 豁免（H-029 第二轮补充）**：`create_task` 不适用第 7 步既有任务的 `expected_task_seq` 校验——创建前不存在任务，无可比较的最新 task_seq；创建并发唯一性由创建专属幂等作用域与可靠原子创建机制保证（本条 2/4），首事件 `task_seq` 固定为 `1`。第五章 5.7 的适用范围相应限定为「除 `create_task` 外改变任务状态的写接口」。

## 第十章：M2 分阶段接口实施边界

**（新编修订稿——来源：设计稿 v0.3 第十四章 M2.1—M2.4、第十六章；本契约 1.3）**

1. **M2.1（任务状态与事件台账）**：只实现 create_task、assign_task、accept_task、update_execution、cancel_task、replay_task 六接口及任务记录、状态机、事件追加、状态投影、历史回放、幂等控制。submit_receipt、record_evidence、start_verification、submit_verification 属 M2.2/M2.3 范围，M2.1 不得提前实现。**M2.1 仅实现本阶段已授权接口所覆盖的状态转换；尚未交付的后续阶段状态转换不得通过其他接口、内部写入或模拟事件提前实现。**
2. **M2.2（执行回执与证据管理）**：实现 submit_receipt、record_evidence 及执行记录、尝试记录、证据元数据、共享知识库文件引用、文件完整性检查。
3. **M2.3（验证门禁）**：实现 start_verification、submit_verification 及风险分级、G0—G3 门禁、独立验证机制、失败退回机制、验证记录。
4. **M2.4（交付与验收闭环）**：实现 create_delivery、submit_delivery、review_delivery、accept_delivery、close_task 及交付清单、交付版本管理、技术审查、库主最终验收、归档和关闭、全流程回放。
5. **阶段推进门禁**：每个子阶段必须经过——架构设计 → 契约冻结 → 执行实施 → 独立验证 → 架构复核 → 库主验收；前一阶段未验收，不得自动进入下一阶段。
6. **范围红线**：本契约 1.3 所列不实现能力（AI 自主组队、多模型自动仲裁、跨平台执行调度、自动选择执行 Agent、外部可信锚、M1 Runtime 改造、第二套身份或路由体系）在任何子阶段均不得以接口形式变相实现。
7. **M1 隔离**：不得修改 M1 接口契约 v0.9 或 M1 runtime 来迁就 M2 实现。

## 第十一章：共享知识库前置能力核验

**（新编修订稿——来源：设计稿 v0.3 第四章 4.2 R-002 六项前置核实；本契约 3.6/5.4）**

M2.1 实施启动前，必须逐项核实共享知识库（ima）具备以下全部能力；任一项缺失即登记能力缺口（返回 `PERSISTENCE_CAPABILITY_MISSING`）并阻断实施，不得以本地文件、第二数据库或普通内存缓存替代，不得宣称已实现事件可靠持久化：

1. **事件持久化能力**：事件可写入并可靠存储。
2. **追加保护能力**：已写入事件不可被原位修改或删除。
3. **并发顺序控制能力**：并发写入下事件顺序可确定。
4. **写入成功回执能力**：每次写入后能获得明确、可核验的写入成功回执；无回执一律视为写入失败。
5. **完整事件历史读取能力**：能按 task_id 读取全部已持久化事件，不遗漏、不截断。
6. **事件恢复能力**：能依据读取的完整事件历史重建状态投影。

除上述六项外，支撑 5.4/5.5 的实施还须核实：**幂等记录、业务记录与事件追加处于可靠一致性边界**（幂等键占用与事件追加不可分离；崩溃恢复后不把已成功操作误判为未执行；response_snapshot 可持久化并可恢复）。该项与六项能力同等为实施前置条件。

核实结论必须以真实运行证据（操作 + 退出码 + 读取回显）登记，不得以「契约已规定」代替能力验证。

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

## 第十三章：契约冻结与变更控制

**（新编修订稿——定位：**新编治理建议**，待架构 Agent 与库主确认后生效；非既有制度文件的逐项转录。其中冻结流程与 tag 纪律参照 BrainHub 已实际执行的 M1/M2 基线冻结操作惯例，但正式制度依据须架构与库主确认。）**

1. **冻结条件**：契约须同时满足——①架构 Agent 逐章复核通过（含本新编修订稿）；②库主审阅通过；③ima 前置能力核验**计划**确认（第十一章）。三者齐备后以 git tag 冻结（建议命名 `m2-contract-v0.1`，指向冻结提交；tag 名为建议，待库主确认）。
2. **计划确认与真实验证的关系**：第十一章能力核验**计划确认**仅作为契约冻结条件；**真实能力验证**（以真实运行证据登记）仍是 M2.1 实施启动条件。两者不可互相替代——计划确认不证明能力存在，真实验证不豁免计划确认。
3. **冻结后变更**：冻结契约不得原位修改。变更必须走受控修订——版本号递增、修订历史登记（修订人/授权依据/变更范围）、旧 tag 保留不动、新 tag 待复核与库主确认后另行创建。
4. **契约与设计稿的一致性维护**：契约不得与设计稿 v0.3 冲突；设计稿修订时受影响契约条款必须同步受控修订，并注明对应设计稿版本。
5. **错误码与事件类型扩展**：新增错误码、事件类型、接口属于契约变更，须走受控修订；不得在实施中私自扩展后回填。
6. **实施阶段契约修订**：M2.1—M2.4 实施中发现的契约缺陷，必须先登记（HANDOFF_LOG + TASK_BOARD），经架构确认修订方案后按第 3 条流程修订，不得边实施边私改契约。

## 第十四章：待确认事项（C-006 至 C-011）

**（新编修订稿申明：原 C-006~C-011 内容随 WritingBlock 63821 一并不可恢复。本节为执行 Agent 依据设计稿 v0.3 与契约前八章归纳的开放点清单，编号沿用 C-006~C-011；架构复核时应逐项确认、增删或重编，复核结论视为该节权威版本。）**

| 编号 | 事项 | 说明 | 确认责任 |
|---|---|---|---|
| C-006 | 载荷指纹规范化算法 | 5.2 要求「实现前确定」：JSON 键序、null/空值归一、时间戳格式等规范化细则 | 架构 Agent |
| C-007 | 幂等键格式与长度约束 | 幂等键是否限定字符集/长度/前缀规范（现仅约束作用域与唯一性） | 架构 Agent |
| C-008 | task_id 与事件 ID 生成规则 | 服务端生成标识的具体格式（2.1 仅约定不透明字符串） | 架构 Agent |
| C-009 | 状态投影存储与重建触发策略 | 投影持久化位置、重建时机（每次读取重建 vs 事件后更新）、与 4.1 逻辑目录的映射 | 架构 Agent |
| C-010 | attempt_no 生命周期细则 | 跨 REJECTED 重试链的尝试序号连续性、BLOCKED 恢复是否延续 attempt_no | 架构 Agent |
| C-011 | 取消权限授权记录格式 | TASK_CANCEL 授权记录的字段与存储位置（7.1 要求可追溯、覆盖具体 task_id，格式未定） | 架构 Agent |

以上事项均不得阻塞契约冻结评审本身，但必须在对应 M2.x 子阶段实施前确认完毕。架构复核要求（2026-12-07）：①本节保留**执行 Agent 新编归纳**身份，编号沿用不视为原始架构决策，编号及内容经架构确认后为权威版本；②C-006 必须在涉及幂等指纹的实现开始前确定；③C-011 必须在取消授权机制实施开始前确定。

## 第十五章：交付与复核申明

**架构 Agent 交付声明**

本人作为《M2 接口契约 v0.1》的编制及架构责任方，确认已对本契约第一至第十四章进行架构复核。本轮复核确认：第五章 5.7 与第九章 9.1 关于 `create_task` 的 `expected_task_seq` 豁免规则已完成一致性修订；H-028、H-029、H-030 对应问题均已完成本阶段架构复核。本契约仍属于待库主最终审阅的架构草案。共享知识库持久化、原子一致性及幂等结果恢复等能力，仍须按契约要求进行实际技术核验，不得将契约规定视为底层能力已经实现。本声明不构成库主验收，不构成契约冻结，不构成 M2.1 实施授权，也不改变 M1、Runtime 或既有设计基线的冻结边界。

架构复核提交基线：`cc08e33`

架构复核结论：第四轮通过

签署责任：架构 Agent

---

执行 Agent 入库申明：第九至十五章为 2026-12-07 新编修订稿（库主授权，编制依据与来源已逐章标注），前八章保持 3b261fe 原样入库内容不变。架构经四轮独立复核（3b261fe 一致性复核 → 0b81f63 逐章复核 → 2775194 第二轮 → cc08e33 第四轮通过），以上架构 Agent 交付声明由架构提供全文、执行 Agent 原样入库。本契约待库主最终审阅，审阅通过后进入契约冻结流程。M2.1 未授权。
