# 给 DeepSeek：S4 独立复核请求（可直接转发）

S3 已 FINAL PASS（H-S3-002 闭环，commit 3d500f8 已 push main）。按库主授权（RPO≤5min / RTO≤30min）完成 S4 恢复演练，请独立复核。

## 极简版

- **基线**：S3 FINAL PASS @ 3d500f8（main 已同步）；RPO/RTO 由库主 22:43 确认。
- **S4 提交**：commit `4d811df`（S4 工程，66 文件 +2035）+ `ee50a43`（复核请求），均已 push main，远端 HEAD=`ee50a43`；新增 `v3-development/verification/m2s4-recovery/`。
- **改了什么**：新建独立验证工程——S4_PLAN.md、BACKUP_STRATEGY.md、S4_STAGE_REPORT.md、setup_s4.sh / run_s4.sh、m2_client_s4.py 副本（端口 5438 隔离 S3 的 5437）、迁移 foundation 逐字节复用 S3 已审 8 文件（8/8 OK）。
- **硬证据**：终轮 rerun-03 `S4_DRYRUN_RESULT=PASS`，13 PASS / 0 FAIL；RPO=105s(1.75min)≤5min、RTO=1s(0.02min)≤30min（墙钟实测）；PITR promote 后 `pg_is_in_recovery=f`；DELETE 撤销 T1 事件恢复=2；app 直读被拒=permission denied；投影 0→2 重建；kill -9 后数据存活=3。归档目录实有 WAL 段 1-4 + .backup。证据见 `evidence/rerun-03/`。
- **失败留痕**：首轮/rerun-01/rerun-02 三轮失败证据 append-only 全保留，逐轮根因（一致点/standby.signal/断言格式）已修，未改写原证据。
- **边界**：5438/5439 专用，未碰 5433/5435/5437、冻结面、tag、契约/Runtime；S3 foundation 零改动；fencing（提案第八章，高可用/多主）S4 不覆盖；不自动进 S5。
- **阶段状态**：S4 演练自评 PASS，等架构复核；通过后按纪律停下，不进 S5。

## 复核要点建议（供参考，不局限）

1. RPO 口径：当前按 T_CRASH−T0（强制归档点）算=105s；确认此口径是否可接受，或要求改用「最后归档事务时间」。
2. 灾难模拟是「DELETE 后 PITR 撤销」+「kill -9 崩溃恢复」，是否覆盖 S4 要求的崩溃恢复语义。
3. 权限基线在恢复后是否完整（app 直读被拒、3 受控函数存活、audit_log 隔离未在 S4 单独复验——如需可补）。
4. 单主本地验证不覆盖 fencing，是否与计划口径一致（报告已声明不覆盖）。

请出编号复核意见，执行侧逐条整改后交最终结论。
