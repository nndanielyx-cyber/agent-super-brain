# C-011 认知分工协议 v1（双 AI 协同平台 · 框架补齐二期）

- 状态：**v1 判据**（判据前置，先于实现；2026-12-09 维护者裁定 4 项全采纳推荐落法）
- 性质：**声明式认知画像登记 + 结构化融合消息流**；不改 task 状态机、不调模型推理、不做外部出站、不持凭据
- 依据：大哥 2026-12-08 亲授双（多）AI 协同平台定义 + 认知框架「模式①认知分工（左脑/右脑）」
- 架构红线：`p0-remediation-v0-delta2.md` §4.2（任何模型推理/外部出站不做）、`references/agent-orchestration.md` 三层边界（统一协议层不内嵌模型、不持凭据）

## 1. 核心矛盾与落法

框架要求「逻辑脑低温严谨 + 创意脑高温发散 + 融合器裁决」。但本平台中枢**不是推理层**——温度是模型调用参数，属外部 AI 会话；中枢只定协议与留痕。

因此二期不是「中枢跑两个温度的推理」，而是把认知分工**降维成协议可承载的三件事**：

| 框架概念 | 平台落法（红线内） | 谁真正执行 |
|---|---|---|
| 左脑（低温逻辑） | 消息声明 `cognitive.style=logic` + 声明温度值 | 外部 AI 会话（自带低温配置推理） |
| 右脑（高温创意） | 消息声明 `cognitive.style=creative` + 声明温度值 | 外部 AI 会话（自带高温配置推理） |
| 融合器（胼胝体） | 结构化 `cognitive.fusion` 消息，须引用 logic 与 creative 双方产出 | 外部 AI 会话（architect/owner 裁决），中枢只串联留痕 |

**关键**：中枢不设温度、不起模型、不判融合结论对错——只登记「谁声明了什么认知风格、谁引了谁的产出做融合」，供审计与回放。

## 2. 认知画像（正交于职能角色）

- 现有 `architect` / `executor` 是**职能角色**（架构审查 / 执行），保持不变——这是上次纠错的教训，不重定义。
- 认知风格是**正交维度**，作为消息级声明附在 `payload_json.cognitive`，不新增 DB 列、不改 schema：

```json
"cognitive": {
  "style": "logic | creative | fusion",
  "temperature_declared": 0.2,
  "prompt_stance": "事实核查 / 横向发散 / 综合裁决（文本声明，非系统提示词）",
  "owner_agent_id": "workbuddy-win"
}
```

- `temperature_declared` 是**审计声明值**，中枢不校验合理性、不据此调参；真实温度由外部会话自持。

## 3. 消息类型（`type` 枚举扩展，c003 §2.1 登记）

| type | 含义 | 允许 role | 认知风格约束 |
|---|---|---|---|
| `cognitive.logic` | 逻辑脑产出（低温声明） | executor / architect | 须声明 `style=logic` |
| `cognitive.creative` | 创意脑产出（高温声明） | executor / architect | 须声明 `style=creative` |
| `cognitive.fusion` | 融合裁决（引用双方产出） | architect / owner | 须同时引用 1 条 logic + 1 条 creative，且非同一 agent 产出 |

- 与一期 `debate.*` 并存：辩论是「立场对抗」，认知分工是「风格分工」，两类轨迹都在 `GET /v0/tasks/{id}` 的 timeline 聚合可见。
- 不走 system 派生（真实角色发送，不受 `FORBIDDEN_TYPE` 限制）。

## 4. 端点

`POST /v0/tasks/{task_id}/cognition`

- 权限：architect / executor / owner（roleless 403）。
- body：
  ```json
  {
    "move": "logic | creative | fusion",
    "content": "本轮认知产出文本（非空）",
    "cognitive": {"style": "logic|creative|fusion", "temperature_declared": 0.2, "prompt_stance": "..."},
    "refs": [35, 36],
    "client_msg_id": "cog:<task_id>:<agent_id>:<n>"
  }
  ```
- 校验（失败 422 `ERR_VALIDATION`，越权 403）：
  1. `move` 三类之一；`content` 非空；`cognitive.style` 须等于 `move`（fusion 例外见下）。
  2. `logic` / `creative` 无 refs 要求。
  3. `fusion` 须 `refs` 恰好引用 2 条同任务消息：一条 `cognitive.logic` + 一条 `cognitive.creative`，且两者 `sender_id` 不同（「不同 AI 分工」硬约束）。
  4. role 约束：`fusion` 仅 architect / owner；`logic`/`creative` 仅 executor / architect。
  5. `correlation_id ≡ task_id`；`refs` 落 `refs_json.parent_message_id` 首项 + `payload_json.cognitive`。
  6. `client_msg_id` 幂等（`UNIQUE(sender_id, client_msg_id)`）。
  7. 端点体内**禁止 UPDATE tasks**；`task_state` 仅 SELECT 返回。
- 响应：`{message_id, duplicate, task_state, move, mode, cycle}`（`move`/`mode` 同值，双字段兼容 timeline 与 G11 判读）。

## 5. 判据（A51–A55，待转 c007）

| 编号 | 判据 |
|---|---|
| A51 | `logic` / `creative` 两类消息可发，认知画像随消息落库可查 |
| A52 | `fusion` 须同时引用 1 条 logic + 1 条 creative，缺一/同类/同 agent → 422 |
| A53 | 角色约束：executor 不得 fusion；owner 不得 logic/creative；越权 → 403 |
| A54 | 认知消息不改 task 状态（各 move 前后 state 一致）；与 debate/verdict 可共存，timeline 均可见 |
| A55 | 中枢零模型调用、零外部出站（mock 断言：端点无 HTTP 出站、无推理 API 调用） |

## 6. 与一期的边界

- 一期 `debate.*`（立场对抗）+ 二期 `cognitive.*`（风格分工）是两条独立旁路消息流，互不替代，均不改状态机。
- 二者都**不等于**「同一窗口同时在线自由对话」——那是平台形式层，当前实现仍是异步编排。此点须向维护者如实保留，不伪装达标。

## 7. 维护者裁定（2026-12-09 00:22，4 项全采纳推荐）

1. **语义**：消息级正交标签（不动 architect/executor 职能角色）✓
2. **融合器**：外部 AI 会话裁决（architect/owner），中枢只留痕 ✓
3. **温度登记**：仅审计声明，不校验、不调参 ✓
4. **门禁**：新增 G11（A51–A55）接入 run_gates，照 G9 口径 ✓

裁定落地。v1 判据生效，进入实现（端点 + G11 门禁），仍不改状态机、不调模型、不外部出站。
