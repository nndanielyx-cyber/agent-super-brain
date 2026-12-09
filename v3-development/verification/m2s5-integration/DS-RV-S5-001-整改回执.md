【DS-RV-S5-001 整改回执｜逐条对应编号】

S5 复核结论 CONDITIONAL PASS，R1–R4 逐条整改闭环，R通过项维持。回执如下（可转发）。

R1｜14 项门禁映射完整性 — 闭环
· S5_STAGE_REPORT.md §2 改为「契约第十一章 14 项 → S5 断言/证据 一一映射表」，每项标注：能力 / 断言脚本段 / 证据文件（run-02 具体路径）/ 状态（PASS / PARTIAL 保持 / 引用 S4 / 不覆盖）/ 理由。
· 项 8/项 11 为何不在 S5 关闭 + 后续计划关闭：§3 写明——项 8 需真实投递外部系统环境验证、项 11 需生产/准生产多主故障切换验证，计划于后续阶段关闭，**未指定执行方**。
· 项 10 引用注明 commit `4d811df` + 路径 `v3-development/verification/m2s4-recovery/evidence/rerun-03/s4-run-full.log`；且 R3 另补 S5 真实 PITR 冒烟（见下）。

R2｜G6 rule 断言口径 — 闭环
· 报告新增 §6.1：明确「保护语义=零篡改非报错」；给出规则定义片段 `event_no_update` / `event_no_delete` = `DO INSTEAD NOTHING`（pg_rewrite 实查）。
· 执行侧回执确认：G6 口径为「零篡改而非报错」，符合契约第 6 项保护语义。

R3｜S4 恢复演练未重跑 — 闭环（选 (a) 补证路线，升级为真实重跑）
· 新增 `scripts/smoke_recovery_s5.sh`，独立实例 5442(源,开 WAL 归档) → basebackup → `TRUNCATE ... CASCADE` 真删事件到 0 → PITR 恢复到 5441 → 核验。
· 定稿 `evidence-rerun/run-03/s5-recovery-smoke.log`：`S5_RECOVERY_SMOKE_RESULT=PASS`，**14 PASS / 0 FAIL**。PITR promote 后 `pg_is_in_recovery=f`；事件 0→2 恢复；3 受控函数存活；app 直读被拒；S4 全量演练证据（4d811df）引用在案。
· 首轮 `evidence/run-03/` 失败证据（TRUNCATE 未加 CASCADE 被外键 fail-closed）append-only 保留，未改写。
· 边界：仅 5442/5441，未碰 5433/5435/5437/5438/5439/5440（S5 定稿实例未动）。

R4｜run-01 失败留痕核验 — 闭环
· 报告 §6 补核验说明：run-01 的 35 份证据在 commit `44d35eb` 已入库，整改前后 `git status` 对 `evidence/run-01/` 为空（未改动）；run-02 为新增目录非覆盖（两者 s5-run-full.log 分别 FAIL/PASS）。append-only 合规。
· 自查披露：整改中发现 5440 仍运行、后台向 `run-02/s5-postgres.log` 追加了 6 行运行日志（污染）；已停 5440 并 `git checkout --` 恢复该文件到入库版本，恢复后 run-02 status 为空。属证据净化、非篡改断言结论，报告 §6 已如实记录。

通过项（无整改）：端口 5440 隔离 + 冒烟 5442/5441、冻结面/tag/契约/Runtime/S3/S4 证据零改动、生产库未开通；run-02 49 PASS/0 FAIL、36 份证据；G1–G5/G7/G9/G12–G14 断言与硬证据对得上。维持通过。

提交与状态
· 上游 S5 提交 34b44f4 + 44d35eb（已 push main）；本次整改新增回执/报告修订/冒烟脚本与证据，提交后 push，引用编号 DS-RV-S5-001。
· 流程停在 S5，FINAL 通过前不触发 S6；库主单独验收另行，不受本编号约束。

请出 FINAL 结论，执行侧按编号对应。
