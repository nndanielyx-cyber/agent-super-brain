# INTERFACE_CONTRACTS — 模块接口约定

> 纪律：先定接口再开发。实现方按契约实现；实现中发现契约问题，提出变更建议，经架构 Agent 与库主确认后修改本文件，不得单方偏离。
> **当前版本：v0.5 草案（2026-12-07）**——已并入 H-006 五项修订 + H-008 四项技术细节 + H-013 四项修正（规则先行的四步判定、快照一致性约束、指纹歧义消除、replay_snapshot 完整决策输入），**待库主确认后冻结**；冻结前不得作为实现依据。

## IC-001 调度运行时 ↔ 身份台账（v0.5 草案，待冻结）

### 1. 数据源与读取边界（唯一事实源）

| 项 | 约定 |
| --- | --- |
| 身份记录权威存储 | 库内身份台账单一登记簿（ledger），每行一条身份或规则记录 |
| 路由规则权威存储 | 同一台账内的路由规则行，按 `rule_version` 逐版本追加 |
| 关联方式 | 路由规则行通过 `identity_id` 关联身份行；`task_type` + `stage` + `identity_id` 构成一条路由规则 |
| 读取接口 | 调度运行时仅可通过统一协议的台账读取器（Identity Registry）读取，禁止运行时自建身份或路由副本作为独立事实源 |
| 写入边界 | 运行时对身份与路由规则**只读**；状态变更与执行回执按协议以追加方式写入 |
| 禁止事项 | 不得建立第二套可独立生效的身份或路由事实源 |

### 2. 字段约定

| 字段 | 约定 |
| --- | --- |
| `identity_id` | 身份唯一 ID，全局不与具体模型名绑定 |
| `record_type` | 记录类型 ∈ {`identity_state`, `route_rule`}——身份状态与路由规则是两类独立记录，分开判定（见第 3 节） |
| `rule_version` | 路由规则版本，规则变更追加新行并升版本 |
| `sequence` | 写入顺序号，单调递增 |
| `effective_at` | 生效时间（ISO 8601 UTC，毫秒精度，见第 5 节时间格式） |
| `source_task_id` | 产生该行的任务 ID |
| `batch_id` | 写入批次；同批次重复提交幂等 |
| `state` | 身份状态 ∈ {idle, working, blocked, retired}（仅 `record_type=identity_state` 的行有效） |
| `fingerprint` | 行指纹，见第 5 节规范化规则 |

### 3. 读取接口与最新有效记录判定算法（确定性）

#### 3.1 读取接口（可执行定义）

统一读取入口由 Identity Registry 唯一实现，运行时只读：

```
registry_read_rule(as_of_time, task_type, stage)
  → { ledger_version, rule | null, rule_version, identity_id,
      effective_at, sequence, batch_id }

registry_read(as_of_time, identity_id, record_type)
  → { ledger_version, record | null, effective_at, sequence,
      batch_id, state, rule_version, rule_content }
```

- **调用顺序固定**：先 `registry_read_rule`（路由规则先行——`identity_id` 只能从规则结果中取得），后 `registry_read`；禁止颠倒。
- `as_of_time`：**查询时间基准**。实时路由传当前时间；历史回放传当时决策时间。一切「未生效过滤」与状态判定均以 `as_of_time` 为准，禁止用当前时间重新解释历史决策。
- `ledger_version`：台账版本标识，随每次响应返回。
- `record | rule` 为 `null` 时表示该查询键在 `as_of_time` 无有效记录（对应 `E-NO-RULE` / `E-IDENTITY-UNKNOWN`）。

**快照一致性约束（同一次路由决策）**：
1. 同一次决策内的全部读取必须返回**同一 `ledger_version`**（即同一台账快照）；
2. 任一读取返回的版本与其他不一致，或决策提交前后台账版本变化（`E-LEDGER-VERSION-CHANGED`），必须**废弃此前全部读取结果**；
3. 重读必须从**同一新版本**重新开始执行完整四步流程，不得混用新旧版本的结果。

#### 3.2 四步判定流程（规则先行，确定性）

**第一步——路由规则判定**：以查询键 `(task_type, stage, record_type=route_rule)` 取台账全部匹配行；过滤 `effective_at > as_of_time` 的行与被拒收批次整批行；按 `effective_at` 降序 → `sequence` 降序 → `batch_id` 降序取首行，得 `identity_id` 与 `rule_version`。无规则 → `E-NO-RULE`。

**第二步——身份存在性**：以 `identity_id` 查询身份行；未登记 → `E-IDENTITY-UNKNOWN`。

**第三步——身份当前状态判定**（独立于路由规则）：以查询键 `(identity_id, record_type=identity_state)` 取集合，同法过滤排序取首行，为该身份在 `as_of_time` 的**当前状态**。禁止以任何更早的状态记录（如历史 `idle`）充当当前状态。

