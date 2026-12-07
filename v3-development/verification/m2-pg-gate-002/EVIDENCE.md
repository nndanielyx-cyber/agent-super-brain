# M2-PG-GATE-002 — PostgreSQL 14 项实测门禁（H-PG-001~006 定点整改证据册）

- 日期：2026-12-07
- 执行：执行 Agent（小弟）
- 架构复核基线：gate-001 证据提交 3214f01（架构独立静态审查结论：暂不接受 14/14 PASS，退回 H-PG-001~006）
- 前置基线：m2-design-baseline-v0.4 @ 6360a3b / m2-contract-v0.2 @ 6360a3b（均未动）
- gate-001 证据册**原样保留未覆盖**；本目录（m2-pg-gate-002）为独立整改轮
- 测试环境：PostgreSQL 17.12（Homebrew 本地安装，免费资源），隔离实例端口 5435（gate-001 failover 演练后新主），数据库 m2gate2（新建干净库），角色 m2_admin（建库）/ m2_app2（应用最小权限）/ m2_evil2（未授权）
- 总控：`scripts/run_all.sh`，终态日志 `logs/GATE-002-FINAL.log`，退出码 0

## 一、逐项整改落点

### H-PG-001（创建任务幂等唯一约束失效）— 已修复并实测
- **根因**：001 版 `uq_idem_create WHERE task_id IS NULL` 与 `create_task_tx` 写入非空 task_id 矛盾，创建记录从未受约束保护；001 项 4 两个并发用同一固定 task_id，第二请求触发的是 task_record 主键冲突，未证明创建幂等键唯一性。
- **修复**：`idempotency_record` 新增 `scope` 列（CHECK create/task），部分唯一索引改按 `scope` 判定（schema.sql，H-PG-001 注释）；`create_task_tx` 写 `scope='create'`、预检按 scope='create' 不看 task_id；异常处理按约束名区分——`uq_idem_create` → 冲突恢复路径（回滚→重读→指纹比对→恢复/拒绝），`task_record_pkey` → `TASK_ID_CONFLICT`（fail closed，不伪造恢复）。
- **实测（scripts/test_item4.sh，15/15 PASS）**：
  - 4b 并发竞态：两个**不同 task_id** + 同创建幂等键 + 同指纹同时发起 → 恰好 1 任务 / 1 首事件 / 1 条 scope='create' 幂等记录；落败请求 replayed=true 且恢复的响应指向获胜 task_id（同一原结果）；落败 task_id 在 task_record/event/projection/outbox 零残留。
  - 4c：同键不同指纹 → IDEMPOTENCY_KEY_REUSED，未创建任何任务。
  - 4d（约束独立生效直证）：应用角色绕过函数直插重复创建键 → uq_idem_create 拒绝（23505）。

### H-PG-002（失败仍返回成功退出码）— 已修复并双向验证
- **修复**：`scripts/lib.sh` 统一 assert/finish，FAIL_COUNT>0 时 finish 返回 1；所有"预期失败"断言改用显式 rc 变量（`\$?` 经 local 赋值被重置的坑已修）；run_all.sh 总控汇总、任一失败非零退出；bash 3.2 兼容（无 declare -A）。
- **双向实测**：干净全过 exit=0；单断言注入失败 → run_all exit=1 且正确标出 item1:FAIL（logs/verify-faildrill.log）；恢复后 exit=0。脚本 fail-fast 陷阱：run_all 每项独立捕获，不依赖 set -e。

### H-PG-003（项 1 缺部分写入后整体回滚）— 已补实测
- **新增**：`write_task_event_faulty` 故障注入函数——依次写 event→task→projection→idempotency，最后在 Outbox 阶段 RAISE（scripts/functions.sql）。
- **实测（test_item1.sh 1b 节，12/12 PASS）**：注入后 event/task/projection/idempotency/outbox 五表零残留；回滚干净后同 expected=1 正常写入成功（无脏状态）。

