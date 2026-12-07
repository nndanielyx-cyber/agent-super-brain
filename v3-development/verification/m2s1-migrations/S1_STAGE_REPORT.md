<!-- S1 阶段报告：迁移工程完成，停在 S1 等架构复核。未进入 S2，未碰冻结基线。 -->

# M2.1 S1 阶段报告 — 迁移工程（本地空白库演练）

- 阶段：S1 迁移工程（架构正式放行裁定后执行）
- 依据：`M21_IMPLEMENTATION_PLAN.md` v0.2 + 架构 S1 放行裁定（含两项实施解释锁定）
- 结论：**本地空白库全量演练通过；停在 S1，待架构复核；未进入 S2**

## 一、阶段门交付对照（架构 S1 阶段门 8 项）

| # | 阶段门要求 | 交付位置 | 状态 |
| --- | --- | --- | --- |
| 1 | 全部迁移 SQL 文件及 SHA-256 清单 | `migrations/00000{1,2,3}_*.{up,down}.sql`（6 文件）+ `migrations/sha256.manifest.txt` + `S1_MIGRATION_LEDGER.md` | ✓ |
| 2 | golang-migrate 版本、命令、执行日志 | `evidence/00-migrate-version.txt`（v4.20.1、PG17.12）+ `S1-RUN-FULL.log` | ✓ |
| 3 | 空白库完整迁移证据 | `evidence/03-migrate-up.log`、`04-objects-after-up.txt` | ✓ |
| 4 | 重复执行 + 摘要篡改失败演练 | `05-repeat-up.log`（`no change`，版本/结构 diff 0 行）、`06-tamper-drill-detect.log`（exit 1 阻断） | ✓ |
| 5 | 三个业务函数定义与部署边界 | `00-function-body-parity.txt`（函数体原文逐字节一致 3194/3438/393 B）、`10-physical-parity-diff.txt`（0 行）、`11-boundary-checks.txt`（faulty=0） | ✓ |
| 6 | 每个 down 迁移的回滚证据 | `07-migrate-down.log` + `07-objects-after-down-from-{3,2,1}.txt`（逐步清零，均 exit 0） | ✓ |
| 7 | 迁移前后对象清单与差异 | `02-objects-before.txt`、`08-objects-final.txt`、`09-before-final-diff.txt` | ✓ |
| 8 | 提交 SHA 与冻结文件变更核对 | 本阶段提交（见交付说明）；暂存区范围核验 `evidence/12-staged-scope.txt`；提交后 `git diff` 复核见 `HANDOFF_LOG.md` | ✓ |

## 二、架构放行时锁定的两项实施解释

1. **重复执行语义**：用 golang-migrate 原生语义——`migrate up` 无待执行迁移时返回 `no change` + exit 0，已应用版本不重放、结构与版本不变（`05-repeat-state-diff.txt` 0 行）；**未自研迁移引擎、未为制造非零退出码改造工具**。SHA-256 不匹配由轻量前置门禁阻断（`06-tamper-drill-detect.log` exit 1）。
2. **SECURITY DEFINER 落实**：S1 只建函数对象，**未授予应用角色执行权限、未授予任何关键表 DML、未创建应用角色**（`11-boundary-checks.txt`：roles 仅集群引导管理员）。函数体按被审基线原样部署，未加 SECURITY DEFINER 改造。受控所有者、固定 `search_path`、撤销 PUBLIC EXECUTE、精确授权等防护留待 S2 权限验收时实际验证，不在文档声明层面冒充完成。

## 三、物理一致性实证

- **文本层**：迁移的 8 张表 DDL 与被审 `schema.sql` 规范化逐字一致；3 个业务函数与被审 `functions.sql` 的 `$$` 函数体**原文逐字节一致**；函数集合恰为 3 个，`write_task_event_faulty` 未进入迁移。
- **数据库层**：迁移库与被审库在「列定义 / 函数 prosrc MD5 / 索引定义 / 规则定义」四维 dump 上 `diff` 为 **0 行**（`evidence/10-physical-*`）。

## 四、过程留痕（如实披露）

- 首轮迁移函数体删去了体内注释，文本规范化比对 PASS 但数据库 `prosrc` MD5 与被审库出现 2 处差异 → 物理对比发现 → 原样重新提取被审函数块（含体内注释）、重锁 SHA-256、清空库全流程重跑 → `prosrc` 原文逐字节一致、物理 diff 0 行。首轮失败记录与旧迁移文件留于 `evidence/run1-func-comment-drift/` 与 `evidence/10-physical-parity-diff-RUN1-comment-drift.txt`。
- 一致性脚本两次假阳性（注释中提及 `write_task_event_faulty` / `SECURITY DEFINER` 被误判为实际部署/授权）→ 修正判定逻辑为「仅真实 CREATE FUNCTION / 仅非注释 SQL 行」，失败日志 `00-function-body-parity-RUN1-false-positive.txt`、`11-boundary-checks-RUN1-comment-false-positive.txt` 原样保留。

## 五、边界声明

- GATE-002 保持 `PARTIAL`（12 PASS / 2 PARTIAL / 0 FAIL）；项 8 / 项 11 保持 PARTIAL，未改写。
- M1 / Runtime / 冻结 tag / M2 接口契约与设计基线 / gate-001 证据：零改动。
- 未建应用角色、未授权、未连接生产、未启用付费资源、未清理任何原始材料。
- 本阶段只完成 S1 本地演练；**未进入 S2**，等待架构按真实 diff 复核。未经下一次明确放行不进入 S2。

## 六、R1 定点修订（架构第一轮真实 diff 复核退回）

- 裁定：H-S1-001-R1（回滚对象归属）、H-S1-002-R1（验收脚本失败闭环）两项定点修订；不批准进入 S2；GATE-002 维持 PARTIAL。
- 归属修订：schema 所有权标记 + DOWN 前置断言 + 000003 UP 不覆盖既有同签名函数；函数体逐字节不变，8 表/索引/规则定义不变。
- 闭环修订：`run_s1.sh` 任何步骤失败即 `S1_DRYRUN_RESULT=FAIL` + exit 1；新增 `assert_db()` 与 `scripts/fail_drill.sh` 两组失败注入证据。
- 全新空白库重跑：`evidence/r2/` 内 `S1-RUN-FULL.log` = PASS / RUN_RC=0；`10-physical-parity-diff.txt` 0 行；`00-function-body-parity.txt` PARITY=PASS；`fail-drill-ownership.log`、`fail-drill-script.log` 均 PASS。
- 新 SHA 以 `migrations/sha256.manifest.txt` 为准；首轮真失败证据留在 `evidence/r1-assert-fail/` 与 `evidence/r1-faildrill-path/`，未删改。
- 边界：仍停在 S1；未建应用角色、未授权、未改 GATE-002 结论、未碰 M1/Runtime/冻结 tag/契约/设计基线；5433 与 5435 实例未触碰。
