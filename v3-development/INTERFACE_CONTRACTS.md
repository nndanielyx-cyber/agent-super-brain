# INTERFACE_CONTRACTS — 模块接口约定

> 纪律：先定接口再开发。实现方按契约实现；实现中发现契约问题，提出变更建议，经架构 Agent 与库主确认后修改本文件，不得单方偏离。
> **当前版本：v0.9 已冻结（2026-12-07）**——已并入 H-006 + H-008 + H-013 + H-015 + H-017 + H-019 + H-021 单点修正（空结果错误码按查询类型区分映射）；架构 Agent 复核通过并正式批准契约冻结（2026-12-07），**库主已确认冻结（2026-12-07）**。本版本为现行实现依据。

## IC-001 调度运行时 ↔ 身份台账（v0.9，已冻结）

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
| `record_type` | 记录类型 ∈ {`identity`, `identity_state`, `route_rule`}——**身份登记记录 ≠ 身份状态记录**：`identity` 行表示「此身份已登记」（含能力清单），`identity_state` 行表示其某个时点的状态；有状态记录不等于已登记，存在性检查以 `identity` 行为准 |
| `capabilities` | 身份能力清单（仅 `record_type=identity` 行有效；`identity_state` / `route_rule` 行写空）——能力匹配检查（§3.2 第四步）以此字段为身份侧数据源 |
| `rule_version` | 路由规则版本，规则变更追加新行并升版本 |
| `sequence` | 写入顺序号，单调递增 |
| `effective_at` | 生效时间（ISO 8601 UTC，毫秒精度，见第 5 节时间格式） |
| `source_task_id` | 产生该行的任务 ID |
| `batch_id` | 写入批次；同批次重复提交幂等 |
| `state` | 身份状态 ∈ {idle, working, blocked, retired}（仅 `record_type=identity_state` 的行有效） |
| `fingerprint` | 行指纹，见第 5 节规范化规则 |

#### 2.1 逐字段 schema 与空值语义表（指纹与写入校验的唯一依据）

| 字段 | 类型 | 必填条件 | 空值/缺失语义 | 枚举/格式 |
| --- | --- | --- | --- | --- |
| `identity_id` | string | 全部行必填 | 缺失/空 → **整批拒收** | 非空 UTF-8（NFC） |
| `record_type` | enum | 全部行必填 | 缺失/空 → 整批拒收 | {identity, identity_state, route_rule} |
| `sequence` | integer | 全部行必填 | 缺失 → 整批拒收 | 十进制无前导零 |
| `effective_at` | time | 全部行必填 | 缺失 → 整批拒收 | `YYYY-MM-DDTHH:MM:SS.sssZ` |
| `batch_id` | string | 全部行必填 | 缺失/空 → 整批拒收 | 非空 UTF-8（NFC） |
| `state` | enum | 仅 `identity_state` 行必填 | 其他行写空串 `""`；本行缺失 → 整批拒收 | {idle, working, blocked, retired} |
| `rule_content` | JSON | 仅 `route_rule` 行必填 | 其他行写空串 `""`；本行缺失 → 整批拒收 | JCS 可序列化对象 |
| `rule_version` | string | 仅 `route_rule` 行必填 | 其他行写空串 `""`；本行缺失 → 整批拒收 | 非空 UTF-8（NFC） |
| `capabilities` | array | 仅 `identity` 行必填（可为空数组） | 其他行写空数组 `[]`；本行缺失 → 整批拒收 | 字符串数组 |
| `source_task_id` | string | 全部行可选 | **唯一允许等价的字段**：null / 缺失 / 空串一律等价为 `""` | UTF-8（NFC） |

- 除 `source_task_id` 外，**任何字段的 null / 缺失 / 空值语义均按本表逐字段定义，不做一概等价**；
- 类型不符、枚举越界、必填缺失 → **整批拒收，不入账**（schema 校验先于指纹计算）。

### 3. 读取接口与最新有效记录判定算法（确定性）

#### 3.1 读取接口（可执行定义）

统一读取入口由 Identity Registry 唯一实现，运行时只读：

```
registry_read_rule(as_of_time, task_type, stage, snapshot_token?)
  → { ledger_version, snapshot_token, rule | null, rule_version, identity_id,
      effective_at, sequence, batch_id }

registry_read_identity(as_of_time, identity_id, snapshot_token?)
  → { ledger_version, snapshot_token, identity_record | null, fingerprint }

registry_read(as_of_time, identity_id, record_type, snapshot_token?)
  → { ledger_version, snapshot_token, record | null, effective_at, sequence,
      batch_id, state, rule_version, rule_content }

commit_dispatch(dispatch_record, snapshot_token)
  → { committed | rejected(E-LEDGER-VERSION-CHANGED), ledger_version }
```

