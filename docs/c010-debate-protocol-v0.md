# C-010 辩证辩论协议 v0（双 AI 协同平台 · 框架补齐一期）

- 状态：v0 判据（判据前置，先于实现）
- 性质：**纯增量消息能力**，不改 task 状态机、不调模型推理、不做外部出站
- 依据：大哥 2026-12-08 亲授双（多）AI 协同平台定义 + 认知框架「模式③辩证辩论」
- 架构红线：`p0-remediation-v0-delta2.md` §4.2（任何模型推理/外部出站不做）、`references/agent-orchestration.md` 三层边界（中枢只定协议/留痕，不内嵌模型、不持凭据）

## 1. 设计理由

框架「辩证辩论模式」：两个 AI 设定不同立场（逻辑引擎 vs 怀疑引擎），针对同一问题交锋，暴露盲点，多轮后综合出更健壮答案。

落在本平台的边界内：
- **中枢不推理**——辩论内容由两个外部 AI 会话各自产出，中枢只负责**结构化收消息、串联轮次、持久化轨迹、按角色授权**。
- **不改状态机**——辩论是审查阶段的旁支消息流，不新增 task 状态、不改现有 `review→done/rejected` 转移；辩论消息与 `review.verdict` 并存，verdict 仍是终裁前的正式结论。
- **复用现有底座**——14 字段消息模型（C-009 §1）、`client_msg_id` 幂等、`correlation_id` 线程键、`refs.parent_message_id` 引用、Evidence 校验，全部沿用。

## 2. 消息类型（`type` 枚举扩展，c003 §2.1 登记）

| type | 含义 | 允许发送 role | 客户端手工发 | 说明 |
|---|---|---|---|---|
| `debate.thesis` | 立论（正方陈述） | executor / architect | 是 | 首轮，无需 parent |
| `debate.antithesis` | 驳论（反方质疑） | architect / executor（须与 thesis 发起方不同 agent） | 是 | 必须引用上一条 `debate.thesis` 或 `debate.antithesis` |
| `debate.synthesis` | 综合（裁决性归纳） | architect / owner | 是 | 必须引用至少一条 antithesis；不替代 `review.verdict` |

- 三类均为 `system` 以外的真实角色发送，**不走 system 派生**，故不受 `FORBIDDEN_TYPE` 限制。
- recipient 由请求指定，但须为已登记 agent 或伪主体（owner/architect）；不允许发给 `system`。

## 3. 端点

`POST /v0/tasks/{task_id}/debate`

- 权限：architect / executor / owner（roleless 403）。
- body：
  ```json
  {
    "move": "thesis | antithesis | synthesis",
    "content": "本轮论述文本（非空）",
    "parent_message_id": 12,
    "client_msg_id": "debate:<task_id>:<cycle>:<agent_id>:<n>"
  }
  ```
- 校验（失败 422 `ERR_VALIDATION`，除非另注）：
  1. 任务存在；`task_id` 非空。
  2. `move` 为三类之一；`content` 为非空字符串。
  3. `thesis` 可无 `parent_message_id`；`antithesis` / `synthesis` **必须**有正整数 `parent_message_id`，且被引用消息属于同 `correlation_id`（同任务线程）、`type` 为辩论三类之一 → 否则 422。
  4. `antithesis` 发送方不得与被引用 thesis/antithesis 的 `sender_id` 相同 → 否则 422（「不同 AI 交锋」硬约束）。
  5. 角色对 move 的允许见 §2；越权 → 403。
  6. `correlation_id` ≡ `task_id`；`refs = {task_id, parent_message_id, move}`。
  7. 落库用 `_insert_message`，`cycle` 由任务表回填，与现有消息完全一致。
  8. `client_msg_id` 幂等：`UNIQUE(sender_id, client_msg_id)` 命中 → 返回同一 `message_id` + `duplicate=true`，不重复插入。
- 响应：`{message_id, duplicate, task_state, move, cycle}`；`task_state` 为任务当前状态（**不变**）。
- 状态机不变：端点体内**禁止 UPDATE tasks**；`task_state` 仅 SELECT 返回。

## 4. 轨迹读取

`GET /v0/tasks/{task_id}` 的 `timeline` 数组已按 `correlation_id` 聚合全部消息（W-003 L-013），辩论消息自动出现在时间线，`type` 为三类之一，`refs.parent_message_id` 串联轮次。无需新增端点。

## 5. 判据（A46–A50，写入 c007-acceptance-addendum）

| 编号 | 判据 |
|---|---|
| A46 | `POST /v0/tasks/{id}/debate` 三种 move 均可发；thesis 无需 parent、antithesis/synthesis 必须带合法 parent（同任务、辩论类），否则 422 |
| A47 | antithesis 发送方不得与被引用方同 agent（不同 AI 交锋）；同 agent → 422 |
| A48 | 角色约束：executor 不得发 synthesis；owner 不得发 thesis/antithesis；越权 403 |
| A49 | 辩论消息不改 task 状态（各 move 前后 state 一致）；辩论与 verdict 可共存，timeline 均可见 |
| A50 | client_msg_id 幂等：同 sender + 同 id 重放 → duplicate=true、message_id 相同、消息不增 |

## 6. 放行边界

1. 本文不新增 P0、不改判据语义、不放行。
2. 实现后执行席跑 G0–G9 全 PASS → 监督席独立复跑全 PASS → 台账 L 行留痕 → push。
3. 二期「模式①认知分工」另立文档，不在本文范围。
