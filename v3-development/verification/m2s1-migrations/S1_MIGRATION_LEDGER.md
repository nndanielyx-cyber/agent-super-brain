<!-- S1 迁移台账：版本、摘要、执行结果、回滚路径与审计事件。仅本地空白库演练，非生产。当前 v1.1（R1 定点修订），v1.0 历史记录保留。 -->

# M2.1 S1 迁移台账（v1.1）

- 工具：golang-migrate CLI v4.20.1（外部 CLI，未自研迁移执行器）
- 数据库：独立本地空白 PostgreSQL 17.12 实例（与架构侧验证库、gate-001 实例隔离）
- 环境指纹、命令与连接信息：`evidence/00-migrate-version.txt`
- 摘要锁定文件：`migrations/sha256.manifest.txt`（6 个文件，执行前逐文件校验）
- 边界：仅限本地空白库演练；未建应用角色、未授予业务 DML、未连接生产。

## 一、版本台账

| 版本 | 名称 | up 文件 | up SHA-256 | down 文件 | down SHA-256 | 执行结果 | 回滚路径 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 000001 | create_schema | `000001_create_schema.up.sql` | `cc27342dc6722706d28125e80f52faee32ad2bc4098b09d92747d26d99474090` | `000001_create_schema.down.sql` | `369cd19003d72d8db9a5c8dcbb24f7d7a25f59cea6922a7d92d4df926a567fe5` | APPLIED_OK | `DROP SCHEMA IF EXISTS m2 RESTRICT`（无 CASCADE，非空即拒绝） |
| 000002 | create_tables | `000002_create_tables.up.sql` | `fe624a45946f75ebe82eeb864bee64156e465681345bba4bc1c1ef8902837aa8` | `000002_create_tables.down.sql` | `15306bac54f6d5cd632db4f184ba5805f9ceb7497d948dee89e747780f69e869` | APPLIED_OK | 逆序 drop 本版本 8 张表，无 CASCADE |
| 000003 | create_functions | `000003_create_functions.up.sql` | `70ff7b4253911185cd8402d42ef51554bea97b252d4493cce9b6a930e3a15c82` | `000003_create_functions.down.sql` | `96ff85d97e892c69dcb3f872b8fb104d8441137d90608075a30dc93c3a384242` | APPLIED_OK | drop 本版本所建 3 个业务函数 |

执行后状态：`schema_migrations = 3, dirty = false`；终态 8 表 / 3 函数 / 11 索引 / 2 规则。

## 二、执行审计事件（S1 dry-run，2026-12-07 22:11:24 +0800）

| 序 | 事件 | 命令/动作 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| 1 | 执行前摘要门禁 | `scripts/verify_checksum.sh` | OK（6/6） | `evidence/01-checksum-before-up.log` |
| 2 | 空白库基线清点 | 对象清单 | 0 表 / 0 函数 | `evidence/02-objects-before.txt` |
| 3 | 全量迁移 | `migrate -path ... up` | 3 个版本全部成功，exit 0 | `evidence/03-migrate-up.log`、`04-objects-after-up.txt` |
| 4 | 重复执行 | 再次 `migrate up` | `no change`，exit 0；版本与结构零差异 | `evidence/05-repeat-up.log`、`05-objects-after-repeat-up.txt`、`05-repeat-state-diff.txt`（0 行） |
| 5 | 摘要篡改阻断 | 篡改 000002 up 后重跑门禁 | `CHECKSUM_FAIL`，exit 1，执行前阻断 | `evidence/06-tamper-drill-detect.log` |
| 6 | 恢复后复核 | 还原文件再校验 | OK（6/6），exit 0 | `evidence/06-checksum-after-restore.log` |
| 7 | 回滚 000003 | `migrate down 1` | exit 0，函数清零 | `evidence/07-migrate-down.log`、`07-objects-after-down-from-3.txt` |
| 8 | 回滚 000002 | `migrate down 1` | exit 0，8 表清零 | `evidence/07-objects-after-down-from-2.txt` |
| 9 | 回滚 000001 | `migrate down 1` | exit 0，schema 清零（RESTRICT 未误删任何迁移前对象） | `evidence/07-objects-after-down-from-1.txt` |
| 10 | 终态恢复 | `migrate up` | exit 0，回到版本 3 | `evidence/08-final-up.log`、`08-objects-final.txt` |
| 11 | 迁移前后差异 | `diff` 对象清单 | 仅新增本迁移对象，无越界 | `evidence/09-before-final-diff.txt` |
| 12 | 物理等价 | 迁移库 vs 被审库（列/函数 prosrc/索引/规则） | diff 0 行，PASS | `evidence/10-physical-baseline.txt`、`10-physical-migration.txt`、`10-physical-parity-diff.txt` |
| 13 | 部署边界 | faulty 排除、无应用角色/权限语句、gate-001 未动 | 全部符合 | `evidence/11-boundary-checks.txt` |