- **snapshot_token 版本绑定机制**：首次读取不传 `snapshot_token`，响应返回当次快照标识；**同一次决策的后续全部读取必须携带同一 `snapshot_token`**——服务端校验请求令牌与当前台账快照一致才返回数据，不一致（台账已变化）返回 `E-LEDGER-VERSION-CHANGED`，此前全部读取结果作废；
- **重试纪律**：版本失效后从**新快照**重新执行完整四步流程（禁止混用新旧结果）；同一决策最多重试 **3 次**，仍无法取得稳定快照 → `E-SNAPSHOT-UNSTABLE`，任务 `blocked` 并记录原因，**不得无限重试**；
- **派发原子版本校验**：派发提交必须经 `commit_dispatch` 携带 `snapshot_token` 原子执行——台账版本与令牌一致才落账（检查后、提交前台账变化的窗口被关闭）；不一致 → 整个派发拒绝，零部分写入；
- **调用顺序固定**：先 `registry_read_rule`（路由规则先行——`identity_id` 只能从规则结果中取得），后 `registry_read_identity`（身份存在性），再 `registry_read`（`record_type=identity_state`，身份当前状态）；禁止颠倒。
- `registry_read_identity` 返回**身份登记行**（`record_type=identity`），是存在性检查的唯一依据；`null` = 未登记（`E-IDENTITY-UNKNOWN`）。禁止以 `identity_state` 行的存在性替代身份登记判断。
- `as_of_time`：**查询时间基准**。实时路由传当前时间；历史回放传当时决策时间。一切「未生效过滤」与状态判定均以 `as_of_time` 为准，禁止用当前时间重新解释历史决策。
- `ledger_version`：台账版本标识，随每次响应返回。
- `record | rule | identity_record` 为 `null` 时表示该查询键在 `as_of_time` 无有效结果，**错误码必须按查询类型区分映射**：
  - `registry_read_rule` 无有效路由规则 → `E-NO-RULE`；
  - `registry_read_identity` 无身份登记行 → `E-IDENTITY-UNKNOWN`；
  - `registry_read`（`record_type=identity_state`）无有效身份状态记录 → `E-IDENTITY-STATE-UNKNOWN`；
  - 以上情况均 **fail closed**，不得以其他历史记录替代。

**快照一致性约束（同一次路由决策）**：由 `snapshot_token` 机制落实（见 §3.1）——同次决策全部读取绑定同一令牌；失效即作废全部结果、从新快照重走完整流程；派发提交原子校验版本；重试上限 3 次，超出 → `E-SNAPSHOT-UNSTABLE`。

#### 3.2 四步判定流程（规则先行，确定性）

**第一步——路由规则判定**：以查询键 `(task_type, stage, record_type=route_rule)` 取台账全部匹配行；过滤 `effective_at > as_of_time` 的行与被拒收批次整批行；按 `effective_at` 降序 → `sequence` 降序 → `batch_id` 降序取首行，得 `identity_id` 与 `rule_version`。无规则 → `E-NO-RULE`。

**第二步——身份存在性**：经 `registry_read_identity(as_of_time, identity_id)` 读取身份登记行；`null` → `E-IDENTITY-UNKNOWN`。以 `identity` 行存在为准，不以 `identity_state` 行的存在性替代。

**第三步——身份当前状态判定**（独立于路由规则）：以查询键 `(identity_id, record_type=identity_state)` 取集合，同法过滤排序取首行，为该身份在 `as_of_time` 的**当前状态**。禁止以任何更早的状态记录（如历史 `idle`）充当当前状态。**身份已登记但无有效状态记录**（集合为空）→ `E-IDENTITY-STATE-UNKNOWN`，fail closed。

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
| `E-SNAPSHOT-UNSTABLE` | 重试上限（3 次）内仍无法取得稳定快照，任务 blocked |
| `E-IDENTITY-STATE-UNKNOWN` | 身份已登记但在 `as_of_time` 无有效状态记录（fail closed） |
| `E-AMBIGUOUS-RECORD` | 有效记录无法唯一确定（fail closed） |

### 5. 指纹规范化规则（`sha256-v2`，跨环境可复现）

> 版本说明：v0.5 草案的 `sha256-v1`（9 字段清单）因新增 `capabilities` 字段升版为 `sha256-v2`。冻结前无任何存量生产行，正式实现一律以 `sha256-v2` 为现行规范；v1 定义仅存于历史草案。

