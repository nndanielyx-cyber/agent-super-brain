# M2 PostgreSQL 14 项实测门禁证据册

- 证据册编号：M2-PG-GATE-001
- 门禁依据：M2_INTERFACE_CONTRACT v0.2 第十一章（m2-contract-v0.2 @ 6360a3b）唯一清单
- 执行：执行 Agent，2026-12-07 18:53—19:10 CST
- 测试环境：macOS 27.2.1 (aarch64)，**PostgreSQL 17.12 (Homebrew)**，本地隔离实例
  - 主实例：`initdb -D /tmp/asb-pg-gate-001 -U m2_admin --auth=trust -E UTF8`，端口 5433，`fsync=on`、`wal_level=replica`、`archive_mode=on`、`wal_log_hints=on`
  - 数据库 `m2gate`；角色 `m2_app`（应用最小权限）/ `m2_evil`（未授权角色）/ `m2_admin`（管理员）/ `replicator`（复制）
  - 数据模型：`scripts/schema.sql`（TaskRecord/EventRecord/TaskProjection/IdempotencyRecord/TransactionalOutbox/EvidenceReference/UploadIntent/audit_log，UNIQUE(task_id,task_seq)、双幂等作用域部分唯一索引、事件表 UPDATE/DELETE 拦截规则）
  - 业务函数：`scripts/functions.sql`（`write_task_event` 契约 9.1 十七步：幂等预检→行锁→锁内二次核验→expected_seq→写入；`create_task_tx` 契约 9.2 专属创建事务含唯一约束冲突恢复）
- 失败重跑说明：项 10 两次参数性失败（归档滞后、目标时刻取值压到 B 提交之前）后以修正参数重跑通过；项 11 两次环境性失败（pg_rewind 选项不识别、primary_conninfo 误指自身）后重跑通过。全部原始日志保留于 `logs/`，失败与重跑全程可追溯，未删除任何失败记录。

## 逐项结论（14/14 PASS）

| # | 门禁项 | 结论 | 关键证据（真实运行） |
|---|---|---|---|
| 1 | 事务原子性 | PASS | `logs/item-01.log`：create_task 同事务产出 Event/Task/Projection/Idempotency/Outbox 各 1；expected_seq=99 冲突后各表零残留 |
| 2 | 任务级并发控制 | PASS | `logs/item-02*.log`：双写者并发同 expected_seq=1，writer1 exit=0 拿到 seq=2，writer2 exit=1 `TASK_SEQUENCE_CONFLICT`；恰好 2 个序号（1,2） |
| 3 | 唯一序号约束 | PASS | `logs/item-03.log`：直插重复 (task_id,task_seq=1) 被拒，exit=3，报 `uq_event_task_seq` |
| 4 | 幂等唯一约束 | PASS | `logs/item-04*.log`：并发相同 create_key，1 任务/1 首事件/1 幂等记录，第二写者 `replayed:true`（H-D6-001 行为实测） |
| 5 | 请求指纹校验 | PASS | `logs/item-05.log`：同键同载荷恢复原响应；同键不同载荷拒绝 `IDEMPOTENCY_KEY_REUSED` 且不建任务 |
| 6 | 事件追加保护 | PASS | `logs/item-06.log`：m2_app UPDATE/DELETE 被规则拦截 0 行生效，事件原样（new_status 仍 CREATED）；m2_evil 读事件 permission denied |
| 7 | 投影一致性 | PASS | `logs/item-07.log`：投影随事件同事务更新；人为损坏后从 EventRecord 重建，重建结果与事件历史一致；管理员操作留 audit_log |
| 8 | Outbox 一致性 | PASS | `logs/item-08.log`：事件提交时 Outbox 同事务存在；投递失败重试 attempts+1；标记 DELIVERED 后事件数不变（无第二次业务提交） |
| 9 | 崩溃恢复 | PASS | `logs/item-09*.log`：(a) 真实会话崩溃（pg_terminate_backend 中断未提交事务）→ 行数=0 整体回滚；(b) 原幂等键重放恢复 response_snapshot `replayed:true` |
| 10 | 备份与 PITR | PASS | `logs/item-10-retry2.log`：pg_basebackup → 恢复集群以 `recovery_target_time=19:03:42` 起停至 MARKER_B 提交前（日志：`recovery stopping before commit of transaction 817, time 19:03:43.402126`）→ MARKER_A 保留 / MARKER_B 排除 / 6 条权威事件完整还原 / 恢复后自动 promote |
| 11 | 主节点 fencing | PASS | `logs/item-11*.log`：流复制验证（主写→备读、备库只写拒绝）→ promote 备库（timeline 2）→ 新主接受权威写入 → 旧主本地分裂写入如实记录（pre-fence 窗口）→ **fence**：停止旧主拒绝一切连接 → pg_rewind 对齐（`servers diverged at 0/70001B0 on timeline 1` → Done）→ 旧主以 timeline 2 只读 standby 回接（in_recovery=t），分裂写入 `OLD_PRIMARY_DIVERGENT` 被丢弃（count=0），新主数据同步可见（count=1） |
| 12 | 历史回放 | PASS | `logs/item-12.log`：全量 EventRecord 校验——每任务序号连续（task_seq=rn）、首事件 task_seq=1 且 TASK_CREATED 且 previous_status=null、由事件重建的投影与 TaskProjection 逐任务一致 |
| 13 | 证据引用一致性 | PASS | `logs/item-13.log`：清理器判定 UPLOADING→KEEP(lease)、UNCONFIRMED→KEEP(lease)、ABANDONED→CLEANABLE（H-D6-004 租约双条件实测）；已提交 EvidenceReference 哈希/大小可核验 |
| 14 | 权限边界 | PASS | `logs/item-14.log`：m2_app 7 项提权尝试全拒（CREATE TABLE/ALTER DROP 约束/DROP TABLE/GRANT 角色组/ALTER ROLE/未授权直读；exit=1×7）；事件历史未被篡改（actor_id='evil' 计数=0）；m2_evil 无表权限 |

## 契约第十一章证据要件对照

- 测试环境及数据库版本：PostgreSQL 17.12（上文 + `logs/run-*.log`）
- 测试脚本：`scripts/schema.sql`、`scripts/functions.sql`、`scripts/test_items_1_8.sh`、`scripts/test_items_9_14.sh`、`scripts/test_items_10_11.sh`、`scripts/test_items_10_11_retry.sh`、`scripts/test_items_10_11_retry2.sh`
- 执行命令 + 退出码：各 `logs/item-*.log` 内逐条 CMD/EXIT 记录及脚本 stdout
- 数据库查询结果：各 item 日志内 psql 输出
- 日志：`logs/` 全量保留（含失败尝试 pitr-recovery.log / item-11-retry.log / pg_rewind 报错原文）
- 故障恢复结果：项 9（会话崩溃回滚）、项 10（PITR 还原）、项 11（failover→fence→rewind→rejoin）
- **独立验证记录：待完成**（本证据册为执行 Agent 自测；按契约「独立验证与架构验收」要求，须由架构 Agent 或 Codex 独立复跑后登记）

## 边界声明

- 本门禁为本地隔离实例实测，未部署生产数据库、未产生付费资源。
- 测试实例为内存/临时目录数据（/tmp），不承载任何权威业务数据。
- 14 项全部通过不构成 M2.1 代码实施完成，仅解除契约第十一章前置门禁；M2.1 实施仍须独立验证、架构验收与库主授权。
