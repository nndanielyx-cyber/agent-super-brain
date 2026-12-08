# C-012 WAL 锚定连接修复（G6 A34 偶发 readonly 根治）

- 状态：**v1 已实施**（2026-12-09），待监督席复跑 + 台账留痕。
- 性质：基础设施加固，**不新增判据、不改判据语义**。A34「归档进行中并发 claim 预期 200/204」原样保留。
- 背景：L-020 已留痕该偶发竞态（PASS ≠ 根因消除）；L-021 的 `db.immediate` 6 次重试加固实测无效。

## 1. 根因（确定性，非推测）

`BEGIN IMMEDIATE` 偶发 `sqlite3.OperationalError: attempt to write a readonly database`，
异常码实为 `SQLITE_READONLY_CANTINIT`（报 readonly 而非 locked/busy）：

- WAL 模式下，数据库最后一个连接关闭时会删除 `-wal`/`-shm` 文件；
- 下一个连接 `BEGIN IMMEDIATE` 撞上 `-shm` 重建窗口，拿不到写锁的共享内存句柄，返回 readonly；
- 因为是 readonly 而非 busy，`busy_timeout=5000ms` 管不到；
- 因为连接句柄指向已被删除的 inode，**同一连接上重试无效**——这正是 L-021 的 6 次退避重试加固失败的原因。

**A34 为何触发**：归档线程 `archive.run_once` 每次 `db.connect()`→`close()`（archive.py:48/67），
claim 经 HTTP 每请求新建连接。两类短暂写者在同一临时库 `-shm` 删除/重建窗口撞车。
2026-12-09 的 A/B 对照实验确定性定位：

| 组 | 配置 | 5 轮高密度并发错误数 |
|---|---|---|
| A | 每次新连接（现状） | 27（claim 25 + archive 2） |
| B | 锚定一个常开连接 | **0（CLEAN）** |

## 2. 修法

在 `hub/db.py` 提供幂等锚定函数 `pin_wal()`：持有一个常开连接，使 `-shm` 永不因「最后一个连接关闭」被删除。

- `hub/app.py` startup：`db.pin_wal()` —— 生产服务根治。
- `gates/g6_runtime.py` main：`db.pin_wal()` —— G6 用 `lifespan="off"` 不触发 startup，故显式调用。
- 幂等：重复调用复用同一锚定连接；不影响其它门禁（各门独立进程、独立临时库）。

**未改**：判据 A34、`db.immediate` 事务语义、归档逻辑、任务状态机、消息协议。

## 3. 验证

| 验证 | 结果 |
|---|---|
| G6 单独连跑 5 轮 | 全 PASS rc=0 |
| 高密度并发（锚定 + 生产重试）5 轮 | 全 CLEAN，0 readonly |
| 全套 G0–G11（执行席） | 见本次台账 L-022 |
| 监督席独立复跑 | 见本次台账 L-022 |

## 4. 边界

- 锚定连接生命周期 = 进程生命周期；单进程单库路径假设成立（生产服务与 G6 均满足）。
- 测试脚本若在同一进程内切换 `BRAINHUB_DB`，需重置 `db._WAL_ANCHOR` 后重新 `pin_wal()`——真实运行场景不切换，无需处理。
- 该修复不替代 `db.immediate` 的 6 次重试（保留作其它瞬时写错误的兜底）。
