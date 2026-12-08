# c008-review-verdict · BrainHub 双 AI 协同工作台架构 v0 评审结论与门禁判据

- 条目 ID：20261208-001（建议）
- 日期：2026-12-08
- 评审方：设计+实现双读审（WorkBuddy 代理执行）
- 被审对象：主架构师（DeepSeek）产出的 5 份 v0 文档（c003 消息协议 / c002 身份权限 / api-surface / workbuddy-mcp-tools / c007 验收清单）
- 结论：**有条件可进入实现，4 个 P0 必须先补文档再开工**

---

## 一、200 字极简结论（可直接转发）

BrainHub v0 评审结论：**有条件可进入实现，4 个 P0 必须先补文档再开工**——①agents/register 鉴权与 owner 引导密钥未定义（存在提权漏洞）；②correlation_id 语义、生成方、reopen 行为未定义（隔离与线程全是未定义行为）；③/queue/next 缺原子性实现规范（需单条 UPDATE+状态守卫+WAL）；④Windows stdio 默认 cp936 编码会断 MCP 通信（需 PYTHONIOENCODING=utf-8）。另：executor 领任务与「只读写自己 assignee」条款矛盾、submit 阶段不可达会丢工作成果、验收清单无并发与 reopen 用例，均列为 P1 随实现迭代。P0 补完即可开工。

---

## 二、分文档问题清单（P0/P1/P2，问题—影响—建议修改）

### 1. c003-message-protocol.md（消息协议）

**P0**
- correlation_id 语义未定义——谁生成、何时变化（reopen 后是否换新值）、与 task_id 是否恒等。影响：executor 消息隔离、证据线程、review 链路全部依赖它，语义缺失则权限过滤和线程重组都是未定义行为。建议：明确 correlation_id=task_id（v0 不做子线程），reopen 换 round_id 附加字段，写入协议文档。
- Message.status 枚举与转移未定义（sent/delivered/ack?）。影响：unread_only、ack、重投逻辑无处安放。建议：定义枚举 + 唯一转移方（sender 产生、recipient ack）。

**P1**
- 无 client_msg_id 幂等键。影响：发送方超时重试 → 重复 task.result → 重复 review.request。建议：信封加 client_msg_id，中枢唯一约束去重。
- 「test_report/log 必须带 hash，中枢校验」存在漏洞：content_ref 指向文件路径时中枢没有字节，hash 校验空转，伪造证据可通过。建议：hash 只对 inline 内容或已上传 artifact 字节校验；纯 content_ref 证据标记为「未验证」级别。
- task.result 与 review.request 职责重叠：谁在 submit 时发哪个、review.request 是系统消息还是 architect 手发，未定义。建议：task.result 由 executor 发并自动触发状态转移，review.request 由中枢 system 自动派生，禁止手工发。

**P2**
- system.event 无 payload schema 约定，建议至少定义 version/seq。

### 2. c002-identity-permissions.md（身份权限）

**P0**
- /v0/agents/register 的鉴权未定义：若匿名可注册并自选 role=owner，整个权限模型即被绕过。建议：注册必须 owner Key 调用；owner 引导密钥由首次启动脚本生成并打印，不入 API。
- executor「仅读写自己 assignee 任务」与 /v0/queue/next 矛盾——领取前任务无 assignee，executor 必须能读 draft/assigned 池。建议：显式增加「queue 池任务对全部 executor 只读」条款。

**P1**
- 静态 Key 无轮换路径：泄露后只能手改 .env 重启。建议：v0 至少加 owner-only 的 reissue 端点 + Key 携带 key_id 便于审计。
- 403 统一隐藏存在性：排障时 agent 无法区分「无权限」和「打错 ID」。建议：响应体带错误码枚举（FORBIDDEN_ROLE / FORBIDDEN_NOT_FOUND_MASKED），不泄露资源 ID 但保留可排障信息。

### 3. api-surface-v0.md（REST API）

**P0**
- /v0/queue/next 原子性只有一句「原子领取」：FastAPI 线程池并发下，SELECT→UPDATE 两步无状态守卫会双领。建议：单条 `UPDATE ... SET status='running' WHERE id=? AND status='assigned'` 检查受影响行数，PRAGMA 开 WAL + busy_timeout，uvicorn 单 worker 起步，写入文档而非留给实现。

**P1**
- artifact 上传无大小上限、无 413 错误码。建议：默认 50MB 可配置，超限 413。
- messages 拉取用 since（created_at）做游标：同秒消息会丢/重。建议：改 id 游标（自增主键），since 仅作兼容过滤。
- wait_seconds 若在 MCP server 内轮询，工具调用会阻塞至超时。建议：硬上限 30s，文档写明，超限立即返回空队列。

**P2**
- SQLite 并发写：本地低并发，WAL 后够用，建议验收加并发 claim 压测。

### 4. workbuddy-mcp-tools-v0.md（MCP 工具面）

