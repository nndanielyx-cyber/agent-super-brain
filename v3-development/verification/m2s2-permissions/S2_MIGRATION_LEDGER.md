<!-- S2 权限与数据隔离迁移台账：角色、授权、受控函数防护的版本、摘要、执行与回滚审计。仅本地演练，非生产。 -->

# M2.1 S2 权限与数据隔离迁移台账（v1.0）

## 1. 范围与基线

- 放行基线：`9dc6bdf`（架构正式裁定 S1 PASS → S2 AUTHORIZED → S3 NOT AUTHORIZED）。
- 工程独立目录 `verification/m2s2-permissions/`；foundation（000001–000003）逐字节复制自 S1，SHA 与 S1 manifest 完全一致，S1 目录零改动。
- 本版本只做权限与隔离，不改表结构、不改函数体 prosrc、不建应用数据、不进 S3。

## 2. 版本与摘要（SHA-256，执行前门禁）

| 版本 | 文件 | SHA-256 | 内容 |
| --- | --- | --- | --- |
| 000001 | create_schema.up/down | `57c736a8…` / `3b3c7d5a…` | foundation（S1 复制） |
| 000002 | create_tables.up/down | `fe624a45…` / `06640cee…` | foundation（S1 复制） |
| 000003 | create_functions.up/down | `71c124de…` / `47a6be99…` | foundation（S1 复制） |
| 000004 | permissions.up/down | `ac3ecff0…` / `42125fd1…` | 角色、受控函数防护、精确授权、账本凭证 |

完整 64 位摘要以 `migrations/sha256.manifest.txt` 为准；校验证据 `evidence/20-sha256-verify.log`（全部 OK）。

## 3. 000004 权限变更审计

- **角色**：新建 `m2_app2`（应用写入）、`m2_evil2`（越权测试），均为 `NOSUPERUSER NOCREATEDB NOCREATEROLE`；`m2_admin` 未改动。
- **受控函数防护**：`write_task_event` / `create_task_tx` / `orphan_cleanup_decision` 设为 `SECURITY DEFINER`、`SET search_path = pg_catalog, m2`、owner=`m2_admin`；`prosrc` 逐字节不变（md5 与 S1 基线一致，diff 0 行）。
- **授权**：撤销 PUBLIC 对全部表/函数/序列的默认与显式权限；`audit_log` 仅管理员可读；`m2_app2` 仅 USAGE(schema m2) + 三个受控函数 EXECUTE，对 8 张表零直接 DML；`m2_evil2` 无任何授权。
- **防漂移**：`ALTER DEFAULT PRIVILEGES` 对 PUBLIC 与 m2_app2 全部 REVOKE，新增表不自动获权。
- **归属凭证**：`public.m2s2_owned_objects`（本版本创建，非 IF NOT EXISTS）记录 version 0（账本表 OID+nonce↔comment）、version 1/2（角色名+nonce↔`shobj_description(pg_authid)`）；预存在账本表或角色即 UP fail closed；DOWN 先验证凭证再回滚。

## 4. 执行与回滚审计

- 全新空白库完整演练：`evidence/S2-RUN-FULL.log` 末行 `S2_DRYRUN_RESULT=PASS` / `S2_DRYRUN_COMPLETE` / `CHECKS 0 FAILED` / `RUN_RC=0`。
- 覆盖计划 3.4 九项隔离验证 + 正向受控写入 + 迁移完整性 + 回滚：STEP 4 四重防护、STEP 5 最小权限、STEP 6 正向写入、STEP 7 绕过拦截、STEP 8 审计隔离、STEP 9 DDL/幂等 scope、STEP 10 多任务隔离与投影一致、STEP 11 授权漂移、STEP 12 凭证状态、STEP 13 回滚、STEP 14 恢复。
- 回滚证据：STEP 13 `migrate down 1` rc=0 → version=3 dirty=false、角色已删、账本表已删、函数回到 SECURITY INVOKER、函数体 md5 不变；STEP 14 再 up rc=0 → version=4 dirty=false。
- 失败注入：`evidence/fail-drill-{role-preexist,ledger-preexist,proof-tamper,script}.log` 四组全 PASS——预存在角色/账本表 UP fail closed；篡改角色凭证 DOWN fail closed（schema/角色/账本全保留）；强制步骤失败 FAIL + exit 1。

## 5. 一致性证据

