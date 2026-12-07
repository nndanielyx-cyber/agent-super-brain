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

## 七、R2 定点修订（架构第二轮真实 diff 复核退回）

- 裁定：H-S1-001-R2——000001 UP 将「既有 schema 无 comment」误判为本次创建；定点修订归属判定，不批准 S2；GATE-002 继续 PARTIAL。
- 修订：000001 UP 用 `to_regnamespace('m2')` 判存在，仅实际 `CREATE SCHEMA` 的分支写归属标记；既有 schema 的 comment（NULL 或外部字符串）原样保留。000001 DOWN 对「标记匹配 / 无 comment / foreign comment」三类分别记录并只对第一类 RESTRICT 删除。
- 三场景原始日志（`evidence/r3/`）：`fail-drill-ownership-nocomment.log`（COMMENT 全程 `(none)`、DOWN 后 schema 保留）、`fail-drill-ownership-foreign.log`（全程 `foreign-owner`、DOWN 后 schema 保留）、`fail-drill-ownership-owned.log`（本次创建标记写入、DOWN 后 schema 清零）；`fail-drill-ownership-summary.log` 三项 PASS。
- 全新空白库重跑：`S1-RUN-FULL.log` = `S1_DRYRUN_RESULT=PASS` / `RUN_RC=0`；`sha256-verify.log` 全部 OK；`00-function-body-parity.txt` PARITY=PASS；`10-physical-parity-diff.txt` 0 行；`11-boundary-checks.txt` 应用角色 `(none)` / faulty=0 / 授权语句 0 / 5433、5435 未触碰；`fail-drill-script.log` 强制步骤失败仍为 FAIL + exit 1。
- 真实 diff：`evidence/r3/00-pre-post-diff.txt`（`git diff 011936c` 的 S1 迁移文件部分）；新 SHA 以 `migrations/sha256.manifest.txt` 为准。
- 留痕：历史失败证据未删改；本轮注入副本的 shell 副作用文件已删除且脚本改从 `/tmp` 运行，首轮日志与说明分别保留为 `fail-drill-script-RUN1-fd-leak-retained.log`、`fail-drill-script-RUN1-side-effect-note.txt`。
- 边界：仍停在 S1；未创建应用角色、未配置权限、未进入 S2；GATE-002 PARTIAL 未改；M1/Runtime/冻结契约/设计/冻结 tag/gate-001 原始证据零改动。

## 八、R3 定点修订（归属标记碰撞）

- 裁定：H-S1-001-R3——固定 comment 可被历史对象碰巧持有，DOWN 仅凭 comment 会误删；S1 暂不通过、不放行 S2；只改 H-S1-001 归属证明机制及测试证据。
- 机制：000001 UP 仅在真实 CREATE 分支向 `public.m2s1_owned_objects` 写入对象 OID 与 marker（同事务）；000001 DOWN 以账本 OID 为主证据、comment 为副证据，账本缺失/OID 不符一律 SKIP，OID 匹配但 marker 漂移则 fail closed，仅双因子一致才 RESTRICT 删除并清理账本。未更换标记字符串规避问题，未使用 CASCADE。
- 四场景原始日志（`evidence/r4/`）：无 comment / foreign comment / **相同归属标记碰撞** / 本次创建，各自独立日志均 PASS；碰撞场景关键证据为 `COMMENT_BEFORE_UP=COMMENT_AFTER_UP=m2-s1-migration-owned:000001` 且 `LEDGER_RECORDS_AFTER_UP=0`、`SCHEMA_REMAINS_AFTER_DOWN=1`。
- 全新空白库重跑：`S1-RUN-FULL.log` = PASS / RUN_RC=0；`sha256-verify.log` 全 OK；`00-function-body-parity.txt` PARITY=PASS；`10-physical-parity-diff.txt` 0 行；`11-ownership-ledger.txt` 账本在 public、1 条、OID/marker 均匹配；`11-boundary-checks.txt` 应用角色 `(none)`、faulty=0、授权语句 0、CASCADE 0、5433/5435 未触碰。
- 真实 diff：`evidence/r4/00-pre-post-diff.txt`（`git diff 92d661f` 的 S1 迁移文件部分）；新 SHA 以 `migrations/sha256.manifest.txt` 为准。
- 留痕：r1/r2/r3 全部历史证据未覆盖；本轮统一编号前的注入日志存于 `r4-before-renumber/`，物理对比首次标题差异文件存于 `10-physical-parity-diff-RUN1-header-only.txt`。
- 边界：仍停在 S1；未建应用角色、未授权、未进入 S2；GATE-002 PARTIAL 未改；M1/Runtime/冻结契约/设计/冻结 tag/gate-001 原始证据零改动。

## 九、R4 定点修订（账本表自身归属）

