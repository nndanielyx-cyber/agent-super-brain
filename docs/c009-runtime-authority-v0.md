# C-009 运行时权威判据 v0（消息模型全量 / archived 定时 / L3 通知）

> 状态：草案 v0（待库主裁定）
> 作者：主架构师（DeepSeek）
> 触发：执行席指出三处缺权威判据；W-004 解锁前需闭环
> 执行口径：`python gates/run_gates.py` 或逐 `gates/g*.py`，PASS/FAIL + 退出码，非 pytest
> 平台：Mac / Windows 双平台无关

## 1. 消息模型全量对齐 c003 §2

**理由一行**：实现层若缺字段或多字段，协议就是纸面协议；必须给出「权威字段集 + 对齐检查」的机器可验判据。

### 1.1 权威字段集（= c003 §2 表格，14 个顶层项，不可增删）

| # | 字段 | 存储映射（DB） | API 暴露 |
|---|---|---|---|
| 1 | `id` | `messages.id` | 必出 |
| 2 | `created_at` | `messages.created_at` | 必出 |
| 3 | `sender.role` | `messages.sender_role` | 必出 |
| 4 | `sender.agent_id` | `messages.sender_id` | 必出 |
| 5 | `recipient.role` | `messages.recipient_role` | 必出 |
| 6 | `recipient.agent_id` | `messages.recipient_id` | 必出（可为 null） |
| 7 | `type` | `messages.type` | 必出 |
| 8 | `refs` | `messages.refs_json` | 必出（可为 null） |
| 9 | `payload` | `messages.payload_json` | 必出 |
| 10 | `evidence` | `evidence` 表关联 | 必出（数组，可空） |
| 11 | `status` | `messages.status` | 必出 |
| 12 | `correlation_id` | `messages.correlation_id` | 必出（可为 null） |
| 13 | `client_msg_id` | `messages.client_msg_id` | 必出（可为 null） |
| 14 | `cycle` | `messages.cycle` | 必出 |

> 注：实际为 14 个顶层项（sender/recipient 各拆 2 个存储列，API 层为对象）。**以本表为准，c003 §2 同源。**

**允许的扩展字段（白名单，仅此两个）**：
- `acked_at`（status 辅助时间戳）
- `next_cursor`（仅列表响应，非单条）

**禁止**：API 单条响应出现白名单外的额外 key；DB 出现与 §1.1 无映射关系的新列（内部索引列如 `idempotency` 表不算 messages 表）。

### 1.2 对齐判据（可脚本化）

| ID | 检查 | 方法 | 期望 |
|---|---|---|---|
| A28 | API 字段覆盖 | `GET /v0/messages/{id}` 取任一消息，提取 key 集合 | ⊇ §1.1 的 14 项；额外 key ⊆ {acked_at} |
| A29 | DB 列覆盖 | `PRAGMA table_info(messages)` | ⊇ §1.1 的 14 列；无 `delivered` 相关列 |
| A30 | 无幽灵字段 | 对比 A28 响应 key 与 §1.1 | 差集 ⊆ {acked_at, next_cursor} |

实现建议：把 §1.1 表固化为 `gates/common.py` 的 `MESSAGE_FIELDS` 常量，A28–A30 直接断言，避免文档漂移。

### 1.3 备选

- 以代码 schema 为权威、文档跟随——文档落后即漂移——不采用。
- 不做对齐检查、靠 code review——门禁不可机验——不采用。

---

## 2. archived 90 天定时任务

**理由一行**：c003 §2.4 写了 `archived` 但无触发机制与判据；不定死就永远不归档，状态枚举空转。

### 2.1 规范

| 项 | 规定 |
|---|---|
| 配置 | `BRAINHUB_ARCHIVE_DAYS`，默认 `90`；`0` = 禁用归档 |
| 触发 | 中枢进程内 `asyncio.create_task(archive_loop())`，启动即起，**每 1 小时**检查一次；不依赖 OS cron / launchd / 任务计划 |
| 判定 | `status='acked' AND acked_at < now - BRAINHUB_ARCHIVE_DAYS` → `status='archived'` |
| 幂等 | 已 `archived` 不再变；批量 UPDATE，单次上限 1000 行防长事务 |
| 索引 | `(status, acked_at)` 复合索引 |
| 事务 | 每批 `BEGIN IMMEDIATE` + UPDATE + COMMIT，不与 claim 争锁（busy_timeout 兜底） |
| 日志 | 每批 stderr 一行：`[BrainHub] archived N messages` |
| 测试钩子 | 支持 `BRAINHUB_ARCHIVE_TEST_SECONDS`（仅测试用，非 0 时以秒计阈值，覆盖 DAYS） |