- 函数体：`evidence/20-function-body-parity.txt` 与 S1 基线 `diff` 0 行（`20-function-body-diff.txt`）。
- 物理结构：`evidence/21-physical-migration.txt` 与 S1 基线 `diff` 0 行（`21-physical-parity-diff.txt`）——S2 只改权限属性，不改表/列/索引/规则/函数体。
- 边界：`evidence/22-boundary-checks.txt`——faulty=0、audit_log 应用读=f、CASCADE=0、GATE-001(5433) 与架构验证(5435) 未触碰。

## 6. 失败留痕（未删改）

- `evidence/run1-fail/`：首轮因冒烟测试遗留实例级角色导致 UP guard fail closed（设计预期行为），暴露演练前置未清理角色。
- `evidence/run2-rule-nothing/`：暴露 `event_record` 的 `DO INSTEAD NOTHING` 规则使直删返回 rc=0，据此把断言改为"历史零篡改 + 无权限 + 行数不变"语义。
- `evidence/run3-inline-var/`、`run4-count-assumption/`：行数是 2（STEP6 仅建 T1）而误写 ≥3，改为前后行数相等断言。
- `evidence/run1-drill-dep/`：注入演练角色跨库依赖导致 setup 失败，抽出 `scripts/cleanup_s2.sh` 统一清理。
- 所有失败均为演练脚本/前置状态问题，非产品缺陷；均已定点修复并重跑全 PASS，未把任何失败改写为 PASS。

## 7. 状态

- 停在 S2，等待架构独立复核；未经明确放行不进入 S3。
- GATE-002 继续保持 PARTIAL，不改写为 PASS；M1/Runtime/冻结契约/设计基线/冻结 tag/GATE-001 原始证据零改动。
- 生产环境未连接，未启用付费资源。

## 8. R2 失败脚本演练修复（架构复核 23e320e 的唯一定点退回）

- 架构裁定：S2 主体技术（权限 SQL / 最小权限 / 受控函数 / 审计隔离 / 回滚凭证 / parity / checksum / 完整演练）全部通过，S3 不放行；唯一阻断为 `fail-drill-script` 的路径依赖误判。
- 根因：旧 `fail_drill.sh` 把 `run_s2.sh` 复制到 `/tmp/.run_s2_inject.sh`，被测脚本按自身位置推导 ROOT 得 `/`，`MIGRATION_DIR=//migrations`，STEP 0 清理阶段即失败（旧日志 `STEP0 drop roles rc=1`），却仍被记为 PASS，从未到达 STEP 2 注入点。另发现旧 sed 替换的 `&` 未转义，`2>&1` 被替换成畸形重定向（只读验证已留痕）。
- 定点修复：仅改 `scripts/fail_drill.sh` 的 `script_closure()`。注入副本用 awk 把 ROOT 固定为真实项目根（与副本所在位置无关）；只把 STEP 2 的 migrate-up 行替换为「哨兵 + 强制失败」，替换前做静态命中校验（ROOT_PIN=1 / SENTINEL=1 / FALSE_CMD=1 / LEFTOVER_UP=0）与 `bash -n` 语法校验；被测脚本输出完整归档（不再 `tail -20`）；新增日志 `evidence/fail-drill-script-r2.log`，旧 `fail-drill-script.log` 逐字节未动（SHA-256 前后一致）。
- 新证据：`MIGRATION_DIR=<真实根>/migrations`；`=== STEP 2: migrate up ===` 后紧接 `INJECTED_MIGRATE_STEP_REACHED=YES` 与 `FAIL: migrate up rc=0`，证明确实执行到注入点且注入命令真实失败；终局 `S2_DRYRUN_RESULT=FAIL` / `S2_DRYRUN_COMPLETE` / `CHECKS 26 FAILED` / `INJECTED_RUN_RC=1`；`TEMP_SCRIPT_REMOVED=yes` / `TEMP_EVIDENCE_DIR_REMOVED=yes`，两处 /tmp 产物实查不存在。
- 演练后 S2 库最终状态（只读查 5436）：version=4 dirty=false、角色 m2_app2/m2_evil2 在、账本 3 行、SECDEF 函数 3 个、app 直接表权限 0，仍为预期状态。
- 边界：迁移 SQL / SHA 清单 / S1 目录 / foundation / 冻结基线 / GATE-002 PARTIAL 全部零改动；5433/5435 未触碰；未连生产、未用付费资源。
- 状态：停在 S2，待架构按新 SHA 重新独立复核；S3 仍未授权。