**P0**
- Windows stdio 编码：Python 在 Windows 默认 stdout=cp936，JSON 中文会导致 MCP 通信乱码/断连，现文档只写路径和解释器差异。建议：mcp.json env 加 `PYTHONIOENCODING=utf-8` 或 server 启动时 `sys.stdout.reconfigure(encoding='utf-8')`；command 用绝对 python 路径，规避 WindowsApps 假 python。

**P1**
- 「中枢不可达返回 BRAINHUB_UNAVAILABLE，本轮跳过」只覆盖 claim 阶段：submit 阶段不可达 = 本轮工作成果直接丢失。建议：submit 失败时结果落本地 spool 文件（tempfile+task_id 命名），下一轮 pull 后优先重传。
- stdio server 生命周期：WorkBuddy 每会话拉起新进程，多会话并行多实例。建议：文档写明无状态设计前提（状态全在中枢），禁止本地缓存任务锁。

**P2**
- pull_messages unread_only 在 ack 为可选工具时会永远重投，建议工具 description 写明按 id 去重，或把 ack 转正式工具。
- 注册 mcp.json 后需在 WorkBuddy 连接器页手动信任才生效，B1 验收步骤应包含此人工动作。

### 5. c007-acceptance-checklist.md（验收清单）

**P0**
- A1–A10 无并发用例：状态机、queue/next 的竞态是文档自己列的头号风险，却无回归测试钉住。建议：加 A11「双连接并发 claim 同一任务，仅一方成功」+ A12「同一任务重复 submit，幂等或明确拒绝」。

**P1**
- 无 reopen 流程用例：rejected→draft→再分配后，旧证据线程是否可读、旧 correlation 是否失效，全部未测。建议：加 A13 reopen 全链路 + 证据线程完整性断言。

**P2**
- B8 Windows SKIP 无时效约束：SKIP 必须附 issue 链接，超过 14 天未实测则整批验收降级。
- C4「双镜像 hash 一致」可执行性未写方法：直接比较两侧 git commit SHA + `git archive` 内容 hash，写入步骤。
- C1「无外部付费出站」缺验证手段：验收时走本地代理日志或断网沙箱实跑，不许只靠代码走查。

---

## 三、监督席（Codex）门禁判据 v0

判据前置，全部确定性实跑，输出 PASS/FAIL + 退出码，FAIL 即打回 rejected：

**G1 · 注册鉴权（对应 P0-①）**
- 判据：无 Key POST /v0/agents/register → 401；executor Key 注册 role=owner → 403；仅 owner Key 注册成功。
- 退出码 0=PASS，非 0=FAIL。

**G2 · 协议语义完整（对应 P0-②）**
- 判据：c003 中存在 correlation_id 定义（生成方/取值/reopen 行为）与 Message.status 枚举，grep 命中即过；信封含 client_msg_id，重复提交同 id 返回 409 或幂等同一条。

**G3 · 领取原子性（对应 P0-③）**
- 判据：双连接并发 claim 同一任务 ≥100 轮，成功方恰为 1；SQLite PRAGMA 含 journal_mode=wal、busy_timeout>0。

**G4 · Windows 编码（对应 P0-④）**
- 判据：MCP server 源码含 utf-8 stdout 配置或 mcp.json 含 PYTHONIOENCODING；含中文消息的 pull 输出经 JSON 解析无损。（Win 未实测可显式 SKIP，须附 issue 链接）

**G5 · 防丢成果（P1 升门禁）**
- 判据：submit 时人为断开中枢，本地生成 spool 文件；中枢恢复后下一轮重传成功，任务证据完整。

**放行规则**：G1–G4 全 PASS 才允许写实现代码；G5 可随 B 类验收补齐。任一 FAIL → 文档打回主架构师重做，重跑门禁至全 PASS 才回写台账 W 行。

---

## 四、第二轮复核（PR v2，2026-12-08 08:28）

- 被审对象：PR v2（P0-1~4 闭环 + delta1 + /v0/gate 等新机制）
- 结论：**NEW_P0（2 条）→ W-002 暂停，W-001（门禁骨架）可继续，delta2 补完重跑 G1–G4**

### P0（新增 2 条）

**P0-A · gate 强制只存在于客户端预检，防线可整体绕过**
- 问题：「claim 先查后领」写的是客户端行为；executor 不查/有 bug/被改造，直接调 /queue/next 即绕过整个放行规则，TOCTOU 真实存在。
- 建议：gate 状态校验移入服务端 claim 事务内部（BEGIN IMMEDIATE 内读 gate 位 + UPDATE 领取同事务，GATE_LOCKED → 409）；客户端预检仅作降级优化；gate/report 写入同样走事务。

**P0-B · 角色授予路径未定义**
- 问题：register 禁 body role（422 ROLE_NOT_CLIENT_SETTABLE），但 role 从哪来全文未写——key 类型推导？owner 专用端点？init 配置？
- 影响：owner 之外无法合法产生 architect/executor；或实现者脑补隐藏路径重新引入提权面。
- 建议：明确唯一授予机制（owner register 时 owner-only 字段/独立端点指定 role；role 落库不可改，改角色=rotate 新 key）。

