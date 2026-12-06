# T003_DESIGN — 调度运行时任务路由设计（v0.7）

> 来源：架构 Agent 设计稿（HANDOFF_LOG H-003）；v0.2 并入 H-006；v0.3 并入 H-008；v0.4 并入 H-013；v0.5 并入 H-015；v0.6 并入 H-017；v0.7 并入 H-019 最终收尾（2026-12-07，执行 Agent）。
> **状态：设计已获架构 Agent 批准（H-021）+ 库主最终确认（2026-12-07），正式批准进入 M1 实施阶段**。实施依据：契约（IC-001 / IC-002 v0.9，已冻结）。

## 1. 目标

建立一个轻量、可验证、可回放的调度引擎，完成「登记 → 路由 → 派发 → 执行 → 回执 → 审查 → 验收」完整闭环。不做复杂的多 Agent 自主协商。

## 2. 核心流程

```
任务输入（task_id、类型、能力要求、约束）
  → 任务解析器（识别类型与阶段）
  → 身份台账读取器（取最新有效身份与路由规则）
  → 路由决策引擎（身份匹配、约束检查、优先级）
      ├─ 匹配成功 → 派发记录
      └─ 匹配失败 → blocked 并记录原因
  → 执行与审查（执行 Agent → 架构 Agent → 库主验收）
  → 回执写入台账（结果、退出码、证据、状态变更）
```

## 3. 六模块职责（职责分离）

| 模块 | 职责 |
| --- | --- |
| Task Parser | 解析任务输入 |
| Identity Registry | 读取身份台账（按契约判定算法取最新有效记录） |
| Route Resolver | 计算任务路由 |
| Constraint Validator | 验证身份与任务约束 |
| Dispatch Manager | 生成派发记录 |
| Receipt Manager | 接收并记录回执 |

**数据源（唯一事实源）**：身份记录与路由规则的唯一权威存储为库内身份台账单一登记簿；六模块仅经 Identity Registry 按统一协议读取，运行时只读台账、按协议追加回执，不得自建第二套可独立生效的身份或路由事实源（详见 IC-001 §1）。

**读取与派发接口（完整签名，与 IC-001 §3.1 一致）**：

```
registry_read_rule(as_of_time, task_type, stage, snapshot_token?)
registry_read_identity(as_of_time, identity_id, snapshot_token?)
registry_read(as_of_time, identity_id, record_type, snapshot_token?)
commit_dispatch(dispatch_record, snapshot_token)
```

所有读取响应携带 `ledger_version` 与 `snapshot_token`；首次读取不传令牌，后续读取必须绑定同一令牌。

**四步判定流程（规则先行）**：①读 `(task_type, stage)` 的最新有效路由规则 → ②经 `registry_read_identity` 取身份登记行查存在性（登记行 ≠ 状态行，有状态记录不等于已登记）→ ③独立读取该身份在 `as_of_time` 的最新有效状态（禁止以历史 `idle` 充当当前状态）→ ④依次做状态、能力（身份侧数据源 = 登记行 `capabilities`）、约束检查，任一不过即按错误码 fail closed，全过派发（详见 IC-001 §3.2）。

**快照一致性约束（snapshot_token 机制）**：首次读取返回 `snapshot_token`，同次决策全部读取绑定同一令牌；失效即作废全部结果、从新快照重走完整四步；派发经 `commit_dispatch` 原子校验版本（关闭检查后、提交前的变化窗口）；重试上限 3 次，超出 → `E-SNAPSHOT-UNSTABLE`（详见 IC-001 §3.1）。

**时间基准**：一切判定以 `as_of_time` 为准——实时路由传当前时间；历史回放传当时决策时间，禁止用当前时间重新解释历史。