## 三、不可原位修改规则

迁移文件一旦应用即锁定 SHA-256；后续任何变更必须走新版本号（如 000004），不得原位改写已应用文件。本轮因注释漂移修正 000003 发生在**首次演练之后、重新清空数据库重跑之前**，已按新摘要重锁并重跑全流程，第一轮证据留于 `evidence/run1-func-comment-drift/`。

## 四、回滚纪律

- `down` 仅移除本版本对象；不使用无条件 `DROP SCHEMA ... CASCADE`。
- 空白本地库可演练破坏性 down；有真实数据的环境须优先备份恢复或审查后的向前修复迁移。
- 回滚决策人：库主；本台账只记录本地演练，不构成生产回滚授权。

## 五、H-S1-001-R1 / H-S1-002-R1 定点修订（v1.1，2026-12-07 22:24 +0800）

触发：架构《给执行 Agent 的正式裁定》——S1 第一轮真实 diff 复核暂不通过，退回两项定点修订；不批准进入 S2；GATE-002 维持 PARTIAL。执行方仅改 S1 迁移工程，未建应用角色、未配置权限、未进入 S2。

### 5.1 回滚对象归属（H-S1-001-R1）

- 000001 UP 在 schema 尚无 comment 时写入归属标记 `m2-s1-migration-owned:000001`；已有 comment 的既有 schema 不被重新标记。
- 000001 DOWN 仅在标记匹配时 `DROP SCHEMA m2 RESTRICT`；既有/未标记 schema 跳过并保留，不再无条件删除。
- 000002/000003 DOWN 增加 golang-migrate 回退标记断言（DOWN 体执行时版本行为 `N-1, dirty=true`），无法证明归属即 `RAISE EXCEPTION`。
- 000003 UP 对同名同签名业务函数 fail closed，不覆盖非本版本对象；函数体本身逐字节未改。

修订后摘要（`sha256.manifest.txt` 同步重锁）：

| 版本 | up SHA-256 | down SHA-256 |
| --- | --- | --- |
| 000001 | `676c1606c0315f0a81ad2d15527ede1665cdf8043f318f198c4cb04da7712f85` | `e09102e8b39a6a2c32c1d910eb122f206cfa0b7415a1ca192575b48019571dcc` |
| 000002 | `fe624a45946f75ebe82eeb864bee64156e465681345bba4bc1c1ef8902837aa8` | `f9f7efc530d0de33f255e96ee305bddfe74f57b516cc6d131f25795652b92d56` |
| 000003 | `71c124de5af7da2bfd8a10516f9593e848af9d4e9a727adc9be1176df78bb539` | `9b82b7edae9306086bb348a0e273381f62129ca7aaf30290c51a73718d532a5a` |

### 5.2 验收脚本失败闭环（H-S1-002-R1）

- `run_s1.sh` 全部步骤改为失败即 `S1_DRYRUN_RESULT=FAIL` + exit 1：摘要门禁、up、重复执行零差异、篡改演练必须被阻断（否则 FAIL）、每级 down 的退出码与对象断言、final up 与终态断言、前后清单 diff 必须非零且含版本 3。
- 新增 `assert_db()`：版本/表数/函数数/规则数/归属标记均为显式断言，查询错误不再被 `(none)` 吞掉。
- 新增 `scripts/fail_drill.sh`：两组注入证据——既有 schema 归属演练（UP 不覆盖 comment、DOWN 不删既有 schema）与强制步骤失败演练（复制脚本注入，必须输出 FAIL 且 exit 1）。

