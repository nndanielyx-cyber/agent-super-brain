# M2.1 S2 阶段报告：权限与数据隔离（执行方自测，待架构独立复核）

- 放行基线：`9dc6bdf`（S1 PASS → S2 AUTHORIZED → S3 NOT AUTHORIZED）。
- 状态：S2 **已完成本地演练**，停在 S2，未进 S3；本报告是执行方自测，不作为架构验收结论。
- 边界：未改 M1/Runtime/冻结契约/设计基线/冻结 tag/GATE-001 原始证据；GATE-002 维持 PARTIAL；未连生产、未用付费资源。

## 一、交付物对照（架构 S2 授权范围）

| 授权项 | 落实 | 证据 |
| --- | --- | --- |
| 角色模型与最小权限 | 新建 m2_app2/m2_evil2，均非超级/非建库/非建角色；m2_admin 未改 | STEP 3/5 |
| 三角色权限隔离 | app 对 8 表零 DML、evil 无任何授权、audit_log 仅管理员 | STEP 5/8 |
| 关键事务函数调用边界 | 仅三个受控函数可被 app EXECUTE，写入唯一入口 | STEP 4/6/7 |
| SECURITY DEFINER / 受控所有者 / 固定 search_path | 三函数均 secdef=true、owner=m2_admin、search_path=pg_catalog,m2 | STEP 4 |
| 撤销 PUBLIC EXECUTE 并精确授权 | PUBLIC 全撤销，app 精确授予三函数；evil 无 | STEP 4 |
| audit_log 访问隔离 | 直接 SELECT 拒绝；无函数引用 audit_log（间接读取不可能） | STEP 8 |
| 正向/负向/越权测试 | 正向受控写入、负向绕过/审计/DDL、越权角色全 fail closed | STEP 6/7/8/9 |

## 二、计划 3.4 九项隔离验证映射

1. 应用角色 DDL 被拒绝 → STEP 9 PASS。
2. audit_log 读被拒绝（直接 + 间接）→ STEP 8 PASS。
3. 事件追加保护、历史零篡改 → STEP 7 PASS（无 UPDATE/DELETE 权限 + 行数不变 + 无 tamper actor）。
4. 不能绕过受控函数直改关键表 → STEP 7 PASS（直插被拒、直改/直删零改动）。
5. 越权角色一切访问被拒 → STEP 5/8 PASS。
6. 幂等按 scope 分域 → STEP 9 PASS（create 域键未与 task 域串键）。
7. 多任务数据隔离 → STEP 10 PASS。
8. 授权漂移防护（DEFAULT PRIVILEGES）→ STEP 11 PASS（新表未自动获权）。
9. SECURITY DEFINER 四重防护 → STEP 4 PASS。

## 三、迁移完整性与可回滚

- 八文件 SHA-256 门禁：`verify_checksum.sh` 全 OK；摘要不匹配即停（沿用 S1 机制）。
- 全新空白库：`S2-RUN-FULL.log` = `S2_DRYRUN_RESULT=PASS` / `CHECKS 0 FAILED` / `RUN_RC=0`（原始日志末行）。
- 回滚：STEP 13 down rc=0 → version=3 dirty=false、角色/账本表删除、函数回 SECURITY INVOKER、函数体 md5 不变；STEP 14 up rc=0 恢复 version=4。
- 失败注入四组全 PASS：预存在角色/账本表、凭证篡改、脚本强制失败，均 fail closed 且保留对象。

## 四、S1 基线不破坏（关键边界）

- 000001–000003 逐字节复制自 S1，SHA 一致，S1 目录零改动。
- 函数体 prosrc md5 与 S1 基线 diff 0 行；物理结构（表/列/索引/规则/函数体）与 S1 基线 diff 0 行；S2 仅改 `pg_proc.prosecdef/proconfig` 与授权/角色。

## 五、请求架构复核

按真实 diff `9dc6bdf..<本轮提交>` 对 S2 作独立复核，重点：受控函数四重防护真实性、最小权限与 audit_log 隔离、越权 fail closed、可回滚性、S1 基线零破坏。复核通过后另行裁定是否放行 S3；本方不自行进入 S3。
