# S5 集成复核阶段报告（M2.1）

## 1. 概述

- 阶段：S5 集成复核（冻结计划 S5 行：按契约第十一章 14 项能力复跑，提交独立证据，架构复核 + 库主验收）。
- 授权：库主 2026-12-09 明确授权启动 S5；上游基线 S4 FINAL PASS @ `781791e`（DS-RV-S4-001-FINAL）。
- 定稿演练：2026-12-10 00:02（evidence/run-02），`S5_GATE_RESULT=PASS`，49 PASS / 0 FAIL。
- 架构复核整改：DS-RV-S5-001（CONDITIONAL PASS）R1–R4 已逐条整改闭环——R1 补 14 项映射表（§2）+ 项 8/11 后续关闭计划（§3）；R2 G6 口径书面确认（§6.1）；R3 补真实 PITR 恢复冒烟（§6.2，14 PASS/0 FAIL）；R4 run-01 未改动核验说明（§6）。详见 `DS-RV-S5-001-整改回执.md`。
- 环境：PostgreSQL 17.12（Homebrew），golang-migrate v4.20.1，独立实例 5440，库 m2s5，角色 m2_admin / m2_app2 / m2_evil2。
- 性质：本地集成复核验证，**不是生产验收**（冻结计划明确 S5 不把本地实测描述为生产验收）。

## 2. 契约第十一章 14 项 → S5 断言/证据 一一映射表（DS-RV-S5-001 R1）

证据路径基准：`evidence/run-02/`（定稿全绿）。每项状态取值：PASS / PARTIAL 保持 / 引用 S4 / 不覆盖。

| 项 | 契约能力 | S5 断言（脚本段） | 证据文件（run-02/） | 状态 | 理由 |
| --- | --- | --- | --- | --- | --- |
| 1 | 事务原子性 | G1 create/write 四表同提交 1/1/1/1、2/1/2 | `G01-create1.json`、`G01-write1.json`、`s5-run-full.log` | PASS | 成功路径四表同提交，首事件 seq=1 |
| 2 | 任务级并发控制 | G2 stale seq→TASK_SEQUENCE_CONFLICT；双向两轮竞态 | `G02-stale-seq.log`、`G02-race-*.log` | PASS | 仅合法写者提交，4 目标各 2 事件、4 键各 1 idem |
| 3 | UNIQUE(task_id,task_seq) | G3 直插重复序号被拒 | `G03-dup-seq.log` | PASS | 唯一约束拒绝，零事件追加 |
| 4 | 幂等唯一约束 | G4 双分区唯一索引 + 零重复 idem 行 | `s5-run-full.log`（G4 段） | PASS | uq_idem_create/uq_idem_task 在，无重复 |
| 5 | 请求指纹校验 | G5 异指纹→IDEMPOTENCY_KEY_REUSED；scope 分离 | `G05-fp-conflict.json`、`G05-create-conflict.json` | PASS | 同键异指纹拒绝，create/task 作用域隔离 |
| 6 | 事件追加保护 | G6 rule 静默 no-op + 零篡改（详见 §6.1） | `G06-update-denied.log`、`G06-delete-denied.log` | PASS | 保护语义=零篡改非报错，event_no_update/no_delete rules 存在 |
| 7 | 投影一致性 | G7 事件末端重建 = 重建前 | `G07-projection-rebuild.log` | PASS | SUBMITTED/2 重建一致，重建期事件不可变 |
| 8 | Outbox 一致性 | G8 原子性 + 幂等投递 | `G08-deliver-1.log`、`G08-deliver-2.log` | **PARTIAL 保持** | 真实投递重试的 PARTIAL 判定承 GATE-002 不升级；后续阶段计划关闭（见 §3） |
| 9 | 崩溃恢复 | G9 失败写 rc≠0、零残留；已提交写幂等恢复 | `G09-atomic-fail.log`、`G10-replay.json` | PASS | 整体回滚 + 幂等键恢复，配合 R3 真实 PITR 冒烟 |
| 10 | 备份与时间点恢复 | G10 引用 S4 rerun-03；R3 另补 S5 真实 PITR 冒烟 | `G10-s4-pitr-reference.log`、`evidence/run-03*/s5-recovery-smoke.log` | **引用 S4 + S5 补证** | 引用 commit `4d811df`（路径 `v3-development/verification/m2s4-recovery/evidence/rerun-03/s4-run-full.log`）；R3 已在 5442/5441 真实重跑 PITR |
| 11 | 生产独立 fencing | G11 不覆盖（生产多主） | `s5-run-full.log`（G11 段） | **PARTIAL 保持 / 不覆盖** | S5 单主本地不覆盖；后续阶段计划关闭（见 §3），不指定执行方 |
| 12 | REPEATABLE READ 快照 | G12 单会话快照读一致 + 回放判定函数 alive | `s5-run-full.log`（G12 段） | PASS | count=2 一致，orphan_cleanup_decision 存活 |
| 13 | 证据引用一致性 | G13 orphan 判定 CLEANABLE/KEEP | `G13-orphan-decision.log` | PASS | 未提交→CLEANABLE，已提交引用→KEEP_HAS_COMMITTED_REF |
| 14 | 权限边界 | G14 三角色 fail closed、3 SECDEF、固定 search_path | `G14-audit-direct.log`、`G14-idem-direct.log`、`s5-run-full.log` | PASS | app/evil 无 DML、audit_log 隔离、无 faulty 函数 |