### 5.3 全新空白库重跑证据

DROP/CREATE 重建独立本地 PG17 空白库后完整重跑（目录 `evidence/r2/`）：`S1-RUN-FULL.log` 终行 `S1_DRYRUN_RESULT=PASS`、RUN_RC=0；14 项内部断言全 OK；重复 up 零差异；篡改 exit 1；三级 down 版本 3→2→1→0 与对象逐级归零；终态 3 dirty=false / 8 表 / 3 函数 / 2 规则；物理四维 diff 0 行；`check_parity.py` PARITY=PASS；两组失败注入均 PASS。

失败留痕（未删除）：`evidence/r1-assert-fail/`（首次重跑因回退标记断言口径写反真失败，暴露闭环有效）、`evidence/r1-faildrill-path/`（注入副本路径错误首轮失败）。两轮均非代码缺陷导致的产品失败，如实保留供架构复核。

## 六、H-S1-001-R2 归属判定修订（v1.2，2026-12-07 22:47 +0800）

触发：架构 H-S1-001-R2 定点退回——R1 将「既有 schema 无 comment」误判为「本次迁移创建」。不批准进入 S2；GATE-002 继续 PARTIAL；仅限 S1 迁移工程及必要证据。

### 6.1 根因与修订

- 根因：R1 的 000001 UP 用 `obj_description(...) IS NULL` 作为写标记条件，该条件对「既有但未加注释的 schema」同样成立，因此错误授予归属标记。
- 修订：000001 UP 改为 `DO` 块内 `to_regnamespace('m2') IS NULL` 判存在；**只有实际执行 `CREATE SCHEMA m2` 的分支才写 `m2-s1-migration-owned:000001`**。既有 schema（无论 comment 为 NULL 还是外部字符串）完全不改写。
- 000001 DOWN 对三类状态分别记录：`标记匹配 → RESTRICT 删除`；`comment IS NULL → SKIP（H-S1-001-R2）`；`foreign comment → SKIP（H-S1-001-R2）`。
- 函数体、8 表/索引/规则定义、000002/000003 迁移均未改动。

### 6.2 三类归属场景原始日志（`evidence/r3/`）

| 场景 | 日志 | 关键观测 |
| --- | --- | --- |
| 既有 schema 无 comment | `fail-drill-ownership-nocomment.log` | COMMENT_BEFORE/AFTER_UP/DOWN 均为 `(none)`，DOWN 后 SCHEMA_REMAINS=1 |
| 既有 schema foreign comment | `fail-drill-ownership-foreign.log` | 全程 `foreign-owner`，DOWN 后 SCHEMA_REMAINS=1 |
| 本次创建的 schema | `fail-drill-ownership-owned.log` | UP 后标记写入，DOWN 后 SCHEMA_REMAINS=0 |
| 汇总 | `fail-drill-ownership-summary.log` | 三项均 PASS |

### 6.3 全新空白库重跑与证据

DROP/CREATE 重建 m2s1 空白库后完整重跑：`evidence/r3/S1-RUN-FULL.log` 末行 `S1_DRYRUN_RESULT=PASS`、`RUN_RC=0`；摘要门禁 0、重复 up 零差异、篡改 exit 1 且恢复后 0、三级 down 逐级归零、终态 3 dirty=false / 8 表 / 3 函数 / 2 规则；`00-function-body-parity.txt` PARITY=PASS（3194/3438/393 B 逐字节一致）；`10-physical-parity-diff.txt` 0 行；`sha256-verify.log` 全部 OK；`11-boundary-checks.txt` 应用角色 `(none)`、faulty=0、授权语句 0、5433/5435 未触碰。

SHA-256 清单重锁（以 `migrations/sha256.manifest.txt` 为准）：

