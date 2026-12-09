# S5 集成复核阶段报告（M2.1）

## 1. 概述

- 阶段：S5 集成复核（冻结计划 S5 行：按契约第十一章 14 项能力复跑，提交独立证据，架构复核 + 库主验收）。
- 授权：库主 2026-12-09 明确授权启动 S5；上游基线 S4 FINAL PASS @ `781791e`（DS-RV-S4-001-FINAL）。
- 定稿演练：2026-12-10 00:02（evidence/run-02），`S5_GATE_RESULT=PASS`，49 PASS / 0 FAIL。
- 环境：PostgreSQL 17.12（Homebrew），golang-migrate v4.20.1，独立实例 5440，库 m2s5，角色 m2_admin / m2_app2 / m2_evil2。
- 性质：本地集成复核验证，**不是生产验收**（冻结计划明确 S5 不把本地实测描述为生产验收）。

## 2. 14 项门禁复跑结果（契约第十一章）

| 项 | 能力 | 复跑断言 | 结果 |
| --- | --- | --- | --- |
| 1 | 事务原子性 | create/write 四表同提交 1/1/1/1、2/1/2；首事件 seq=1 | PASS |
| 2 | 任务级并发控制 | stale seq → TASK_SEQUENCE_CONFLICT；双向两轮竞态 4 目标各 2 事件、4 键各 1 idem | PASS |
| 3 | UNIQUE(task_id,task_seq) | 直插重复序号被拒、零事件追加 | PASS |
| 4 | 幂等唯一约束 | uq_idem_create/uq_idem_task 双分区唯一索引在；零重复 idem 行 | PASS |
| 5 | 请求指纹校验 | 同键异指纹 → IDEMPOTENCY_KEY_REUSED、零事件；create/task scope 分离 | PASS |
| 6 | 事件追加保护 | UPDATE/DELETE 被 event_no_update/no_delete rules 拦截（INSTEAD NOTHING），零篡改、事件数不变 | PASS |
| 7 | 投影一致性 | 事件末端重建 = 重建前（SUBMITTED/2）；重建期事件不可变 | PASS |
| 8 | Outbox 一致性 | 原子性 + 幂等投递（DELIVERED、重复投递 UPDATE 0）；**GATE-002 维持 PARTIAL，不转 PASS** | PARTIAL（保持） |
| 9 | 崩溃恢复 | 失败写 rc≠0、零 idem/outbox 残留；已提交写可由幂等键恢复（G10 佐证） | PASS |
| 10 | 备份与时间点恢复 | 引用 S4 rerun-03 PITR 证据（S4_DRYRUN_RESULT=PASS、RPO/RTO 实测）；S5 不重跑 | PASS（引用） |
| 11 | 生产独立 fencing | 生产多主隔离，S5 单主本地不覆盖；**GATE-002 维持 PARTIAL** | PARTIAL（保持） |
| 12 | REPEATABLE READ 快照 | 单会话快照读一致（count=2）；历史回放判定函数 alive | PASS |
| 13 | 证据引用一致性 | orphan 判定：未提交 → CLEANABLE；已提交引用 → KEEP_HAS_COMMITTED_REF | PASS |
| 14 | 权限边界 | app/evil 无 DML、audit_log 隔离、3 SECURITY DEFINER + 固定 search_path、无 faulty 函数、直读拒绝 | PASS |

- 汇总：12 项 PASS + 项 8/11 PARTIAL 保持 + GATE-002 整体不改写 = 符合冻结计划 S5 通过判据。

## 3. GATE 口径

- GATE-002 项 8（真实投递重试）/ 项 11（生产独立 fencing）维持 **PARTIAL**，S5 未改写、未转 PASS。
- GATE-002 整体不出具「PASS」；仅登记 14 项复跑事实。
- 项 8 本次复跑了 Outbox 原子性 + 幂等投递，但「真实投递重试」的 PARTIAL 判定保持原状（不在 S5 升级）。
- 项 11 fencing 属生产多主场景，S5 单主本地验证不覆盖，留待后续阶段。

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
- 脚本：`scripts/setup_s5.sh`（5440 拉起+迁移）/ `scripts/run_s5.sh`（14 项门禁复跑）；复用 `verify_checksum.sh`、`outbox_worker.py`。
- 副本：`lib/m2_client_s5.py`（端口 5440、S5_DB/m2s5，隔离 S3 的 5437）。
- 迁移 foundation：8 文件逐字节复用 S3 已审版本（sha256.manifest 校验 8/8 OK）。
- 文档：`S5_PLAN.md`、本文件。

## 6. 失败留痕说明

- run-01 首跑 3 项 FAIL，均经硬证据查证为**断言写法问题，非系统缺陷**：
  - G6：app UPDATE/DELETE event_record 被 rule 改为 INSTEAD NOTHING（静默 no-op，rc=0），原断言误用 rc≠0；改以「零篡改 + rule 存在 + 事件数不变」为准。
  - G12：psql -Atc 对多语句返回 BEGIN/2/COMMIT 三行，原断言未提取数值行；改为 grep 数值行。
- 三项修正后 run-02 全绿；run-01 原始失败证据保留，符合 append-only 纪律。