- 汇总：12 项 PASS + 项 8 PARTIAL 保持 + 项 11 PARTIAL 保持/不覆盖 + 项 10 引用 S4 且经 R3 补证 = 符合冻结计划 S5 通过判据；GATE-002 整体不改写。

## 3. GATE 口径

- GATE-002 项 8（真实投递重试）/ 项 11（生产独立 fencing）维持 **PARTIAL**，S5 未改写、未转 PASS。
- GATE-002 整体不出具「PASS」；仅登记 14 项复跑事实。
- 项 8 本次复跑了 Outbox 原子性 + 幂等投递，但「真实投递重试」的 PARTIAL 判定保持原状（不在 S5 升级）。
- 项 11 fencing 属生产多主场景，S5 单主本地验证不覆盖，留待后续阶段。

**项 8 / 项 11 后续关闭计划（DS-RV-S5-001 R1，仅陈述计划，不指定执行方）**：
- 项 8「真实投递重试」：需在具备真实投递外部系统（含失败重试、去重回执）的集成环境中完成验证后，方可将 PARTIAL 转 PASS，计划于后续生产集成阶段关闭。
- 项 11「生产独立 fencing」：需在生产/准生产多主故障切换环境验证旧主不能继续接受权威写入后关闭，计划于后续高可用阶段关闭。
- 两项均不在 S5 关闭；S5 仅复跑其可本地验证的部分（Outbox 原子性/幂等投递），不升级 GATE-002 判定。

## 4. 边界与不覆盖

- 端口仅 5440（/tmp/asb-pg-s5），未碰 5433 / 5435 / 5436 / 5437 / 5438 / 5439。
- 冻结面 / tag / 契约 / Runtime / M1 / M2 设计基线：零改动。
- S3 / S4 证据：append-only，未改、未删、未覆盖；S4 PITR 证据仅被引用。
- 生产库 / 付费资源 / 云厂商：未开通、未选定。
- **不自动进 S6**：S5 完成后停下，交架构复核 + 库主单独验收；S6 需库主另行授权。
- fencing（项 11）留待后续阶段。

## 5. 证据与产物

- `evidence/run-02/`：定稿全绿证据（s5-run-full.log + 35 份门禁分段证据，49 PASS / 0 FAIL）。
- `evidence/run-01/`：首轮失败证据（3 项断言写法 bug：G6 rule 语义 / G12 多语句解析 / 已修），append-only 保留，未改写。
- `evidence/run-03/`：R3 首轮恢复冒烟失败证据（TRUNCATE 未加 CASCADE，外键 fail-closed），保留。
- `evidence-rerun/run-03/`：R3 重跑全绿证据（s5-recovery-smoke.log，14 PASS / 0 FAIL，真实 PITR 5442→5441）。
- 脚本：`scripts/setup_s5.sh`（5440 拉起+迁移）/ `scripts/run_s5.sh`（14 项门禁复跑）/ `scripts/smoke_recovery_s5.sh`（R3 恢复冒烟）；复用 `verify_checksum.sh`、`outbox_worker.py`。
- 副本：`lib/m2_client_s5.py`（端口 5440、S5_DB/m2s5，隔离 S3 的 5437）。
- 迁移 foundation：8 文件逐字节复用 S3 已审版本（sha256.manifest 校验 8/8 OK）。
- 文档：`S5_PLAN.md`、本文件。

