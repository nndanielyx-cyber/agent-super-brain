# BrainHub(超级大脑) M2.1 · S4 备份与恢复策略

- 版本：v0.1（2026-12-09）
- 目标：**RPO ≤ 5 分钟、RTO ≤ 30 分钟**（库主确认，S4 恢复演练靶子）
- 适用范围：本地独立验证实例（5438/5439），非生产。生产部署另行授权。

## 1. 恢复目标定义

| 指标 | 定义 | 目标值 | 达成机制 |
|---|---|---|---|
| RPO | 灾难发生时最多可丢失的已提交事务时间窗 | ≤ 5 min | WAL 连续归档 + `archive_timeout=60s`，丢失窗口 ≤ 60s |
| RTO | 从灾难发生到服务恢复可用（可读写、数据一致）的墙钟时间 | ≤ 30 min | 基础备份 + WAL 重放 + 投影重建，小数据集分钟级完成 |

## 2. 备份机制

### 2.1 WAL 归档（连续备份）
- `wal_level = replica`
- `archive_mode = on`
- `archive_command = 'test ! -f /tmp/asb-pg-s4-archive/%f && cp %p /tmp/asb-pg-s4-archive/%f'`
- `archive_timeout = 60`：无写入时也强制切段归档，保证 RPO 上限
- 归档目录与数据目录物理分离，避免单目录故障同时损失两者

### 2.2 基础备份（PITR 起点）
- `pg_basebackup -h 127.0.0.1 -p 5438 -U m2_admin -D /tmp/asb-pg-s4-base -Fp -X stream -R`
- `-X stream` 流式包含备份期间 WAL，保证备份一致性
- 建议频率：每日一次（本地验证按演练节奏执行）

### 2.3 受控边界
- 备份/归档操作全部以 `m2_admin`（superuser）执行，不经过应用角色
- 应用写入仍只走 `m2_app2` → 三受控函数；恢复后权限基线须重新核验
- 备份不含敏感密钥；恢复演练数据为测试合成数据

## 3. 恢复流程

### 3.1 PITR（时间点恢复）
1. 停演练实例，`pg_basebackup` 产物复制到 `/tmp/asb-pg-s4-restore`
2. 配置 `restore_command = 'cp /tmp/asb-pg-s4-archive/%f %p'`
3. 设置 `recovery_target_time` 到目标时间点，`recovery_target_action = promote`
4. 在 5439 启动恢复实例，等待 `recovery done`
5. 核验数据一致性 + 权限基线

### 3.2 崩溃恢复
- `kill -9` postmaster 主进程模拟崩溃，重启后依赖 WAL redo 自动恢复
- 核验已提交事务不丢（WAL 已落盘）、未提交事务回滚

### 3.3 投影重建
- 清空 `m2.task_projection`，从 `m2.event_record` 按 task_seq 顺序重放重建
- 核验重建后 `applied_seq` 与事件最大序号一致

## 4. RPO/RTO 实测方法

- **RPO**：记录最后一次成功归档事务的时间戳 T_last，灾难时刻 T_crash，丢失窗口 = T_crash − T_last，必须 ≤ 5 min
- **RTO**：灾难时刻 T_crash 到恢复实例可读写的时刻 T_ready，墙钟差必须 ≤ 30 min
- 实测值写入证据日志，不估算、不四舍五入达标

## 5. 已知边界

- 单机本地验证：RPO/RTO 反映本地磁盘与实例性能，不代表生产托管环境
- 修订提案第八章「旧写者 fencing」属高可用/多主场景，单主本地验证不涉及，S4 不覆盖
- `archive_mode=on` 需在 initdb 后、启动前配置；运行中修改需重启（本方案在 STEP0 一次配好）