**第四步——检查链**（依次执行，任一不过即 fail closed 并返回 §4 错误码）：
1. 状态检查（基于第三步结果：`retired` → `E-IDENTITY-RETIRED`；`blocked` → `E-IDENTITY-BLOCKED`）；
2. 能力匹配检查（→ `E-CAPABILITY-MISMATCH`）；
3. 约束检查（→ `E-CONSTRAINT-CONFLICT`）；
4. 全部通过 → 派发；否则 → `blocked` 并记录原因。

#### 3.3 冲突与 fail closed

排序后若仍有无法判定的并列冲突（同 `effective_at` + 同 `sequence` + 同 `batch_id` 且内容不同的行），判定失败——阻止派发、返回 `E-AMBIGUOUS-RECORD` 并记录原因，运行时不得自行猜测。

### 4. 失败原因与错误码（稳定枚举）

| 错误码 | 触发条件 |
| --- | --- |
| `E-NO-RULE` | 无匹配路由规则 |
| `E-IDENTITY-UNKNOWN` | 身份未登记 |
| `E-IDENTITY-RETIRED` | 身份已退役 |
| `E-IDENTITY-BLOCKED` | 身份被阻塞，不接新任务 |
| `E-CAPABILITY-MISMATCH` | 能力不匹配 |
| `E-CONSTRAINT-CONFLICT` | 约束冲突 |
| `E-LEDGER-VERSION-CHANGED` | 派发决策后台账版本已变化，须重读重判 |
| `E-AMBIGUOUS-RECORD` | 有效记录无法唯一确定（fail closed） |

### 5. 指纹规范化规则（`sha256-v1`，跨环境可复现）

