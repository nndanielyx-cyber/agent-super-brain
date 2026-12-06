# INTERFACE_CONTRACTS — 模块接口约定

> 纪律：先定接口再开发。实现方按契约实现；实现中发现契约问题，提出变更建议，经架构 Agent 与库主确认后修改本文件，不得单方偏离。
> **当前版本：v0.3 草案（2026-12-07）**——已并入架构 Agent H-006 五项修订要求，**待库主确认后冻结**；冻结前不得作为实现依据。

## IC-001 调度运行时 ↔ 身份台账（v0.3 草案，待冻结）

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
| `rule_version` | 路由规则版本，规则变更追加新行并升版本 |
| `sequence` | 写入顺序号，单调递增 |
| `effective_at` | 生效时间（ISO 8601 UTC） |
| `source_task_id` | 产生该行的任务 ID |
| `batch_id` | 写入批次；同批次重复提交幂等 |
| `state` | 身份状态 ∈ {idle, working, blocked, retired} |
| `fingerprint` | 行指纹，见第 5 节规范化规则 |

### 3. 最新有效记录判定算法（确定性）

对任一查询键 `(identity_id, rule_type[, task_type, stage])`：

1. **集合过滤**：取台账中匹配该键的全部行；
2. **排除**：`effective_at` 晚于当前时间（未生效）的行；所属批次被拒收的行（被拒收批次整批不进入有效集合）；
3. **身份状态过滤**：`retired` 身份的全部记录退出有效集合；`blocked` 身份的记录保留在集合中但不接新任务（由路由层拦截，见错误码表）；
4. **排序**：按 `effective_at` 降序，相同则按 `sequence` 降序，仍相同则按 `batch_id` 降序；
5. **取首行**为最新有效记录；
6. **fail closed**：若排序后仍有无法判定的并列冲突（同 `effective_at` + 同 `sequence` + 同 `batch_id` 且内容不同的行），判定失败——阻止派发、返回错误码 `E-AMBIGUOUS-RECORD` 并记录原因，运行时不得自行猜测。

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

### 5. 指纹规范化规则（跨环境可复现）

| 项 | 规定 |
| --- | --- |
| 参与字段 | 行内全部业务字段（`identity_id`、`rule_version`、`sequence`、`effective_at`、`source_task_id`、`batch_id`、`state` 及规则内容字段），**不含** `fingerprint` 自身 |
| 排序 | 字段按名称字典序拼接为 `key=value` 列表 |
| 字符编码 | UTF-8 |
| 换行符 | LF（`\n`） |
| 空值 | 统一为空串 `""`（不区分 null 与空） |
| 数字 | 十进制，无前导零 |
| 时间 | ISO 8601 UTC，格式 `YYYY-MM-DDTHH:MM:SSZ` |
| 布尔 | 小写 `true` / `false` |
| 哈希 | SHA-256，算法标识 `sha256-v1`，写入指纹字段 `sha256-v1:<hex>` |
| 一致性 | 写入端与读取端使用同一规范化规则；算法标识缺失、不识别或指纹不一致时**整批原子拒收**，不产生部分写入 |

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

## IC-002 任务单 ↔ 交接记录（v0.3 草案，待冻结）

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
- **历史回放**：回放时必须使用当时的任务输入快照、身份台账版本、路由规则 `rule_version` 与决策结果，输出可比较的证据；不得以当前规则覆盖或重新解释历史决策依据；
- **回执纪律**：回执缺失的任务不得标记成功。

### 4. 验收标准

- 执行、审查、验收三类记录均可按 `task_id` + `attempt_id` 反查且互不覆盖；
- 库主验收节点在契约与实现中均为人工确认，无 AI 代行路径。