| 项 | 规定 |
| --- | --- |
| 规范版本 | `sha256-v2`。任何规范化规则变更必须升版本（`sha256-v3`…），旧版本行按旧规则校验，不混用 |
| 参与字段（固定清单，按名称字典序拼接） | `batch_id`、`capabilities`、`effective_at`、`identity_id`、`record_type`、`rule_content`、`rule_version`、`sequence`、`source_task_id`、`state`（共 10 项）——不含 `fingerprint` 自身；清单变更必须升规范版本 |
| 拼接格式 | 逐字段 `key=<encoded_value>`，字段间以 LF（`\n`）连接，末尾不加换行 |
| 字典序定义（两层，范围分界） | ①**外层 10 字段的排序**：Unicode 码点顺序（code point order），不做区域设置或大小写折叠；②**嵌套 JSON 内部**：严格采用 RFC 8785 自身的键排序（UTF-16 code unit 顺序）与数字序列化（ES6 Number::toString），**不适用外层码点顺序规则、不做任何替换**——两层规则各管各的范围 |
| 必填字段与不适用字段 | schema 校验先行：`record_type=identity` 行必填 `capabilities`（可为空数组但字段必须存在）；`record_type=identity_state` 行必填 `state`；`record_type=route_rule` 行必填 `rule_content` 与 `rule_version`；必填字段缺失 → **整批拒收，不入账**。非必填字段中，本行不适用的字段写入空串 |
| 值编码与转义 | 标量值：`\` → `\\`、LF → `\n`、CR → `\r`、`=` → `\=`、`\0` → `\0`（反斜杠前缀转义）；转义先于拼接 |
| 字符编码 | UTF-8；全部字符串值先做 Unicode NFC 规范化——**NFC 属于进入 JCS 之前的预处理**（先 NFC，后 JCS 序列化） |
| 嵌套对象 / 数组 | 仅 `capabilities` 及 `rule_content` 内的嵌套结构适用：序列化采用 **RFC 8785（JSON Canonicalization Scheme）**，版本固定于 `sha256-v2`；JCS 序列化结果作为标量值参与上述转义 |
| 数字规范化（两层分界） | ①**外层标量数字**（如 `sequence`）：整数十进制无前导零（零为 `0`，负号仅 `-`）；非整数用最短往返十进制表示，禁止科学计数法，`-0` → `0`，精度由写入方定形、读取方原样比对；②**嵌套 JSON 内的数字**：由 RFC 8785 / ES6 序列化规则处理，不套用外层规则 |
| 布尔 | 小写 `true` / `false` |
| JSON 数字与字符串区分 | 由 JCS 输出天然保留（字符串带引号、数字不带），无需额外规定 |
| 空值等价与碰撞语义 | **逐字段等价规则以 §2.1 schema 表为准**（仅 `source_task_id` 允许 null/缺失/空串等价，其余字段缺失/空值按表拒收或定形）；「内容不同但指纹相同」的判定**不依赖哈希本身**：指纹相等时必须逐字节比较规范化后的原始载荷——载荷完全相同 = 幂等重复写入（正常）；载荷不同 = **哈希碰撞**（视为实现缺陷，整批拒收并报告，不得入账） |
| 规范化碰撞与重复键 | **NFC 重复键检测时序**：原始 JSON 输入必须先经**保留重复键信息**的解析步骤取得全部原始键 → 对对象键做 NFC 规范化 → 检查规范化后是否出现重复键 → **出现即整批拒收** → 通过后才进入 JCS 序列化与指纹计算（禁止在解析器折叠重复键之后才检测）。进入 JCS 的输入若含非有限数值（NaN / ±Infinity）或其他 RFC 8785 明确禁止的输入 → **整批拒收**，不产出指纹 |
| schema 完整校验 | 全部参与指纹的字段必须先通过 §2.1 完整 schema 校验（必填性、类型、枚举、条件必填），校验先于指纹计算；任一规范化或指纹验证失败仍须**整批原子拒收**，不产生部分写入 |
| 时间 | ISO 8601 UTC，毫秒精度固定三位小数：`YYYY-MM-DDTHH:MM:SS.sssZ` |
| 哈希 | SHA-256，对拼接后的 UTF-8 字节序列求摘要；指纹字段写 `sha256-v2:<hex小写>` |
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
- 判定算法对「同时间不同序号」「同时间同序号」「未来生效」「拒收批次」「retired/blocked」等边界均有确定结果，可用边界测试验证；
- **接口测试要求**：`registry_read_rule` / `registry_read_identity` / `registry_read` / `commit_dispatch` 四接口各自有独立测试——`registry_read_identity` 对「有状态记录但无登记行（视为未登记）」「登记行存在且指纹可校验」等场景有确定结果；`commit_dispatch` 对「令牌与台账版本一致 / 不一致（原子拒绝、零部分写入）」有确定结果；
- **快照绑定测试要求**：同次决策混用不同 `snapshot_token`、读取后台账变化、重试超 3 次（`E-SNAPSHOT-UNSTABLE`）均有确定结果且可复现；
- **指纹跨实现测试要求**：`sha256-v2` 规范化须有跨实现一致的测试向量（含嵌套 JSON、数字、Unicode NFC、转义边界），不同语言实现按同一向量必须得到同一指纹；
- **回放测试要求**：回放必须验证「按快照 `rule_versions` 版本重跑 = 原决策结果」且**仅凭快照候选集可独立重现过滤、排序、冲突判定**（不读当前台账）；构造算法/约束/能力/指纹版本变化场景，验证回放按当时版本执行或 fail closed，不用当前规则替代。

## IC-002 任务单 ↔ 交接记录（v0.9，已冻结）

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
    identity_row: <身份登记行全字段副本（含指纹）>,
    rule_candidates: [<匹配查询键且通过 schema 校验的**全部**路由规则候选行全字段副本（含指纹）——**过滤前全集**，含未来生效与被拒收批次行，否则回放无法重算过滤>],
    rule_filter_trace: [<filter_trace_item…>],
    identity_state_candidates: [<匹配查询键的状态候选行全字段副本（过滤前全集）…>],
    identity_state_filter_trace: [<filter_trace_item…>],
    selected: { rule: <命中规则行副本>, identity_state: <状态行副本 | null>,
                sort_basis: "effective_at desc, sequence desc, batch_id desc" },
    conflict_check: "pass" | "E-AMBIGUOUS-RECORD"
  },

  filter_trace_item = {
    record_ref: <快照内候选行的唯一引用（候选行在 decision_inputs 数组内的下标或其指纹），**禁止引用当前台账记录**>,
    candidate_fingerprint: <该候选行的行指纹>,
    disposition: "selected" | "loser" | "future_effective" | "rejected_batch",   # 固定枚举
    reason: "sort_rank" | "not_yet_effective" | "batch_rejected" | "ambiguity_fail_closed"  # 固定枚举
  }
  rule_versions: {                                            # 规则版本锁定（回放调用当时的规则，不是今天的新规则）
    decision_algorithm_version: <四步判定流程与检查链的算法版本>,
    constraint_policy_version:  <约束检查策略版本>,
    capability_schema_version:  <能力清单 schema 版本>,
    fingerprint_spec_version:   <指纹规范版本，如 sha256-v2>
  },
  decision:     { outcome: "dispatched" | "blocked",
                  identity_id: <命中身份 | null>,
                  error_code: <IC-001 §4 错误码 | null> },
  decision_at:  "YYYY-MM-DDTHH:MM:SS.sssZ"
}
```