**指纹校验**：台账行指纹按 IC-001 §5 规范化规则（`sha256-v2`：固定 10 字段清单、外层 Unicode 码点序 / 嵌套严格 RFC 8785 两层分界、转义、NFC 先于 JCS、外层标量数字与嵌套 JSON 数字分别规定、必填字段 schema 先行、碰撞即整批拒收）写入与校验；不一致、算法标识缺失或版本不识别时整批原子拒收。

路由决策本地确定性执行，不在 M1 调用大模型推理；复杂推理交给已登记的 AI 身份。

## 4. 路由规则

形态：`任务类型 + 执行阶段 → 身份 ID`

| 任务类型 | 阶段 | 路由目标 |
| --- | --- | --- |
| architecture | design | 架构 Agent |
| implementation | execute | 执行 Agent |
| code_review | review | 架构 Agent |
| testing | test | 执行 Agent |
| acceptance | accept | **人工确认节点（库主本人，非 AI 身份，不参与路由派发）** |

以上为示意映射，正式映射以身份台账登记为准。

**路由硬约束**：

- 未登记身份不得接任务；
- `retired` 身份不得接任务；`blocked` 身份不得接新任务；
- 能力不匹配不得派发；
- 规则不存在时不得擅自猜测；
- 无合格路由时进入 `blocked` 并留下原因；
- 执行者与审查者必须区分，避免自己审查自己。

## 5. 双 Agent 最小闭环（M1 通过标准）

库主发起 → 执行 Agent 执行（结果 + 测试证据）→ 架构 Agent 独立审查（接口符合性、测试证据、交付质量）→ 库主最终验收。M1 通过标准是完整走通闭环，而非仅能把任务派出去。

## 6. 路由失败、重试与历史回放

| 情形 | 处理 |
| --- | --- |
| 路由失败 | 按 IC-001 §4 稳定错误码落账（`E-NO-RULE` / `E-IDENTITY-UNKNOWN` / `E-IDENTITY-STATE-UNKNOWN` / `E-IDENTITY-RETIRED` / `E-IDENTITY-BLOCKED` / `E-CAPABILITY-MISMATCH` / `E-CONSTRAINT-CONFLICT` / `E-LEDGER-VERSION-CHANGED` / `E-SNAPSHOT-UNSTABLE` / `E-AMBIGUOUS-RECORD`），任务进入 `blocked` 并记录原因 |
| 重试 | 经库主批准后重试；每次重试分配新 `attempt_id`（`A-1`、`A-2`…递增），失败历史保留不覆盖 |
| 历史回放 | 以决策时点落账的 `replay_snapshot`（结构见 IC-002 §3：task_input / as_of_time / ledger_version / rule_version / **decision_inputs（过滤前候选全集 + filter_trace_item 固定结构轨迹 {record_ref, candidate_fingerprint, disposition, reason} + 选中依据）** / **rule_versions 四项规则版本锁定** / decision / decision_at）为唯一输入，按快照内 `as_of_time` 重跑判定算法；`record_ref` 仅指向快照内候选行，禁止回查当前台账；回放**重新执行**候选过滤、排序、冲突判定、状态检查与能力约束检查，仅凭快照即可完整重现判定；判定流程/约束策略/能力 schema/指纹规范按快照 `rule_versions` 登记的当时版本执行，任一版本无法执行即 fail closed；回放输出 = 快照重跑结果 + 快照原文并列成可比较证据，不一致即报告差异并 fail closed；不得以当前规则或当前时间覆盖历史决策依据 |

## 7. M1 实现边界

| 项目 | M1 |
| --- | --- |
| 本地路由引擎 / 身份台账读取 / 任务类型匹配 / 能力检查 / 状态检查 / 派发记录 / 回执机制 / 路由历史回放 | 必须 |
| 多 Agent 自主组队 / 跨平台自动调度 / 自动模型择优 / 复杂智能仲裁 | 暂缓 |

## 8. 扩展性要求

- 调度接口不得把执行者限定为某一种 AI；
- 身份 ID 不得与具体模型名称绑定；
- 设计须为平台协同、系统协同、设备协同分支预留扩展点。
