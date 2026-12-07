# M2.1 S3 阶段台账（append-only）

- 2026-12-08 00:30 S3 授权后开工：架构裁定 S2 最终验收 PASS、S3 AUTHORIZED，基线 `5a249c1`。库主确认落点＝新建 `verification/m2s3-persistence/` 阶段验证工程，不改冻结设计/契约/Runtime/S1 迁移。
- foundation：逐字节复制 S2 的 000001–000004 + SHA 清单（含权限迁移），`diff -rq` 0 差异；独立本地 PG 实例 `/tmp/asb-pg-s3` @5437（隔离 m2s1/m2s2，未碰 5433/5435）。
- 实现：`lib/m2_client.py`（app 角色统一事务写入参考实现）、`scripts/outbox_worker.py`（幂等投递）、`scripts/run_s3.sh`（13 步全量演练）、`scripts/fail_drill_s3.sh`（4 组失败注入）。3 个受控函数未改写。
- 全量演练：`S3_DRYRUN_RESULT=PASS`、37 项 PASS、`CHECKS 0 FAILED`、独立捕获 `RUN_RC=0`；覆盖统一写入/幂等恢复/冲突/双向并发/Outbox/投影重建/原子性/边界。
- 失败注入：`FAIL_DRILL_S3_RESULT=PASS`、8 项 PASS、0 FAILED、rc 0，四组全部 fail closed。
- 终态：version=4 dirty=false、账本 3、SECDEF 3、app 直接表 DML 0；SHA 8 文件全 OK；函数体 md5 对 S2 基线 diff 0 行、物理 parity 0 行（foundation 逐字节一致）。
- 过程留痕：前四轮脚本自身缺陷失败（CLI 入口/输出空格/参数错位+非法 UUID/恢复路径与投递串规则），日志留 /tmp 未入仓，均定点修复，未改写失败。
- 状态：停在 S3，待架构独立复核；GATE-002 PARTIAL、项 8/11 未改、冻结面零改动；未进 S4、未连生产/付费。