- 快照在派发/阻塞判定**当场**生成并落账，回放时只读快照重跑，不读当前台账状态；
- **独立重放保证**：`decision_inputs` 保存决策当时**实际参与判定的候选记录集合**（规则候选集 + 状态候选集）、过滤轨迹（每条候选的排除原因）、最终选中记录与排序依据——回放程序据此**重新执行**候选过滤、排序、冲突判定、身份状态检查与能力约束检查，完整重现判定过程；不依赖任何当前数据或按版本检索历史存储；`ledger_version` / `rule_version` 仅作审计对照，不作回放数据来源；
- **算法版本锁定**：回放必须按 `rule_versions` 中登记的版本执行判定——按 `decision_algorithm_version` 的流程、`constraint_policy_version` 的约束策略、`capability_schema_version` 的能力 schema 校验能力、`fingerprint_spec_version` 的规则校验指纹；四个版本任一无法按当时版本执行时，回放 fail closed 并报告，不得用当前版本规则替代；
- 回放输出 = 快照重跑结果 + 快照原文，两者并列形成可比较证据；结果不一致时报告差异并 fail closed，不静默采信任一方。

### 4. 验收标准

- 执行、审查、验收三类记录均可按 `task_id` + `attempt_id` 反查且互不覆盖；
- 库主验收节点在契约与实现中均为人工确认，无 AI 代行路径。