### H-PG-004（项 13 无真实对象存储集成）— 已补实测
- **真实 ima 集成**：真实非空证据文件（532 字节，SHA256 e0ff4345523ade2633ad831429bc572ffc5b4ff91422a699a001cf54def7d16d），create_media → 预签名 COS PUT（HTTP 200，evidence/cos-put-status.txt）→ add_knowledge 入库（media_id 见 evidence/ima-13b-receipt.json）。001 的空内容哈希（0 字节）问题已修正。
- **实测（test_item13b.sh，12/12 PASS）**：路径 B（orphan 全周期）——独立短事务建 UPLOADING 租约 → 登记事务 DO 块故障注入失败 → 引用零提交、租约回滚保持 UPLOADING → 清理器 KEEP_ACTIVE_OR_UNCONFIRMED_INTENT（双条件拦截生效）→ 裁决 ABANDONED 后 CLEANABLE；路径 A——正常登记提交含真实哈希/大小的 EvidenceReference、租约 REGISTERED 同事务置位、清理器 KEEP_HAS_COMMITTED_REF。

### H-PG-005（项 2 缺确定性锁等待证据）— 已补实测
- **实测（test_item2.sh 2b 节，7/7 PASS）**：写者 A 显式 `FOR UPDATE` 持锁挂 8s；B 发起同任务写入（expected=0，任务实际 seq=1 过期）。A 持锁期间实测：pg_stat_activity 中 B 的 wait_event=Lock/transactionid（logs/item2-lockwait-activity.txt）；pg_locks 存在 granted=false 请求（item2-lockwait-pglocks.txt ≥1）；B 进程阻塞未结束。A 释放后 B 获锁、锁内重读序号、过期请求 TASK_SEQUENCE_CONFLICT 拒绝，任务仍 1 条事件。

### H-PG-006（项 11 本地演练 ≠ 生产 fencing）— 分级认定
- gate-001 项 11 原始日志保留（流复制→promote timeline 2→fence→pg_rewind→只读 standby 回接），**本地演练证据有效**。
- 生产环境独立 fencing 机制（自动隔离旧主，非人工 pg_ctl stop）**未验证**，另行立项；项 11 整体评级 **PARTIAL**，不计入完整 PASS。

## 二、14 项终态评级

| 项 | 内容 | 评级 | 证据 |
|---|---|---|---|
| 1 | 事务原子性（含 1b 故障注入回滚） | PASS | test_item1.sh 12/12；summary-item1.txt |
| 2 | 任务级并发控制（含 2b 确定性锁等待） | PASS | test_item2.sh 7/7；item2-lockwait-*.txt |
| 3 | 唯一序号约束 | PASS | items_3_5_7_9_14（uq_event_task_seq 23505） |
| 4 | 幂等唯一约束（含 4b/4c/4d） | PASS | test_item4.sh 15/15（H-PG-001 修复验证） |
| 5 | 请求指纹校验 | PASS | item5.log IDEMPOTENCY_KEY_REUSED |
| 6 | 事件追加保护 | PASS | 项14 UPDATE/DELETE 拦截 + gate-001 日志保留 |
| 7 | 投影一致性 | PASS | 项7 投影=事件末端 |
| 8 | Outbox 一致性 | **PARTIAL** | 状态机/同事务建立 PASS（items_8_12 9/9）；真实 ima 投递重试待 M2.1 实现后集成验证 |
| 9 | 崩溃恢复 | PASS | 项9 pg_terminate_backend 强制终止零残留 |
| 10 | PITR | PASS | gate-001 原始日志保留（recovery stopping before commit of txn 817） |
| 11 | 主节点 fencing | **PARTIAL** | 本地演练 PASS（gate-001 日志）；生产独立 fencing 另行立项 |
| 12 | 历史回放快照 | PASS | items_8_12：RR 快照内 SNAP1=SNAP2=2、并发提交后总数 3 |
| 13 | 证据引用一致性（含 13b 真实 ima） | PASS | test_item13b.sh 12/12 + COS PUT 200 回执 |
| 14 | 权限边界 | PASS | 项14 DDL/审计/篡改全拒 |