| 版本 | up SHA-256 | down SHA-256 |
| --- | --- | --- |
| 000001 | `9946f5a33c04716e5b93a4d4c24dbae5903ea80e642a3230861134f42cfbc113` | `12f6b997c40ad7f75c0a11ed0d2d6905248446af889fae7231420250e9b82ca5` |
| 000002 | `fe624a45946f75ebe82eeb864bee64156e465681345bba4bc1c1ef8902837aa8` | `06640cee188d279c1bcfd7c48ba593759eb65ba7783b98cffbe3c5388708a38d` |
| 000003 | `71c124de5af7da2bfd8a10516f9593e848af9d4e9a727adc9be1176df78bb539` | `47a6be9942f65c01ee12682e3bd18b5b7310e5c800337204407a332fea3d5cdc` |

勘误：5.1 节表格中 000002.down / 000003.down 两值系当时手工转录错误；git 提交 `011936c` 内的清单实际为本节所列值，本轮未改动这两个文件（`git diff 011936c` 为空）。

### 6.4 失败与副作用留痕

- `evidence/r1-assert-fail/`、`evidence/r1-faildrill-path/`、`evidence/run1-func-comment-drift/` 等历史失败证据均未删除或覆盖。
- 本轮首次脚本注入运行产生一个与迁移无关的 shell 副作用文件 `migrate`（120 B，内容 `.run_s1_inject.sh: line 81: 11: Bad file descriptor`）；已删除并将注入副本改为从 `/tmp` 运行。首轮日志保留为 `fail-drill-script-RUN1-fd-leak-retained.log`，副作用说明见 `fail-drill-script-RUN1-side-effect-note.txt`；修复后重跑 `fail-drill-script.log` = PASS / exit 1 闭环有效。摘要门禁在副作用发生前后均校验通过。

## 七、H-S1-001-R3 归属标记碰撞修订（v1.3，2026-12-07 22:56 +0800）

触发：架构复核 `011936c → 92d661f`，前九项已通过，唯一剩余问题为归属标记碰撞——历史 schema 的 comment 若恰为 `m2-s1-migration-owned:000001`，R2 的 DOWN 会误删。S1 暂不通过、不放行 S2；GATE-002 继续 PARTIAL。

### 7.1 归属证明机制重构

- 不再以固定 comment 作为授权删除的依据。000001 UP 仅在 `to_regnamespace('m2') IS NULL` 的真实 CREATE 分支中，于**同一事务**内向库外账本 `public.m2s1_owned_objects` 写入 `version / object_kind / object_oid / marker`；comment 保留为人工可读副证据。
- 000001 DOWN 的主证据是账本记录中的 `object_oid`：账本表不存在或无 version 1 记录 → SKIP；当前 schema OID 与账本 OID 不符 → SKIP；OID 匹配但 comment 与账本 marker 不一致 → `RAISE EXCEPTION` fail closed；仅双因子一致才 `DROP SCHEMA m2 RESTRICT`，随后清理账本记录并在空表时删除账本表。
- 账本位于 `public`，不属于 `m2` schema；物理一致性四维 dump 与 `m2` 对象清单均不受影响。`DROP SCHEMA ... CASCADE` 仍禁止（`11-boundary-checks.txt`: cascade_hits=0）。

### 7.2 四组归属场景原始日志（`evidence/r4/`）

| 场景 | 日志 | 关键观测 |
| --- | --- | --- |
| 1/4 既有 schema 无 comment | `fail-drill-ownership-nocomment.log` | COMMENT 全程 `(none)`，UP/DOWN 后账本记录 0，DOWN 后 schema 保留=1 |
| 2/4 既有 schema foreign comment | `fail-drill-ownership-foreign.log` | 全程 `foreign-owner`，账本记录 0，schema 保留=1 |
| 3/4 **既有 schema + 相同归属标记** | `fail-drill-ownership-marker-collision.log` | COMMENT 全程 `m2-s1-migration-owned:000001`，**UP 后账本记录仍为 0**，DOWN 后 schema 保留=1 |
| 4/4 本次创建的 schema | `fail-drill-ownership-owned.log` | UP 后账本 1 条且 `LEDGER_OID_MATCHES=1`，DOWN 后 schema=0、账本表清理 |
| 汇总 | `fail-drill-ownership-summary.log` | 四项均 PASS；`fail-drill-script.log` 强制失败仍 FAIL + exit 1 |