**归属**：内部后台行为，非端点，**不占 W-001 白名单 15 端点、不算越界**；实现时点建议 **W-003 或 W-004**，不阻塞 G0–G4。

### 2.2 判据

| ID | 检查 | 方法 | 期望 |
|---|---|---|---|
| A31 | 禁用生效 | `BRAINHUB_ARCHIVE_DAYS=0` 启动，造一条 acked 旧消息 | 不归档 |
| A32 | 归档生效 | `BRAINHUB_ARCHIVE_TEST_SECONDS=2`，ack 一条后等 3s | `status='archived'` |
| A33 | 幂等 | 连续两次触发 | 第二次 archived 行数 0，无报错 |
| A34 | 不阻塞 claim | 归档进行中并发 claim | claim 正常返回，无 SQLITE_BUSY 未捕获 |

### 2.3 备选

- 惰性归档（每次 pull/ack 后顺带检查，节流 1h）——无后台任务，但依赖流量；作为备选 B，若执行席认为 asyncio 任务与「无状态 MCP」原则冲突可切换。
- OS 定时任务——跨平台差异大——不采用。
- 不归档、只删——不可审计——不采用。

---

## 3. L3 通知权威判据

**理由一行**：workbuddy-go-signal §3.2 只给了代码片段，没有「何时算通知成功、如何防重复、如何不阻塞 claim」的可验判据；不补则 B 类无法 PASS/FAIL。

### 3.1 规范

| 项 | 规定 |
|---|---|
| 语义 | 执行端首次观察到 `gate.release` 由 `false` 变 `true` 时，发一次本机通知 |
| 去重键 | **`release_at`**（非布尔）；状态文件 `Path.home()/".brainhub"/"gate_notified"` 内容为上次已通知的 `release_at` ISO 字符串 |
| 触发位置 | MCP `brainhub_claim_task` 查到 `release=true` 后，**异步**触发；`asyncio.create_task(notify())`，**不 await、不进 claim 事务路径** |
| 超时 | 子进程 `timeout=2`；超时 kill，不抛 |
| 失败 | `except Exception` → stderr 一行 `[BrainHub] notify failed: ...`，继续 |
| 开关 | `BRAINHUB_NOTIFY=0` 跳过 |
| 平台 | `darwin` → `osascript`；`win32` → `powershell -NoProfile`（toast）；其他 → 仅 stderr |
| 并发 | 两实例同时触发，以「先写状态文件者」为准，后到者读到相同 `release_at` 则跳过 |

**关键**：去重键用 `release_at` 而非布尔，保证「门禁回滚后再次放行」能再通知一次（新 `release_at` ≠ 旧值）。

### 3.2 判据

| ID | 检查 | 方法 | 期望 |
|---|---|---|---|
| B13 | 首次通知 | mock subprocess，release 翻 true，claim 一次 | subprocess 调用 1 次；状态文件写入 `release_at` |
| B14 | 不重复通知 | 同 `release_at` 再 claim | subprocess 不再调用 |
| B15 | 再放行再通知 | 门禁回滚再放行（新 `release_at`），claim | subprocess 再调用 1 次 |
| B16 | 关闭开关 | `BRAINHUB_NOTIFY=0` | subprocess 不调用 |
| B17 | 失败不阻断 | mock subprocess 抛 TimeoutExpired | claim 正常返回；stderr 有 `notify failed` |
| B18 | 不阻塞 claim | 断言通知在 claim 返回后触发（事务已提交） | claim 耗时不含通知耗时 |

### 3.3 备选

- 同步通知——阻塞 claim——不采用。
- 布尔去重——回滚再放行丢通知——不采用。
- 邮件/webhook——外部依赖，违背零成本——不采用。

---

## 4. 验收编号汇总（并入 addendum）

| ID | 归属 | 摘要 |
|---|---|---|
| A28–A30 | §1 | 消息模型全量对齐 |
| A31–A34 | §2 | archived 定时任务 |
| B13–B18 | §3 | L3 通知 |

执行席自跑器落 `gates/g5_runtime.py` 或并入 `g4`/新 `g6`，按现有分门习惯自定。

---

## 5. W-004 解锁前置（等库主令，不含 W-004 具体范围）

| 前置 | 状态 |
|---|---|
| G0–G4 全 PASS | 待执行席重跑确认 |
| `POST /v0/gate/report` 回写 release=true | 待 owner 执行 |
| C-009 三项判据入库（本文） | 本文落盘即就绪 |
| W-002 白名单（verdict/decision/artifacts）已放行 | 待执行席通报 |
| W-003（mcp.json 双平台注册 + 连接器信任 + B1/B2/B9/B10）已完成 | 待执行席通报 |

**W-004 范围与白名单由库主下达后再定**，本文不预设。本文只保证：三项判据不再阻塞任何后续 W 项。
