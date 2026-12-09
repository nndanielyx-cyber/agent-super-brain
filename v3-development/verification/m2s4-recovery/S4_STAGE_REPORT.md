# BrainHub(超级大脑) M2.1 · S4 阶段报告

- 阶段：S4 故障恢复（WAL / 备份 / PITR / 崩溃恢复 / 投影重建 / RPO-RTO 实测）
- 结论：**S4 演练 PASS（待架构复核）**
- 库主目标：RPO ≤ 5 min、RTO ≤ 30 min（2026-12-09 22:43 授权确认）
- 定稿演练：2026-12-09 22:59（evidence/rerun-03），`S4_DRYRUN_RESULT=PASS`，FAILS=0

## 1. 落点与边界

- 新建独立 PG 17 实例 5438（数据目录 /tmp/asb-pg-s4），WAL 归档到 /tmp/asb-pg-s4-archive，PITR 恢复实例 5439（/tmp/asb-pg-s4-restore）
- 迁移 foundation 逐字节复用 S3 已审 8 文件（sha256.manifest 8/8 OK），零改动
- **未碰**：5433（GATE-001）、5435（架构验证）、5437（S3 实例）、冻结 tag、冻结设计/契约/Runtime
- 全程 append-only：三轮演练证据独立留痕（首轮 / rerun-01 / rerun-02 / rerun-03），失败证据不删除不改写

## 2. 结果（13 项 PASS / 0 FAIL）

| STEP | 判据 | 结果 |
|---|---|---|
| 0 | initdb + archive_mode=on + wal_level=replica + 迁移 1-4 + 3 受控函数 | PASS |
| 2 | 基线写入走受控函数，3 事件提交 | PASS（replayed=false，create_task_tx/write_task_event） |
| 3 | 在线 basebackup + backup_label | PASS（rc=0） |
| 4 | 备份后写入 + 制造 DELETE 灾难 | PASS（T_SAFE→灾难时间戳分离） |
| 5 | PITR 恢复到安全点 + 60s 内 promote | PASS（promoted=true） |
| 6 | 恢复节点 pg_is_in_recovery=f（可读写） | PASS |
| 6 | 灾难 DELETE 被 PITR 撤销（T1 事件恢复） | PASS（restored_events=3，t1_events=2） |
| 6 | 权限基线保持（app 直读被拒） | PASS（permission denied=1） |
| 6 | 3 受控函数恢复后存活 | PASS |
| 7 | **RPO ≤ 5 min** | PASS（RPO=105s=1.75min） |
| 7 | **RTO ≤ 30 min** | PASS（RTO=1s=0.02min） |
| 8 | 投影重建到事件 tail / 与损坏态不同 | PASS（corrupted=0→rebuilt=2） |
| 9 | kill -9 崩溃恢复后实例 up + 已提交数据存活 | PASS（post_crash_events=3） |

## 3. RPO / RTO 口径说明

- **RPO**：基线写入后强制 `pg_switch_wal()` 归档（T0），灾难时刻 T_CRASH，丢失窗口 = T_CRASH − T0 = 105s。归档目录实有 WAL 段 1/2/3/4 + .backup 文件，链路可追。archive_timeout=60s 为无写入时的兜底上限。
- **RTO**：灾难发生 T_CRASH 到恢复实例 promote 完成、可读写的墙钟差 = 1s（PITR 目标紧邻备份一致点，redo 0.00s）。
- 均为本地实测值，不估算、不四舍五入；属验证工程靶子，非生产 SLA。

## 4. 迭代过程（失败证据留痕，不改写）

| 轮次 | 结果 | 根因 | 处置 |
|---|---|---|---|
| 首轮（22:47） | FAIL 6 项 | PITR 目标时间早于 basebackup 一致恢复点，PG 拒绝启动 | 保留证据；改目标为 DELETE 前安全点 |
| rerun-01（22:52） | FAIL 1 项 | `pg_basebackup -R` 留 standby.signal，与 recovery.signal 共存 → 节点卡在 standby 无限等 WAL，UPDATE 静默失败（RPO/RTO 虚 PASS） | 保留证据；PITR 前删 standby.signal + 加 promote 硬判据 |
| rerun-02（22:55） | FAIL 1 项 | 纯判据格式 bug：psql -tAc 把 boolean false 渲染为 `f`，断言写 `false` | 保留证据；断言改为 `f` |
| rerun-03（22:59） | **PASS 全绿** | — | 定稿 |

## 5. 边界与未覆盖

- 修订提案第八章「旧写者 fencing」属高可用/多主场景，单主本地验证不涉及，S4 不覆盖（与计划一致）
- 生产部署、托管高可用另行授权；本地实测不代表生产环境指标
- S4 通过后**不自动进 S5**，停下交架构复核

## 6. 证据目录

- `evidence/rerun-03/`：定稿全绿证据（s4-run-full.log + 13 份分段证据）
- `evidence/rerun-01/`、`evidence/rerun-02/`、`evidence/`（首轮）：迭代失败证据，append-only 保留
- 脚本：`scripts/setup_s4.sh` / `scripts/run_s4.sh` / `scripts/verify_checksum.sh`；副本 `lib/m2_client_s4.py`（端口 5438，隔离 S3 的 5437）
- 文档：`S4_PLAN.md` / `BACKUP_STRATEGY.md` / 本文件
