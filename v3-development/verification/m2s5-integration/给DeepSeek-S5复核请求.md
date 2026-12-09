【S5 独立复核请求｜请出编号复核意见】

S4 已 FINAL PASS（DS-RV-S4-001-FINAL @ 781791e）。库主授权启动 S5，按冻结计划完成集成复核，请独立复核。

极简版

· 基线：S4 FINAL PASS @ 781791e（main 已同步）；库主 23:59 授权启动 S5。
· S5 提交：34b44f4（计划+骨架首提交）+ 44d35eb（演练+证据+报告），均已 push main，远端 HEAD=44d35eb。
· 改了什么：新建独立验证工程 v3-development/verification/m2s5-integration/——S5_PLAN.md、S5_STAGE_REPORT.md、setup_s5.sh / run_s5.sh、m2_client_s5.py 副本（端口 5440 隔离 S3 的 5437）、迁移 foundation 逐字节复用 S3 已审 8 文件（8/8 OK）。
· 硬证据：定稿 run-02 `S5_GATE_RESULT=PASS`，49 PASS / 0 FAIL，36 份证据。契约第十一章 14 项门禁：12 项 PASS + 项 8（Outbox 真实投递重试）/ 项 11（生产 fencing）维持 GATE-002 PARTIAL 不改写 + 项 10（备份/PITR）引用 S4 rerun-03 证据不重跑。逐条：G1 四表原子写 1/1/1/1；G2 双向竞态 4 目标各 2 事件；G3 重复序号被拒；G4 双分区唯一索引+零重复；G5 异指纹拒绝+scope 分离；G6 rule 拦截 UPDATE/DELETE 零篡改；G7 投影末端重建一致；G9 失败写零残留+幂等恢复；G12 RR 快照一致；G13 orphan CLEANABLE/KEEP；G14 三角色 fail closed+3 SECDEF+固定 search_path。
· 失败留痕：run-01 首跑 3 项 FAIL（G6 rule 语义 / G12 多语句解析）经硬证据查证为断言写法 bug 非系统缺陷，已修；run-01 原始失败证据 append-only 保留，未改写。
· 边界：仅 5440（/tmp/asb-pg-s5），未碰 5433/5435/5436/5437/5438/5439；冻结面/tag/契约/Runtime/S3/S4 证据零改动；生产库/付费资源未开通；不自动进 S6。
· 阶段状态：S5 集成复核自评 PASS（12 PASS + 8/11 PARTIAL 保持 + GATE 整体不改写），停下交架构复核 + 库主单独验收。

复核要点建议（供参考，不局限）

1. 14 项门禁映射是否覆盖契约第十一章全部能力，项 8/11 PARTIAL 保持 + 项 10 引用 S4 是否可接受。
2. G6 事件追加保护按「rule=INSTEAD NOTHING 静默 no-op + 零篡改」断言（非 rc≠0），口径是否认可。
3. S5 作为复跑成册阶段，未重跑 S4 恢复演练（仅引用证据）是否充分。
4. 失败留痕 run-01 断言 bug 保留 + 修正后 run-02 全绿，是否符合 append-only 纪律。

请出编号复核意见，执行侧逐条整改后交最终结论；库主单独验收另行。