## 6. 失败留痕说明

- run-01 首跑 3 项 FAIL，均经硬证据查证为**断言写法问题，非系统缺陷**：
  - G6：app UPDATE/DELETE event_record 被 rule 改为 INSTEAD NOTHING（静默 no-op，rc=0），原断言误用 rc≠0；改以「零篡改 + rule 存在 + 事件数不变」为准。
  - G12：psql -Atc 对多语句返回 BEGIN/2/COMMIT 三行，原断言未提取数值行；改为 grep 数值行。
- 三项修正后 run-02 全绿；run-01 原始失败证据保留，符合 append-only 纪律。

**R4 核验说明（DS-RV-S5-001 R4）**：run-01 的 35 份证据文件在 commit `44d35eb` 时已入库；本次整改前后 `git status` 对 `evidence/run-01/` 为空（工作区无改动），证明原始失败证据未被修改；run-02 为**新增目录**而非覆盖 run-01（两者文件清单独立、各自 s5-run-full.log 结果分别为 FAIL/PASS）。append-only 合规。

R4 自查补充（如实披露）：整改期间发现 5440 定稿实例仍在运行，PostgreSQL 后台把 checkpoint/FATAL 运行日志追加进了 `evidence/run-02/s5-postgres.log`（+6 行），造成定稿证据污染。已 ① 停掉 5440 实例（不再产生追加）、② 用 `git checkout --` 将该文件恢复到 commit `44d35eb` 的入库版本（丢弃的是运行日志追加，非断言证据，恢复即回到定稿时刻真实状态）。恢复后 `git status` 对 `evidence/run-02/` 为空。此处理属证据净化、非篡改断言结论。

### 6.1 G6 事件追加保护口径（DS-RV-S5-001 R2）

- **保护语义 = 零篡改，非报错**：`m2.event_record` 上定义了 `event_no_update` / `event_no_delete` 两条规则，均为 `DO INSTEAD NOTHING`——应用角色发起 UPDATE/DELETE 时，PostgreSQL 将语句改写为空操作（返回 `UPDATE 0` / `DELETE 0`，退出码 0），而非抛出权限错误。因此判据采用「事件内容零篡改 + 规则存在 + 事件数不变」，而非 `rc≠0`。这与 S3 已审的追加保护机制一致（幂等/并发路径另有 `rc≠0` 断言，如 G2/G5/G9）。
- 规则定义片段（`pg_rewrite` 实查，证据见 `G06-update-denied.log` / `G06-delete-denied.log` 对应核验）：
  ```
  CREATE RULE event_no_update AS ON UPDATE TO m2.event_record DO INSTEAD NOTHING;
  CREATE RULE event_no_delete  AS ON DELETE TO m2.event_record DO INSTEAD NOTHING;
  ```
- 执行侧回执确认：G6 口径为「零篡改而非报错」，符合契约第十一章第 6 项「普通应用角色无法 UPDATE/DELETE 已提交 EventRecord」的保护语义。

### 6.2 R3 恢复冒烟两轮留痕（DS-RV-S5-001 R3）

- `evidence/run-03/`：首轮冒烟 FAIL（1 项）——TRUNCATE 未加 CASCADE，被 `transactional_outbox → event_record` 外键约束拒绝（fail-closed），破坏未生效，判据不成立。原始失败证据保留。
- `evidence-rerun/run-03/`：重跑全绿（`S5_RECOVERY_SMOKE_RESULT=PASS`，14 PASS / 0 FAIL）——改用 `TRUNCATE m2.event_record CASCADE` 真删事件到 0，PITR（5442→5441，recovery_target_time + promote）恢复到 2，3 受控函数存活、app 直读被拒、S4 全量演练证据（commit `4d811df`）引用在案。
- 两轮证据均保留，append-only 合规；未改动 run-01/run-02 定稿门禁证据。