总控终态（R1 遗留记录，已被 R2/R3 取代）：本节表格的评级结论仍有效，但 R1 总控把测试组计为单项且 OVERALL 语义有误（PASS 下含 PARTIAL 项）；终态以第六章 R3 为准。

## 三、如实登记（失败尝试记录，未删除）
- 002 首轮 run_all 5 组脚本失败：根因 = ①`\$?` 转义经 local 重置；②p_prev 传裸字符串（jsonb 语法错）；③项 2b expected 设计错误；④项 12 heredoc 事务随 psql 退出回滚；⑤重跑数据残留（补 reset_db.sh）。全部保留于 logs/ 对应文件。
- run_all.sh 首版用 declare -A（bash 3.2 不支持）已改写。
- 项 13b 首次 B2 注入用 RAISE（纯 SQL 非法）→ 改 DO 块；日志保留。
- 一次脚本备份/恢复文件名错误（t1.bak 误覆盖 test_items_3_5_7_9_14.sh）→ 重写修正；过程日志保留。

## 四、验收边界
- 本证据册为执行 Agent 自测，**不构成独立验证**；独立复跑入口：`scripts/reset_db.sh && scripts/run_all.sh`（需 PG17 实例 5435/m2gate2，重建步骤见 logs/setup.log）。
- 不构成架构验收、库主 M2.1 实施授权、生产数据库部署授权。
- 测试对象 gate13b-evidence-object.txt 已入库 ima 个人知识库，无法从 ima 侧删除（ma 平台无删除接口）——计入 ima 探针清理待办（与 001 轮 8 条目+1 orphan 同单）。

## 五、R2 定点整改（H-PG-001-R2 / 002-R2 / 004-R2 / H-PG-007，架构第二轮审查 2026-12-07）

### H-PG-001-R2：隔离顺序重放与并发竞态测试数据 — 已重测
- 4a 用独立键 key-create-seq-4a-001（task_id TA）；4b 用全新键 key-create-race-4b-001 + 全新 task_id（TD/TE，前置断言两者均不存在）；4c/4d 均改用 4b 键。
- 同步屏障：两请求自旋等待同一 epoch 后并发发射（logs/item4b-barrier.txt）。
- **双向响应断言（布尔分组修正后）**：恰一个 replayed=false（正常创建 CREATED）+ 一个 replayed=true（冲突恢复且响应指向获胜 task_id）；恰 1 任务/1 首事件/1 条创建域幂等记录；落败方零残留。
- **实测两轮方向均验证**：第 1 轮 B 创建/A 恢复，第 2 轮 A 创建/B 恢复（logs/item4b-A.log、item4b-B.log，GATE-002-R2-FINAL.log）——竞态方向随机、断言双向成立。
- 本轮修复过程如实记录：①首测发现 4b 复用 4a 的 task_id TA 致 A 撞主键返回 TASK_ID_CONFLICT（函数异常路由正确，测试设计错）→ 全新 task_id 隔离；②bash && / || 同优先级左结合导致断言分组错 → 改 $(( )) 算术分组；③bash 3.2 对 $VAR 后紧跟全角标点（0xEF 首字节）的变量名解析怪癖 → 全部 ${VAR} 大括号化。

### H-PG-002-R2：总控状态语义修正 — 已完成
- run_all.sh 输出 14 项独立状态（PASS/PARTIAL/FAIL 三态），项 8/11 单列 PARTIAL；OVERALL 规则：有 FAIL→FAIL(exit 1)、无 FAIL 有 PARTIAL→PARTIAL(exit 0)、全 PASS→PASS。
- 终态输出：`counts: PASS=12 PARTIAL=2 FAIL=0 (of 14)` + `GATE-002 OVERALL: PARTIAL`（logs/GATE-002-R2-FINAL.log）。

