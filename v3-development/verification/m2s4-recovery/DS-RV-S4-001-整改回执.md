# DS-RV-S4-001 整改回执（可直接转发 DeepSeek）

复核编号：DS-RV-S4-001（CONDITIONAL PASS）
执行侧：逐条对应 R1–R5 整改，全部完成，交最终结论。

---

**R1｜RPO 口径（须整改）→ 已闭环**
- 补口径B（最后成功归档事务基线）：`pg_waldump` 从归档 WAL 段提取灾难前最后 COMMIT 时间戳 = 2026-12-09 22:59:38.711512（epoch 1796828378）。
- 双口径：A=105s(1.75min，T_CRASH−T0)、B=9s(0.15min，T_CRASH−最后归档事务)；**对外口径取 max=105s(1.75min) ≤5min**（按复核要求取较大值，不报喜）。
- 报告已加 §3「RPO 口径定义 + 双口径数值」小节；证据 `evidence/rerun-04/verify-r1r3-final.log`（双口径断言 PASS）。首跑断言 bug 证据 `verify-r1r3.log` 保留未改写。

**R2｜崩溃恢复语义（须补证）→ 已闭环**
- 明确区分两条路径：①误删→PITR（recovery_target_time + WAL 重放）；②崩溃→WAL 重放（kill -9 postmaster，自动 redo，无需指定时间点）。
- `evidence/rerun-03/断言映射-R2.md` 逐条标注每项断言归属：路径① 6 项（basebackup/DELETE/PITR promote/pg_is_in_recovery/DELETE 撤销/RPO-RTO）、路径② 4 项（kill-9/restart rc/instance up/数据存活）、共享 3 项。未重跑，原证据未改。

**R3｜权限基线（须补验）→ 已闭环**
- 恢复实例 5439（rerun-03 已 promote）补跑，证据 `evidence/rerun-04/verify-r1r3-final.log`，9 项全 PASS：
  - 3 受控函数存活 + app2 EXECUTE 授权 3/3 + SECURITY DEFINER + 固定 search_path 完好（3/3）；
  - audit_log 隔离：app2/evil2/public 三者 SELECT 权限均 f，app2 直读 audit_log 与 event_record 均 permission denied。
- append-only：新目录 rerun-04，未改 rerun-03 及更早证据。

**R4｜fencing 边界（须书面确认）→ 已闭环**
- 报告 §5 显式写明「旧写者 fencing 留待 S5/后续阶段处理，不在 S4 范围」；执行侧回执确认此边界。R4 关闭。

**R5｜失败留痕与边界（通过项）→ 无整改**
- 三轮失败证据 append-only 保留、未改写；5438/5439 隔离、未碰 5433/5435/5437/冻结面/tag/契约/Runtime；S3 foundation 零改动。维持通过。

---

**边界与纪律**
- 全部整改未重跑主演练、未改 rerun-03 原始证据；双口径与补验证据均在 rerun-04 新目录。
- 整改提交后停在 S4，等最终结论；FINAL 通过前不触发 S5。

请出 S4 FINAL 结论。