### 7.3 全新空白库重跑与证据

DROP/CREATE 重建 m2s1 空白库后完整重跑：`evidence/r4/S1-RUN-FULL.log` 末行 `S1_DRYRUN_RESULT=PASS`、`RUN_RC=0`；摘要门禁 0、重复 up 零差异、篡改 exit 1 且恢复后 0、三级 down 逐级归零、终态 3 dirty=false / 8 表 / 3 函数 / 2 规则；`00-function-body-parity.txt` PARITY=PASS；`10-physical-parity-diff.txt` 0 行；`sha256-verify.log` 全部 OK；`11-ownership-ledger.txt` 账本位于 public、1 条记录、OID 与 marker 均匹配；`11-boundary-checks.txt` 应用角色 `(none)`、faulty=0、授权语句 0、CASCADE 0、5433/5435 未触碰。

SHA-256 清单重锁（以 `migrations/sha256.manifest.txt` 为准）：

| 版本 | up SHA-256 | down SHA-256 |
| --- | --- | --- |
| 000001 | `eedec4b34ee49ec2319d5f35cf96c2298249fa7a333f773fbb76ab8e46bbe868` | `606c7f1a7133d952cfb5312eb466d6f770c8b4a5ad8be03fb327a1d60282bb2b` |
| 000002 | `fe624a45946f75ebe82eeb864bee64156e465681345bba4bc1c1ef8902837aa8` | `06640cee188d279c1bcfd7c48ba593759eb65ba7783b98cffbe3c5388708a38d` |
| 000003 | `71c124de5af7da2bfd8a10516f9593e848af9d4e9a727adc9be1176df78bb539` | `47a6be9942f65c01ee12682e3bd18b5b7310e5c800337204407a332fea3d5cdc` |

### 7.4 历史证据保留

`evidence/r1-*`、`r2/`、`r3/`、`run1-func-comment-drift/` 等历史失败与运行证据全部未删改。本轮首次四场景日志在统一编号前留存于 `evidence/r4-before-renumber/`；物理对比首次输出因证据标题简写产生 8 行标题差异，原文件保留为 `10-physical-parity-diff-RUN1-header-only.txt`，按基线标题重生成后为 0 行，对象定义本身始终一致。

## 八、H-S1-001-R4 账本表自身归属修订（v1.4，2026-12-07 23:09 +0800）

触发：架构复核 `92d661f → f42cc3a`，R3 九项通过；新增阻断问题为账本表自身归属不明——`CREATE TABLE IF NOT EXISTS` 会复用历史空表，DOWN 可能连历史表一起删。S1 暂不通过、不放行 S2；仅整改 H-S1-001 账本表归属证明及测试；GATE-002 继续 PARTIAL。

### 8.1 账本表创建归属证明

- 000001 UP 现在**先**检查 `to_regclass('public.m2s1_owned_objects')`：若账本表已存在，立即 `RAISE EXCEPTION 'H-S1-001-R4: pre-existing ... fail closed, no adoption'`；不再有 `IF NOT EXISTS` 复用路径。
- 只有本次实际 `CREATE TABLE` 才写入 version=0 创建凭证：`object_kind='ledger'`、`object_oid` 为账本表自身 OID、`marker` 为随机 nonce；同一事务内把 `'m2-s1-ledger-owned:000001:' || nonce` 写为账本表 comment，形成 OID + nonce 双向绑定。随后写 version=1 schema 归属记录。
- 000001 DOWN 保留 R3 的 schema OID 主证据逻辑；删除 schema 与 version=1 记录后，只有当 version=0 凭证的 OID 与表 comment 双向匹配时才 `DROP TABLE`；凭证缺失或被篡改则打印 `ledger creation proof absent/mismatch - ledger table RETAINED` 并保留账本表。全程无 CASCADE。