### H-PG-004-R2：独立对象生命周期 + 真实对象证据 — 已重测
- 两个独立真实对象：O1（orphan 路径，363B，sha256 ec66454f…4151b6，media_id …a6d42583…）与 O2（正常登记路径，366B，sha256 6b2304ba…4bc0b8，media_id …36f93e51…），各自 COS PUT 200 + add_knowledge 回执 + fetch 读回核验（evidence/ima-fetch-readback-R2.json、cos-put-status-R2.json、local-hashes-R2.txt）。
- O1 全周期：UPLOADING 租约（独立短事务）→ 登记事务 DO 块故障注入 → 引用零提交、租约回滚保持 UPLOADING → 清理器拦截 → 裁决 ABANDONED → 删除前二次核验（无引用+无有效租约+CLEANABLE）→ **远端真实删除如实 PARTIAL**（ima 平台无删除接口，对象记入 ima 清理待办；logs/item13b-remote-delete-O1.txt）。
- O2 全周期：REGISTERED 与 EvidenceReference 同事务提交（含真实哈希/大小）→ 清理器持续 KEEP_HAS_COMMITTED_REF。
- 隔离断言：两 URI 全程独立，O2 登记不影响 O1 orphan 状态（test_item13b.sh 19/19 PASS）。
- 脱敏：ima-13b-receipt.json 已移除 q-signature/q-ak/预签名 URL（临时凭证已过期；原始值存在于 b0c8a18 git 历史，无可逆风险）。

### H-PG-007：恢复 gate-001 原始日志 — 已完成
- `git checkout 3214f01 -- verification/m2-pg-gate-001/logs/standby.log`，恢复后 `git diff 3214f01 -- verification/m2-pg-gate-001/` = **0 行差异**（gate-001 与 3214f01 完全一致）。
- 项 11 重试脚本改用 gate-002 目录日志，杜绝再次污染。

### R2 终态
- `GATE-002 OVERALL: PARTIAL`（exit=0）——12 PASS + 项 8 PARTIAL（真实投递重试待 M2.1 集成）+ 项 11 PARTIAL（生产 fencing 另行立项）。
- 独立复跑入口不变：`scripts/reset_db.sh && scripts/run_all.sh`（PG17 @ 5435 / m2gate2）。

## 六、R3 整改（架构第三轮复核 H-PG-001-R3 / 002-R3 / 004-R3；H-PG-007 已关闭）

### H-PG-001-R3：4b 竞态断言对象与日志路由 — 已修复
架构指出的两处致命断言错误经本地核实属实：
1. **计数代答**：4b 任务数量断言原查 `TA/TB`（TA 为 4a 已建任务，count=1 为 4a 代答）→ 全部改为逐轮 `TD<R>/TE<R>` 计数。
2. **日志路由恒错**：原 `WIN_LOG=$([ "$WIN" = "$TA" ] && ...)` 中 WIN∈{TD,TE} 永不等于 TA，胜/负日志均指向 B → 改为**固定映射**（进程 A ↔ TD、进程 B ↔ TE），获胜/落败日志由 replayed=false 所在进程直接确定，不再猜测。
3. **落败方断言补强**：落败日志显式断言 `replayed=true` 且响应 task_id == 获胜方（两条独立断言）。
4. **双向竞态逐轮归档**：竞态改为循环（每轮全新键+全新 task_id 对，时间戳同步屏障），直至两个方向均观测到（上限 8 轮防死循环）；本轮实际 6 轮（r1~r5 TE-wins、r6 TD-wins），12 份日志逐轮归档 `logs/item4b-r{1..6}-{A,B}.log`；双向覆盖作为独立断言。

