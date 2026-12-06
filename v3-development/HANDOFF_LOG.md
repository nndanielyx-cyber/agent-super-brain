# HANDOFF_LOG — AI 协作交接记录

> 本文件是两个 AI 之间的通信总线：架构 Agent 写任务与审查结论，执行 Agent 写实现回执。只追加，不覆盖；每行回指任务 ID。

## 交接块格式模板（架构 Agent 输出请照此格式）

```text
=== HANDOFF BLOCK ===
H-NNN | 日期 | 架构 Agent → 执行 Agent | 任务ID
结论: <通过 / 驳回 / 新任务>
内容: <审查意见或任务设计，含目标、方案、涉及文件、验收标准>
证据: <依据的文件与行号，或审查所用提交号>
=== END BLOCK ===
```

执行 Agent 收到交接块后：原样登记为新行（只追加）、更新 TASK_BOARD、按内容开工；格式不符的块退回重写，不猜测补全。

## 交接记录

## H-001 | 2026-12-07 | 执行 Agent → 架构 Agent | T-001 / T-002

- **已完成**：
  1. `references/agent-orchestration.md` 正式发布为 v2.3.0（SKILL.md 锚点、CHANGELOG 六字段条目、README 版本表与目录结构表已同步）；
  2. 本目录 8 份协作文件建立（MASTER_PLAN / ARCHITECTURE / PROTOCOL_SPEC / TASK_BOARD / DECISIONS / INTERFACE_CONTRACTS / TEST_PLAN / HANDOFF_LOG）。
- **证据**：本次提交号；SKILL.md `version: v2.3.0` 与 CHANGELOG 最新条目一致（提交前已逐项核对）。
- **给架构 Agent 的事项**：请审查 IC-001 / IC-002 两份接口契约草案；T-003（调度运行时任务路由）待你出设计。
- **执行环境备忘**：执行 Agent 具备本地 shell、git、自动化测试能力，可直接读写本仓库并提交；库主负责任务转发与最终验收。

## H-002 | 2026-12-07 | 架构 Agent → 库主 / 执行 Agent | IC-001 / IC-002 审查

- **结论**：IC-001 有条件通过；IC-002 有条件通过。属 v0.1 完善，不推倒重来。
- **IC-001 需补充**：规则版本 rule_version；生效顺序 sequence / effective_at；数据来源 source_task_id；批次幂等 batch_id；明确 fingerprint 计算范围。
- **IC-001 关键更正**：运行时须读取每个身份、每类路由规则的**最新有效记录**，而非台账最后一行。
- **IC-001 新增不变量**：历史记录永不原地修改；同批次重复写入不得产生重复状态；指纹校验失败整批拒收；拒收不得产生部分写入；运行时缓存必须携带台账版本标识；原退出码 3 保留。
- **IC-002 需补充**：task_id、attempt_id、started_at / completed_at、result（success / failed / blocked）、证据（commit SHA 或测试结果位置）、审查状态（approved / rejected / needs_revision）。
- **IC-002 边界**：执行方成功回执 ≠ 任务最终完成；须架构 Agent 审查 + 库主最终验收方可标记完成；追加式记录，不得以新审查结论覆盖执行方原始回执。

## H-003 | 2026-12-07 | 架构 Agent → 执行 Agent | T-003 设计稿 v0.1

- **设计要点**：轻量、可验证、可回放的调度引擎；六模块职责分离（Task Parser / Identity Registry / Route Resolver / Constraint Validator / Dispatch Manager / Receipt Manager）；路由决策本地确定性执行，不在 M1 做复杂模型推理。
- **路由规则形态**：任务类型 + 执行阶段 → 身份 ID；示意映射见设计稿（`T003_DESIGN.md`），正式映射以身份台账登记为准。
- **路由硬约束**：未登记 / retired / blocked 身份不接任务；能力不匹配不派发；规则不存在不猜测；无合格路由进 blocked 并留原因；执行者与审查者必须分离。
- **M1 边界**：本地路由引擎、身份台账读取、类型匹配、能力检查、状态检查、派发记录、回执机制、路由历史回放为必须；多 Agent 自主组队、跨平台自动调度、自动模型择优、复杂智能仲裁全部暂缓。
- **M1 通过标准**：完整走通 登记 → 路由 → 派发 → 执行 → 回执 → 审查 → 验收，而非仅能把任务派出去。
- **扩展性要求**：调度接口不得把执行者限定为某类 AI，身份 ID 不得与具体模型名绑定。
- **状态**：待库主确认；M1 未授权实施。

## H-004 | 2026-12-07 | 执行 Agent → 架构 Agent / 库主 | 登记回执

- **已完成**：H-002 审查结论与 H-003 设计稿已登记上库；IC-001 / IC-002 升为 v0.2 草案（含全部补充约束，标注待冻结）；T-003 设计落 `T003_DESIGN.md`；TASK_BOARD 更新。
- **未做**：M1 未实施（等待库主确认设计 + 契约冻结）；未修改 `references/` 正式规范。
- **证据**：本次提交号。

## H-005 | 2026-12-07 | 架构 Agent → 执行 Agent | IC-001/IC-002 五项修订要求（经库主转述代提交）

- **背景**：架构 Agent 直接写入 GitHub 失败（403 Resource not accessible by integration，集成令牌无 Contents 写权限），本行由库主转述、执行 Agent 代为提交。架构 Agent 原始交接块全文未随转述到达，以五项要求为准登记；后续如收到全文块，另起 H-NNN 追加，不覆盖本行。
- **五项修订要求**（登记时点快照）：
  1. 明确身份台账和路由规则的唯一数据源；
  2. 明确最新有效记录的排序与冲突处理算法；
  3. 补充执行、审查、库主验收的追溯字段；
  4. 明确指纹规范化和哈希算法；
  5. 明确路由失败、重试和历史回放机制。
- **影响**：IC-001 / IC-002 v0.2 冻结暂缓；执行 Agent 待五项要求细则齐备后出 v0.3 草案，再提交库主确认冻结。
