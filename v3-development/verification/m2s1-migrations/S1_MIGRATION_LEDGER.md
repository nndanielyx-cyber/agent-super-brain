<!-- S1 迁移台账：版本、摘要、执行结果、回滚路径与审计事件。仅本地空白库演练，非生产。 -->

# M2.1 S1 迁移台账（v1.0）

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