### H-PG-002-R3：总控 14 项逐项独立三态 — 已修复
架构指出问题属实（原总控把 items_3_5_7_9_14 / items_8_12 各计 1 项，实际输出 9 行计 7 PASS，与 EVIDENCE 宣称不一致）：
1. lib.sh 新增**项级作用域归因**（`set_item_scope` / 断言失败自动记录 / `emit_item_status`），每个测试脚本逐项输出 `ITEMSTATUS <n>=<三态>` 行，测试组不再冒充项状态；项 6（事件追加保护）由项 14 段的 UPDATE/DELETE 拦截断言实跑支撑（scope="6 14"）。
2. run_all.sh 重写：逐项解析 ITEMP 行 → 逐项打印 → 计数严格=14 校验（缺项/未知态一律计 FAIL）→ OVERALL 规则不变（FAIL→exit 1；无 FAIL 有 PARTIAL→PARTIAL exit 0；全 PASS→PASS）。
3. **失败注入演练归档**：`scripts/fail_drill.sh` 构造含注入 FAIL（item2）+ 缺项（item5/7/9）的假 results，喂给 run_all 的 report 子模式（与正常路径完全相同的汇总逻辑），实测 OVERALL: FAIL + exit 1 + 缺项如实标注（`logs/GATE-002-R3-FAILDRILL.log`）。干净运行日志 = `logs/GATE-002-R3-FINAL.log`。
4. 旧日志历史标注：GATE-002-FINAL.log / GATE-002-R2-FINAL.log 文件头均已加 HISTORY-NOTICE（过程追溯用，非终态）。

### H-PG-004-R3：逐对象读回 SHA-256 闭环 — 已补齐
1. **读回能力边界如实登记**：`fetch_media_content` 返回 parsed XML（非原文件字节），字节级 SHA-256 经该 API 不可实现；采用**确定性规范化闭环**——读回 XML 提取 `<p id=p-1..p-3>` 文本按序 join `\n` 取 SHA-256，本地文件前三个非空行同规则，两者相等即闭环；提取规则确定性，可独立复算（规则写入证据 JSON）。
2. **完整读回归档**：`evidence/ima-fetch-full-O1.json` / `O2.json` 保存无截断的完整原始读回响应 + media_id 绑定 + 规范化哈希；本轮复算值：O1 `5f20eb3f...84374`、O2 `b7bd8e7c...60ff`，本地==读回均成立（`evidence/readback-sha-closure-R3.txt`）。
3. **逐对象绑定断言**：上传证据恰 2 条 HTTP 200、逐条与 O1/O2 media_id 绑定；读回标记行逐对象匹配（不再"任一对象"式检查）。
4. **远端删除维持如实 PARTIAL**：O1 远端删除仍未执行（ima 平台无删除接口），不以数据库 CLEANABLE 冒称删除成功；对象在 ima 清理待办。

### R3 终态（GATE-002-R3-FINAL.log，exit=0）
- **14 项逐项**：item1~item14 每项独立三态；`counts: PASS=12 PARTIAL=2 FAIL=0 (must sum to 14)`；`GATE-002 OVERALL: PARTIAL`。
- 项 8 PARTIAL（真实 ima 投递重试待 M2.1 集成）、项 11 PARTIAL（生产独立 fencing 另行立项），其余 12 项 PASS；失败注入演练 PASS（失败路径真实生效）。
- 本轮断言总数：item1=12 / item2=7 / items_3_5_7_9_14=8 / item4=85（6 轮竞态）/ items_8_12=9 / item13b=24，全部 0 FAIL。
- 独立复跑入口不变：`scripts/reset_db.sh && scripts/run_all.sh`（PG17 @ 5435 / m2gate2 仍在本机运行）。
- 过程性失败日志全部保留：首轮 item4/item13b 崩溃（全角标点吞字节 `unbound variable`）修复记录见 logs/summary-*.txt。

## 七、R4 定点整改（架构第四轮复核 H-PG-002-R4；001-R3/004-R3 裁定通过，观察项登记）

### 裁定转录
- H-PG-001-R3 基本通过（保留观察：race_round 用通用退出码区分竞态方向，健壮性可再补强——已登记未本轮修改）；H-PG-004-R3 证据闭环通过（边界保留：规范化文本闭环≠原始字节级完整性，远端删除未验证故 PARTIAL 合理）；H-PG-002-R3 暂不通过——总控 `head -1` 逻辑只验证「14 个编号都能找到第一条状态」，未验证原始记录恰 14 条、各一次、无未知项，重复/冲突状态会被覆盖。