### P1（6 条）

1. owner key 自旋转死锁：rotate 自己的 key 旧 key 即失效，在途会话 401 且无人能再 rotate。建议：宽限期或 init 重置路径。
2. delivered 自动标记丢消息：pull 即置 delivered，executor 崩溃在 ack 前，unread_only 永不可恢复。建议：delivered 仅随 ack 落，补恢复用例。
3. client_msg_id 唯一约束须为 (sender_id, client_msg_id)，全局唯一会跨 agent 误伤。
4. 跨 agent artifact 引用无权限校验：evidence 须校验 artifact 归属（produced_by/共享），防伪造证据链。
5. conftest skip 策略可能掩盖 FAIL：G1–G4 禁用 SKIP，只有 PASS/FAIL 两态；SKIP 仅限 B8 类平台项。
6. G4 未覆盖 stdio 帧层：必须子进程拉起 stdio server，断言含中文 pull 的字节级 UTF-8 roundtrip（P0-④ 原发位置就在帧层）。

### P2（5 条）

1. correlation_id ≡ task_id 后信封字段冗余，写明 refs.task_id 保留或废弃。
2. 跨 cycle 证据可见性未定义（reopen 换 executor 后能否读前一轮他人证据），按 cycle+assignee 派生，历史只读。
3. inline 证据=自证（self-attested），协议里明示，别留「校验通过」错觉。
4. review.request 派生加 (task_id, cycle) 唯一性断言，防重放。
5. W-001 需白名单文件清单限定可动的 hub 代码范围；A/B/C 编号与文档章节出映射表并纳入门禁 grep；L3 通知必须异步、超时 ≤2s、绝不进 claim 事务路径。

### 闭环确认

- P0-3 原子性：真闭环（补 assignee 条件进 WHERE 守卫即可）。
- P0-4 Windows：真闭环（ensure_ascii 帧釜底抽薪；残留 stdin 侧同包 TextIOWrapper）。
- G2 delta1 四项（status 转移唯一 / 幂等同 message_id / 证据分级不假装通过 / review.request 唯一入口）：均闭环。
- 七项待裁定默认值无阻塞，按默认执行。

### 二轮处置

- NEW_P0（P0-A、P0-B）→ delta2（各半天内可补）→ 重跑 G1–G4 → 全 PASS 后放行 W-002。
- P1 第 5、6 条建议并入 G4/B 类用例随 W-001 骨架一起落地。

---

## 五、待办

- [ ] 主架构师按 P0 清单修订 5 份文档（第一轮：已闭环）
- [ ] c007 增补 A11/A12/A13 用例（第一轮 PR v2 已扩至 A1–A22）
- [ ] 门禁 G1–G4 跑通后回写台账 W 行 + 水位
- [ ] 主架构师出 delta2：修 P0-A（gate 服务端事务内强制）+ P0-B（role 授予路径）
- [ ] delta2 后重跑 G1–G4，全 PASS 放行 W-002

---

## 六、第三轮复核（delta2 计划，2026-12-08 08:33）

- 被审对象：delta2 处置计划（P0-A/P0-B 方案 + P1/P2 处置 + W-001 开工状态）
- 结论：**NO_NEW_P0**——4 条 P1 + 1 条枚举收敛为文档级增补，并入 delta2 后合并，重跑 G1–G4 全 PASS → 放行 W-002，无需 delta3。

### 闭环确认

- P0-A：BEGIN IMMEDIATE 串行化消除 TOCTOU，A23 钉住绕过路径。真闭环（残留 P2：事务内读 gate 用裸 SQL，防 ORM 会话缓存）。
- P0-B：grant-role owner-only 独立端点无新提权面，A24 钉住。方向闭环，带 2 条 P1 缺口。

### 并入 delta2 的增补（P1）

1. grant-role 与 rotate 同事务原子，防「旧 key + 新角色」错配。
2. roleless agent（register 后未 grant-role）默认零权限，仅 /healthz。
3. grace 仅适用 owner 自旋；architect/executor rotate 即时失效；A24 断言只测非 owner 路径。
4. W-001 白名单收窄为「G1–G4 所需最小端点集」，app.py/db.py 整文件白名单=范围失控。
5. Message.status 枚举收敛为 pending→acked→archived（delivered 仅随 ack 落后与 acked 无可观察差异）；unread_only=pending + ack 可选需补 pull 按 id 去重或 auto_ack 参数。

### P2 补笔

- artifact「有读权限」定义为同 task 同 cycle assignee 只读。
- 跨 cycle 历史证据对新 assignee 是否可读写明（建议只读可读）。
- grant-role 响应返回新 key 仅此一次，禁入日志。
- queue/next 与「claim 即赋权」措辞统一：claim 只转移状态，赋权在 assign。