| 项 | 规定 |
| --- | --- |
| 规范版本 | `sha256-v1`。任何规范化规则变更必须升版本（`sha256-v2`…），旧版本行按旧规则校验，不混用 |
| 参与字段（固定清单，按名称字典序拼接） | `batch_id`、`effective_at`、`identity_id`、`record_type`、`rule_content`、`rule_version`、`sequence`、`source_task_id`、`state`——不含 `fingerprint` 自身；清单变更必须升规范版本 |
| 拼接格式 | 逐字段 `key=<encoded_value>`，字段间以 LF（`\n`）连接，末尾不加换行 |
| 字典序定义 | 本规范所有「按名称字典序」均指 **Unicode 码点顺序（code point order）**，不做区域设置或大小写折叠 |
| 必填字段与不适用字段 | schema 校验先行：`record_type=identity_state` 的行必填 `state`；`record_type=route_rule` 的行必填 `rule_content` 与 `rule_version`；必填字段缺失 → **整批拒收，不入账**。非必填字段中，本行不适用的字段（如状态行的 `rule_content`）写入空串 |
| 值编码与转义 | 标量值：`\` → `\\`、LF → `\n`、CR → `\r`、`=` → `\=`、`\0` → `\0`（反斜杠前缀转义）；转义先于拼接 |
| 字符编码 | UTF-8，全部字符串值先做 Unicode NFC 规范化 |
| 嵌套对象 / 数组 | 序列化采用 **RFC 8785（JSON Canonicalization Scheme）**，版本固定于 `sha256-v1`；JCS 序列化结果作为标量值参与上述转义。JSON 中数字与字符串的区分由 JCS 输出天然保留（字符串带引号、数字不带），无需额外规定 |
| 空值等价与碰撞语义 | null、缺失与空串等价为空串——仅适用于非必填字段（必填缺失已在上游拒收）；必填字段保证同类行业务可区分。若写入端仍发现「内容不同但指纹相同」的行，视为规范化实现缺陷，**整批拒收并报告**，不得入账 |
| 空值 | 统一为空串 `""`（null、缺失与空串等价，不区分） |
| 布尔 | 小写 `true` / `false` |
| 整数 | 十进制，无前导零，负号仅 `-`，零为 `0` |
| 小数 | 最短往返十进制表示（round-trip shortest），禁止科学计数法；`-0` 规范化为 `0`；精度不做四舍五入——写台账前由写入方定形，读取方原样比对 |
| 时间 | ISO 8601 UTC，毫秒精度固定三位小数：`YYYY-MM-DDTHH:MM:SS.sssZ` |
| 哈希 | SHA-256，对拼接后的 UTF-8 字节序列求摘要；指纹字段写 `sha256-v1:<hex小写>` |
| 一致性 | 写入端与读取端必须使用同一规范版本；算法标识缺失、不识别或指纹不一致时**整批原子拒收**，不产生部分写入 |

### 6. 不变量

1. 历史记录永不原地修改；
2. 同一批次重复写入不得产生重复状态；
3. 指纹校验失败整批拒收，拒收不得产生部分写入；
4. 运行时缓存携带台账版本标识，版本不一致强制重读；
5. 合并冲突显式报告，不静默覆盖；指纹不一致整批拒收沿用退出码 3；
6. 被拒收批次不得进入有效记录集合；
7. 无法确定的记录冲突一律 fail closed。

### 7. 验收标准

- 同批次重放幂等；指纹不一致整批拒收（退出码 3）且拒收后台账零变更；
- 判定算法对「同时间不同序号」「同时间同序号」「未来生效」「拒收批次」「retired/blocked」等边界均有确定结果，可用边界测试验证。

## IC-002 任务单 ↔ 交接记录（v0.5 草案，待冻结）

### 1. 字段约定

| 字段 | 约定 |
| --- | --- |
| `task_id` | 任务唯一 ID |
| `attempt_id` | 执行轮次，同一任务重试逐次递增（`A-1`、`A-2`…），原记录保留 |
| `started_at` / `completed_at` | 执行起止时间（ISO 8601 UTC） |
| `result` | ∈ {success, failed, blocked} |
| `evidence` | commit SHA 或测试结果位置，必填 |
| `reviewer_id` / `reviewed_at` | 审查者身份 / 审查时间 |
| `review` | ∈ {approved, rejected, needs_revision} |
| `review_basis` | 审查依据或证据，必填 |
| `accepted_by` / `accepted_at` | **人工**确认者 / 确认时间 |
| `acceptance` | ∈ {accepted, rejected} |
| `acceptance_basis` | 验收依据，必填 |

### 2. 责任边界（三类记录独立追加）

1. **执行回执**：执行 Agent 写，含 attempt_id、result、evidence；
2. **架构审查**：架构 Agent 追加，含 reviewer_id、reviewed_at、review、review_basis；不得覆盖或替代执行回执；
3. **库主验收**：**人工确认节点**——`acceptance → 库主` 不路由给任何 AI 身份；验收记录含 accepted_by、accepted_at、acceptance、acceptance_basis；不得由 AI 代行；
4. 任务最终完成 = 执行回执 + 架构审查（approved）+ 库主验收（accepted）三者齐备；缺一不得标记完成；
5. 新审查或验收结论一律追加新行，不得覆盖前序记录。

### 3. 路由失败、重试与历史回放

- **失败**：路由失败按 IC-001 §4 错误码落账，任务进入 `blocked` 并记录原因；
- **重试**：`blocked` 任务允许库主批准后重试；每次重试分配新 `attempt_id`（递增），失败历史保留；
- **历史回放**：回放时必须使用**决策时点快照**（结构见下），以快照中的 `as_of_time` 为查询时间基准重跑判定算法，输出可比较证据；不得以当前规则或当前时间覆盖、重新解释历史决策依据；
- **回执纪律**：回执缺失的任务不得标记成功。

**回放快照结构（可执行定义，决策与回放共用）**：

```
replay_snapshot = {
  task_input:   { task_id, task_type, stage,
                  capabilities: [...], constraints: [...] },  # 任务输入快照
  as_of_time:   "YYYY-MM-DDTHH:MM:SS.sssZ",                  # 决策时点（回放的时间基准）
  ledger_version: <决策时的台账版本标识>,
  rule_version: <命中规则版本 | null>,
  decision_inputs: {                                          # 完整决策输入（独立重放的前提）
    hit_rule:    <命中的路由规则行全字段副本（含指纹）| null>,
    identity_state_row: <身份当前状态行全字段副本（含指纹）| null>,
    identity_row: <身份行全字段副本（含指纹）| null>
  },
  decision:     { outcome: "dispatched" | "blocked",
                  identity_id: <命中身份 | null>,
                  error_code: <IC-001 §4 错误码 | null> },
  decision_at:  "YYYY-MM-DDTHH:MM:SS.sssZ"
}
```

- 快照在派发/阻塞判定**当场**生成并落账，回放时只读快照重跑，不读当前台账状态；
- **独立重放保证**：`decision_inputs` 保存决策当时实际使用的全部输入记录副本（命中规则行、身份状态行、身份行，均含全字段与指纹）——回放不依赖任何当前数据或按版本检索历史存储；`ledger_version` / `rule_version` 仅作审计对照，不作回放数据来源；
- 回放输出 = 快照重跑结果 + 快照原文，两者并列形成可比较证据；结果不一致时报告差异并 fail closed，不静默采信任一方。

### 4. 验收标准

- 执行、审查、验收三类记录均可按 `task_id` + `attempt_id` 反查且互不覆盖；
- 库主验收节点在契约与实现中均为人工确认，无 AI 代行路径。