### H-PG-002-R4：总控输入完整性与唯一性校验 — 已修复
1. `report()` 重写，废除一切"取第一条"语义：
   - **原始记录总数校验**：`raw ITEMP records` 必须恰为 14，否则 `input integrity violated` + OVERALL FAIL；
   - **未知项号**：不在 1~14 的原始记录 → `FAIL(UNKNOWN_ITEM)` 逐项列出；
   - **重复项**：同项号多条 → `FAIL(DUP xN same-state)`（即便重复同态也违反唯一性）；
   - **状态冲突**：同项号多种状态 → `FAIL(DUP xN CONFLICT states: ...)`，状态整体不采纳（既不用首条也不用末条覆盖）；
   - **缺项**：1~14 中无记录 → `FAIL(MISSING)`；
   - 未知状态字面量 → `FAIL(UNKNOWN_STATE:...)`。
2. **四类失败注入全部实测通过**（`scripts/fail_drill.sh` R4 版，喂假数据走与正常路径完全相同的 report 逻辑，归档 `logs/GATE-002-R4-FAILDRILL.log`）：
   - S1 正常 14 项 → 按真实三态汇总（OVERALL: PARTIAL, exit 0）；
   - S2 重复 item4 → `FAIL(DUP x2 same-state)` + raw=15 违规识别 + exit 1；
   - S3 item15 → `FAIL(UNKNOWN_ITEM)` + exit 1；
   - S4 item4 同时 PASS+FAIL → `FAIL(DUP x2 CONFLICT states: PASS FAIL)` + exit 1。
   - 演练过程记录：S1 初测 FAIL 根因 = drill 断言前 awk `print n cnt[n]` 缺逗号致字符串连接（`21 PASS`），修复后四场景全过；S4 断言 grep 模式双空格不匹配一轮修正。全部失败尝试保留在 FAILDRILL.log 迭代过程。
3. **正常路径复跑不受影响**：`GATE-002-R4-FINAL.log` raw records=14、`PASS=12 PARTIAL=2 FAIL=0`、`OVERALL: PARTIAL`（exit 0）；本轮竞态 2 轮即覆盖双向（r1 TD-wins、r2 TE-wins，R3 的 r3~r6 为历史日志保留）。
4. **范围纪律**：仅修改 run_all.sh 与 fail_drill.sh；未触碰其他门禁脚本、gate-001 目录（diff vs 3214f01 仍为 0）、四冻结 tag、M1/Runtime。

### R4 终态
- `GATE-002 OVERALL: PARTIAL`（exit=0）——12 PASS + 项 8 PARTIAL + 项 11 PARTIAL + 0 FAIL；总控输入完整性/唯一性校验经四类注入实测闭环。
- 独立复跑入口不变：`scripts/reset_db.sh && scripts/run_all.sh`（PG17 @ 5435 / m2gate2）。
- M2.1 继续冻结：待架构复核真实 diff + 独立复跑 + 库主授权；12 PASS + 2 PARTIAL ≠ 14 PASS，不为通过门禁人为升级评级。

## 八、独立复跑原始终端记录（架构第四轮复核通过后交付）

- 原始终端记录：`evidence/independent-rerun-transcript.txt`（三段命令逐字执行，完整 stdout/stderr + 实际退出码 + Git SHA）。
- 复跑时间：2026-12-07 21:06:44 +0800；被审代码 HEAD=`0919566fff0222d32ccc5f4e58790c2c589256f2`；PG 实例 PostgreSQL 17.12 (Homebrew, aarch64-apple-darwin)。
- 命令序列（架构指定）：`scripts/reset_db.sh` → `scripts/run_all.sh` → `echo "EXIT_CODE=$?"`（`$?` 紧跟 run_all，未经过任何中间命令）。
- 结果：reset 成功；run_all 14 项逐项输出 raw records=14、`PASS=12 PARTIAL=2 FAIL=0`、`GATE-002 OVERALL: PARTIAL`；**EXIT_CODE=0**；复跑末 `GIT_SHA_AT_REPLAY` 仍为 0919566。
- 工作区状态如实登记：transcript 头部 `WORKTREE_DIRTY_FILES_BEFORE=24`——指本执行方连续复跑产生的 23 份日志覆盖 + 1 份新 transcript 归档；经 `git status --porcelain` 逐项核对，无任何 scripts/、设计/契约文档或台账变更（代码与文档零变更），GitHub 远端被审代码严格为 0919566。
- 边界：这是执行方本地 PostgreSQL 实例上的复跑记录，不冒充架构侧数据库独立复跑；当前提交无 CI 状态检查记录。