### 8.2 五组归属场景原始日志（`evidence/r5/`）

| 场景 | 日志 | 关键观测 |
| --- | --- | --- |
| 1/5 既有 schema 无 comment | `fail-drill-ownership-nocomment.log` | COMMENT 全程 `(none)`，账本记录 0，schema 保留=1 |
| 2/5 既有 schema foreign comment | `fail-drill-ownership-foreign.log` | 全程 `foreign-owner`，账本记录 0，schema 保留=1 |
| 3/5 既有 schema + 相同 marker | `fail-drill-ownership-marker-collision.log` | COMMENT 全程 marker，UP 后账本=0，DOWN 后 schema=1 |
| 4/5 本次创建 schema + 账本 | `fail-drill-ownership-owned.log` | 账本 2 条（version 0/1）、OID 匹配=1、创建凭证=1；DOWN 后 schema=0 且账本表清理 |
| 5/5 **历史空账本表碰撞** | `fail-drill-ownership-ledger-collision.log` | `UP_SQL_RC=3` + ERROR 含 `H-S1-001-R4`、`SCHEMA_AFTER_UP=0`、`DOWN_SQL_RC=0`、`LEDGER_TABLE_AFTER_UPDOWN=1`，结构串与行数 0 前后完全一致 |
| 汇总 | `fail-drill-ownership-summary.log` | 五项均 PASS；`fail-drill-script.log` 强制失败仍 FAIL + exit 1 |

### 8.3 全新空白库重跑与证据

DROP/CREATE 重建 m2s1 空白库后完整重跑：`evidence/r5/S1-RUN-FULL.log` 末三行为 `S1_DRYRUN_RESULT=PASS` / `S1_DRYRUN_COMPLETE` / `RUN_RC=0`（原始日志内显式记录）；摘要门禁 0、重复 up 零差异、篡改 exit 1 且恢复后 0、三级 down 逐级归零、终态 3 dirty=false / 8 表 / 3 函数 / 2 规则；`00-function-body-parity.txt` PARITY=PASS；`10-physical-parity-diff.txt` 0 行；`sha256-verify.log` 全部 OK；`11-ownership-ledger.txt` 账本在 public、2 条记录、创建凭证=1、schema OID 匹配=1；`11-boundary-checks.txt` 应用角色 `(none)`、faulty=0、授权语句 0、CASCADE 0、5433/5435 未触碰。

SHA-256 清单重锁（以 `migrations/sha256.manifest.txt` 为准）：

| 版本 | up SHA-256 | down SHA-256 |
| --- | --- | --- |
| 000001 | `57c736a830adad42131bec83c5ad325d2a1db84b3cb9aa83c072e99955644339` | `b309891598061bea423e8bd5ed8c9cd871db6a488280685dc5d30c6c26e47ed1` |
| 000002 | `fe624a45946f75ebe82eeb864bee64156e465681345bba4bc1c1ef8902837aa8` | `06640cee188d279c1bcfd7c48ba593759eb65ba7783b98cffbe3c5388708a38d` |
| 000003 | `71c124de5af7da2bfd8a10516f9593e848af9d4e9a727adc9be1176df78bb539` | `47a6be9942f65c01ee12682e3bd18b5b7310e5c800337204407a332fea3d5cdc` |

### 8.4 失败留痕

首次五场景演练在 4/5「本次创建」步骤真失败：账本表 comment 带前缀而 version=0 marker 仅存 nonce，双向绑定查询返回 `LEDGER_CREATION_PROOF=0`。失败原始日志保留于 `evidence/r5-before-proof-fix/`；修复为 `'m2-s1-ledger-owned:000001:' || marker` 后重锁 SHA、重跑五场景全 PASS。该失败是校验逻辑真实暴露，未删改、未改写为 PASS。首次成功运行的完整日志（当时 RUN_RC 仅由外层 shell 显示、未写入文件）原样保留于 `evidence/r5-before-rrc-run/`；为满足「原始日志明确记录 RUN_RC=0」再次全新库重跑并把退出码写入日志。r1/r2/r3/r4 全部历史证据同样未覆盖。