- 裁定：H-S1-001-R4——R3 已通过的九项不重复整改；新阻断问题是账本表用 `CREATE TABLE IF NOT EXISTS` 复用了历史空表，DOWN 可能连历史表一起删。仅改账本表归属证明及测试；S1 暂不通过、不放行 S2。
- 机制：UP 先检查账本表是否已存在，存在即 `RAISE EXCEPTION`（H-S1-001-R4），不再有复用路径；本次创建时写 version=0 凭证（账本表自身 OID + 随机 nonce，并与表 comment 双向绑定）。DOWN 仅在凭证 OID 与 nonce 双向匹配时才 DROP TABLE，否则保留账本表；schema 侧 R3 的 OID 主证据逻辑不变；无 CASCADE。
- 五场景原始日志（`evidence/r5/`）：`fail-drill-ownership-{nocomment,foreign,marker-collision,owned,ledger-collision}.log` 全 PASS；新增 5/5 关键证据 `UP_SQL_RC=3` + ERROR 含 H-S1-001-R4、`SCHEMA_AFTER_UP=0`、`DOWN_SQL_RC=0`、`LEDGER_TABLE_AFTER_UPDOWN=1`、结构串与行数 0 前后完全一致。
- 全新空白库重跑：`S1-RUN-FULL.log` 末三行显式 `S1_DRYRUN_RESULT=PASS` / `S1_DRYRUN_COMPLETE` / `RUN_RC=0`；`sha256-verify.log` 全 OK；PARITY=PASS；物理四维 diff 0 行；`11-ownership-ledger.txt` 账本在 public、2 条记录、创建凭证=1、schema OID 匹配=1；`11-boundary-checks.txt` 应用角色 `(none)`、faulty=0、授权语句 0、CASCADE 0、5433/5435 未触碰。
- 真实 diff：`evidence/r5/00-pre-post-diff.txt`（`git diff f42cc3a` 的 S1 迁移文件部分）；新 SHA 以 `migrations/sha256.manifest.txt` 为准。
- 留痕：首次演练因 nonce 前缀不一致真失败（`LEDGER_CREATION_PROOF=0`），原始日志保留于 `r5-before-proof-fix/`；修正双向绑定表达式后重锁 SHA、重跑全 PASS，未把失败改写为 PASS。首次成功运行日志（RUN_RC 仅显示于终端）保留于 `r5-before-rrc-run/`，再次全新库重跑将 RUN_RC=0 写入原始日志。r1/r2/r3/r4 历史证据未覆盖。
- 边界：仍停在 S1；未建应用角色、未授权、未进入 S2；GATE-002 PARTIAL 未改；M1/Runtime/冻结契约/设计/冻结 tag/gate-001 原始证据零改动。

## 十、R4 续轮定点修订（账本凭证验证顺序）

- 裁定：H-S1-001-R4 续——R4 十项已通过不重复整改；唯一新阻断为 down.sql 先读 version=1 并 DROP SCHEMA、最后才验证 version=0 账本凭证。先使用账本记录授权删除、后证明账本可信，顺序颠倒。S1 暂不通过、不放行 S2；仅修复验证顺序及对应测试。
- 机制：000001 DOWN 改为三步。STEP 1 先证明账本表：comment 无本次前缀的历史/外部账本表 SKIP 且完全不读 version=1；前缀匹配则 version=0 的 OID + nonce 必须与表 comment 双向绑定，否则 `RAISE EXCEPTION` H-S1-001-R4（schema 与账本表均保留、不执行 DROP）。STEP 2 账本可信后才读 version=1 做 OID/marker 校验。STEP 3 双凭证成立才 RESTRICT 删除 schema 并清理账本。无 CASCADE。
- 六场景原始日志（`evidence/r6/`）：前五组全 PASS 且断言未削弱；新增 6/6 `fail-drill-ownership-proof-tamper.log`，两个变体（删除 version=0 / 篡改 nonce）均 `DOWN_SQL_RC=3` + ERROR 含 H-S1-001-R4，schema=1、账本表=1、version=1=1 三项全保留。
- 全新空白库重跑：`S1-RUN-FULL.log` 末三行显式 `S1_DRYRUN_RESULT=PASS` / `S1_DRYRUN_COMPLETE` / `RUN_RC=0`；SHA 全 OK；PARITY=PASS；物理四维 diff 0 行；账本 public、2 条、创建凭证=1、schema OID 匹配=1；边界应用角色 `(none)`、faulty=0、授权语句 0、CASCADE 0、5433/5435 未触碰。
- 真实 diff：`evidence/r6/00-pre-post-diff.txt`（`git diff 887f3b6` 的 S1 迁移文件部分）；新 SHA 以 `migrations/sha256.manifest.txt` 为准（本轮仅 000001 down 变更）。
- 留痕：r1–r5 历史证据未覆盖；本轮六场景与完整运行均一次通过，无失败可归档；脚本强制失败闭环仍 FAIL + exit 1。
- 边界：仍停在 S1；未建应用角色、未授权、未进入 S2；GATE-002 PARTIAL 未改；M1/Runtime/冻结契约/设计/冻结 tag/gate-001 原始证据零改动。
