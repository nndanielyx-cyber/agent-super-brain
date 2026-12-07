# M2.1 S3 持久化实现阶段报告

- 阶段：S3 持久化实现（统一事务写入 / 并发控制 / 幂等恢复 / Outbox）
- 授权：架构正式裁定 `S2 FINAL ACCEPTANCE PASS → S3 AUTHORIZED`（2026-12-08）
- 验收基线：`5a249c1c55555b400443f1e5d2b793da18bd9705`
- 阶段门：独立测试证据齐备 + 架构复核通过（本文为待复核交付）
- 边界：GATE-002 保持 PARTIAL；M1/Runtime/冻结契约/设计基线/冻结 tag/GATE-001 零改动；未进 S4

## 一、范围界定（落点裁定）

S3 既定范围见冻结的 `M21_IMPLEMENTATION_PLAN.md` 第 50 行：统一事务写入、并发控制、幂等恢复、Outbox；实现代码与文档同步。经库主确认落点为**新建阶段验证工程**，不改冻结设计/契约、不改 Runtime、不改 S1 迁移基线：

- 新建 `verification/m2s3-persistence/`；
- `migrations/` 逐字节复制 S2 的 000001–000004 + SHA 清单（含权限 foundation，保证写入发生在受控函数下），`diff -rq ../m2s2-permissions/migrations ./migrations` = 0 差异；
- 新增应用层参考实现（`lib/m2_client.py`、`scripts/outbox_worker.py`）+ 全量演练（`scripts/run_s3.sh`）+ 失败注入（`scripts/fail_drill_s3.sh`）；
- “设计同步”以本报告 / 台账记录，不改 `M2_DESIGN.md` / `M2_INTERFACE_CONTRACT.md` 冻结正文。

## 二、实现内容（对齐冻结契约第五章 / 设计稿 4.3–4.7）

3 个受控函数在 S1 迁移中已实现，S3 **不重做、不改写**函数体；新增的是调用方参考实现与测试证据：

| 能力 | 契约/设计依据 | 实现/证据 |
| --- | --- | --- |
| 统一事务写入 | 设计 4.3、契约 9.1/9.2 | 应用层经 `m2_app2` 调 `create_task_tx`/`write_task_event`，事件+投影+幂等+Outbox 同事务；证据 `02-create1.json`/`02-write1.json` + STEP 2 原子性断言 `1/1/1/1` |
| 幂等恢复（情况 A） | 契约 5.4/5.5/5.6 | 原键原指纹重放 `replayed=true` 并恢复 `response_snapshot`，零新增事件；`03-replay.json` + STEP 3 |
| 幂等冲突 | 契约 5.2/5.4 | 同键不同指纹 `IDEMPOTENCY_KEY_REUSED`、create/task scope 隔离；`04-conflict.json`/`05-create-conflict.json` |
| 并发控制 | 契约 5.7、设计 4.3 | 陈旧 `expected_task_seq` 拒绝 `TASK_SEQUENCE_CONFLICT`（STEP 6）；双向两轮并发同键竞态，每目标仅一次业务提交（STEP 7，4 目标各 2 事件、4 幂等记录） |
| Outbox | 设计 4.5 | 与事件同事务登记；worker `PENDING→DELIVERED` 幂等投递，重复投递 `UPDATE 0` 且事件数不变；STEP 8 |
| 投影重建 | 设计 4.4 | 从事件末端重建 `task_projection`，不反向改事件；STEP 9 |
| 事务原子性 | 设计 4.3 | 失败写入 rc≠0 且无残留幂等/Outbox；STEP 10 |

应用层权限遵循 S2 基线：关键写入只经 SECURITY DEFINER 受控函数，`app` 无业务表直接 DML、无 `audit_log` 读权、无法直读幂等表（STEP 11 + 失败注入 3/4）。

## 三、执行结果

- 全量演练 `evidence/S3-RUN-FULL.log`：`S3_DRYRUN_RESULT=PASS` / `S3_DRYRUN_COMPLETE` / `CHECKS 0 FAILED`，37 项 PASS，真实退出码 `0`（独立捕获 `S3_RRC=0`）。
- 失败注入 `evidence/fail-drill-s3-summary.log` + `20-fail-drill-console.log`：`FAIL_DRILL_S3_RESULT=PASS`，8 项 PASS，`FAIL_DRILL_S3_CHECKS_FAILED=0`，退出码 0。四组注入（陈旧序号/指纹冲突/审计直读/幂等表直读）全部 fail closed。
- 终态（全量演练后）：`version=4 dirty=false`、账本 3 行、SECDEF 函数 3 个、app 直接表 DML 权限 0（`10-final-state.txt`）。
- SHA-256：8 个迁移文件全 OK（`11-sha256.log`）。
- Parity：实时函数体 md5 对 S2 基线快照 diff 0 行（`22-func-parity-diff.txt`）；物理结构沿用 S2 已验收 parity（diff 0 行，`23-s2-physical-parity-diff.txt`），因 foundation 逐字节一致且 S3 无新迁移。
- 边界：脚本/代码中 5433/5435 仅出现在注释说明，无连接串；使用独立本地实例 `5437`（`/tmp/asb-pg-s3`），未碰 5433/5435、m2s1/m2s2 库、生产或付费资源。

## 四、失败留痕（未改写）

前四轮演练因测试脚本自身问题失败，原始日志保留在 `/tmp/asb-s3-run1..run4-console.log`（未入仓，属过程诊断）：run1 Python 客户端缺 CLI 入口；run2 psql 输出前导空格导致断言失配；run3 `write_event` CLI 参数错位 + 竞态任务 ID 非法；run4 `recover_by_key` 用 app 直读幂等表（设计上应被拒）+ Outbox 二次投递返回串规则误判。均定点修复后第五轮全 PASS，未把失败改写为 PASS。

## 五、状态

- 停在 S3，提交真实 diff 与原始证据，等待架构独立复核。
- 未经明确放行不进入 S4；RPO/RTO 仍 TBD（库主确认，S4 验收前必需）。
- GATE-002 保持 PARTIAL；项 8/11 未改写；冻结基线零改动。