### 8.5 R4 续轮定点修订（账本凭证验证顺序，证据目录 evidence/r6）

架构复核基线 `887f3b6`：R4 已通过十项不重复整改；唯一阻断为 000001 DOWN 先读 version=1 并 `DROP SCHEMA`、最后才校验 version=0 账本凭证——即先用了账本记录授权删除，再证明账本可信。本轮只改验证顺序及对应测试。

- **顺序修复**：000001 DOWN 三步化。STEP 1 先查账本表 comment 前缀；无 `m2-s1-ledger-owned:000001:` 前缀的历史/外部账本表 SKIP 且完全不读 version=1。前缀匹配者必须 version=0 的 OID + nonce 与表 comment 双向绑定成立（`v_proof=1`），否则 `RAISE EXCEPTION 'H-S1-001-R4: ledger creation proof missing or tampered'`——schema 保留、账本表保留、不执行 DROP。STEP 2 仅在账本可信后读取 version=1 并做 OID/marker 校验。STEP 3 双凭证成立才 `DROP SCHEMA m2 RESTRICT` + 清理 version=1 + DROP 账本表。无 CASCADE。
- **六场景原始日志**（`evidence/r6/`）：前五组 `fail-drill-ownership-{nocomment,foreign,marker-collision,owned,ledger-collision}.log` 全部复跑 PASS，断言未削弱；历史空账本表场景 DOWN 输出变为 `SKIP - ledger table is foreign/historical ... no version=1 record trusted`、`DOWN_SQL_RC=0`、结构与行数不变。
- **6/6 凭证破坏演练** `fail-drill-ownership-proof-tamper.log`：正常 UP 后 `SCHEMA_BEFORE_TAMPER=1`、`CREATION_PROOF_BEFORE=1`；变体 A 删除 version=0、保留 version=1 → `VARIANT_A_DOWN_SQL_RC=3` + ERROR 含 `H-S1-001-R4`，`VARIANT_A_SCHEMA_AFTER_DOWN=1`、`VARIANT_A_LEDGER_TABLE_AFTER_DOWN=1`、`VARIANT_A_VERSION1_AFTER_DOWN=1`；变体 B 篡改 version=0 nonce → `VARIANT_B_DOWN_SQL_RC=3` + 同一错误码，schema / 账本表 / version=1 同样三项全保留。`OWNERSHIP_PROOF_TAMPER_DRILL=PASS`。
- **全新空白库重跑**：`evidence/r6/S1-RUN-FULL.log` 末三行 `S1_DRYRUN_RESULT=PASS` / `S1_DRYRUN_COMPLETE` / `RUN_RC=0`；摘要门禁 0、重复 up 零差异、篡改 exit 1 且恢复后 0、三级 down 逐级归零、终态 3 dirty=false / 8 表 / 3 函数 / 2 规则；`sha256-verify.log` 全 OK；`00-function-body-parity.txt` PARITY=PASS；`10-physical-parity-diff.txt` 0 行；`11-ownership-ledger.txt` 账本在 public、2 条、创建凭证=1、schema OID 匹配=1；`11-boundary-checks.txt` 应用角色 `(none)`、faulty=0、授权语句 0、CASCADE 0、5433/5435 未触碰。
- **真实 diff**：`evidence/r6/00-pre-post-diff.txt`（`git diff 887f3b6` 的 S1 迁移文件部分）。
- **本轮变更的 SHA-256**：`000001_create_schema.down.sql` = `3b3c7d5a40daef315e1b6ab618b23e3c0cbb91997cd21cf2fca7b36a3379dd86`（up 及 000002/000003 六个文件中其余五个 hash 未变，完整清单以 `migrations/sha256.manifest.txt` 为准）。
- **留痕**：r1–r5 全部历史证据未删改；本轮六场景与完整运行均一次通过，无失败可归档；`fail-drill-script.log` 强制步骤失败仍为 FAIL + exit 1。