## 九、架构侧独立验证执行记录（Codex 独立通道，2026-12-07 21:36）

架构方在移动端、无本机终端，约定由 Codex 作为独立执行通道在干净环境执行、原样回传输出，架构方判读结论。执行通道严格只跑命令、不下 PASS/FAIL 判断。

- 环境：`/tmp/asb-pg-arch-verify` @ 127.0.0.1:5435（全新 initdb，PG 17.12），schema/functions 从被审 SHA `0919566` 原样灌入；脚本从 `0919566` 检出、逐字节 MATCH（本轮后复核 run_all/test_items_3_5_7_9_14/test_item4/lib 全部 MATCH）。
- 原始记录：`evidence/codex-exec-run1-full.txt`（首轮）、`evidence/codex-exec-run2-full.txt`（对齐后终轮，含 Codex 完整会话）；精简 transcript `evidence/codex-arch-verify-transcript.txt`（终轮）、`evidence/codex-arch-verify-run1-envbug.txt`（首轮 FAIL 留痕）。

### 9.1 首轮 FAIL（如实留痕，根因为执行方环境搭建失误，非被测代码）
- 首轮结果：`counts: PASS=10 PARTIAL=2 FAIL=2`、`GATE-002 OVERALL: FAIL`，item6/item14 FAIL，失败断言「项14: m2_app2 读审计表被拒绝」。
- 根因：执行方搭干净环境时用 `GRANT ... ON ALL TABLES IN SCHEMA m2 TO m2_app2` 把 `m2.audit_log` 的读权也授出；而被审门禁项14 要求 m2_app2 对审计表无读权（原环境即如此）。属环境搭建与被测设计不一致，非代码缺陷、非脚本缺陷。
- 佐证：对照保留的原实例数据目录 `/tmp/pg-gate-standby`（临时端口 5439 只读查授权）确认原模型——`audit_log` 对 m2_app2 为 f|f，其余 7 表为 t|t，schema USAGE/函数 EXECUTE 为 t|t。
- 修正：`REVOKE SELECT,INSERT,UPDATE,DELETE ON m2.audit_log FROM m2_app2` + 撤销对应 DEFAULT PRIVILEGES；复核 audit_log=f、其余表 t|t、函数执行权=t，与原环境逐项一致。首轮失败日志原样保留，不删改。

### 9.2 终轮（环境对齐后，Codex 重跑）
- `RUN_AT=2026-12-07 21:36:33 +0800`；被审基线 `0919566fff0222d32ccc5f4e58790c2c589256f2`；PG 17.12。
- reset_db.sh → RESET_OK；run_all.sh → 6 个测试脚本全部 exit 0（断言数 12/7/8/33/9/24）；14 项逐项输出 raw records=14。
- `counts: PASS=12 PARTIAL=2 FAIL=0`（项8/11 PARTIAL）；`GATE-002 OVERALL: PARTIAL`；`EXIT_CODE=0`（紧随 run_all.sh 捕获）。
- DB 状态：tables=8、functions=4、`app2_audit_log_select=false`。
- 边界：本机 Codex 执行 ≠ 架构方亲自执机；结果供架构方判读，GATE-002 仍为 PARTIAL，M2.1 继续冻结，待架构验收 + 库主授权。
