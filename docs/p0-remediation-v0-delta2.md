# P0 修复补丁 delta2（P0-A / P0-B + 评审席 5 条增补）

> 状态：草案 v0（评审席已确认 NO_NEW_P0，待库主裁定）
> 作者：主架构师（DeepSeek）
> 触发：c008 二轮 NEW_P0（2 条）+ P1（6）+ P2（5）+ 评审席 5 条文档级增补
> 范围：只补 P0-A / P0-B 与增补，不改已闭环的 P0-1/3/4 与 delta1 四项
> 放行路径：delta2 合并 → 重跑 G0–G4 全 PASS → 放行 W-002

---

## 0. 摘要与落地顺序

| ID | 内容 | 来源 | 落点 |
|---|---|---|---|
| P0-A | gate 校验移入 claim 事务（裸 SQL 防 ORM 缓存） | c008 二轮 | §1 |
| P0-B | grant-role 独立端点 + 同事务原子 + roleless 零权限 + grace 仅 owner | c008 二轮 + 增补 1/2/3 | §2 |
| S-1 | status 枚举收敛为 pending→acked→archived | 增补 5 | §3 |
| S-2 | W-001 白名单收窄为「G1–G4 所需最小端点集」 | 增补 4 | §4 |
| S-3 | 措辞统一：claim 只转移状态，赋权在 assign | 增补 P2 补笔 | §5 |
| P1-1~6 | rotate 宽限限 owner / 删 delivered / 唯一约束 / artifact 归属 / 禁 skip / stdio 帧层 | c008 二轮 | §6 |
| P2-1~5 | correlation_id / 跨 cycle 证据 / inline 自证 / review.request 唯一 / 编号映射 + L3 异步 | c008 二轮 + 增补 P2 | §7 |

落地顺序：P0-A → P0-B（含 3 增补）→ S-1 → S-2 → S-3 → P1 → P2。

---

## 1. P0-A · gate 校验移入 claim 事务

**理由一行**：客户端预检不承担防线，gate 必须与状态变更在同一写事务内裁决。

### 1.1 事务实现（替换 `api-surface-v0.md` §2.6 与 `workbuddy-go-signal.md` §2.2）

```python
conn.execute("BEGIN IMMEDIATE")
# 裸 SQL 读，不走 ORM 会话缓存，杜绝陈旧 release
row = conn.execute("SELECT release FROM gate_state WHERE id=1").fetchone()
if row is None or row["release"] != 1:
    conn.execute("ROLLBACK")
    return Response(409, {"error": {"code": "GATE_LOCKED"}})

row = conn.execute(
    "SELECT id FROM tasks WHERE state='assigned' AND assignee=? "
    "ORDER BY created_at, id LIMIT 1", (agent_id,)).fetchone()
if row is None:
    conn.execute("ROLLBACK")
    return Response(204)

cur = conn.execute(
    "UPDATE tasks SET state='running', updated_at=? "
    "WHERE id=? AND state='assigned' AND assignee=?",
    (now_iso(), row["id"], agent_id))
if cur.rowcount != 1:
    conn.execute("ROLLBACK")
    return Response(409, {"error": {"code": "INVALID_TRANSITION"}})

conn.execute("INSERT INTO messages(... claim ...)")
conn.execute("COMMIT")
```

### 1.2 `/v0/gate/report` 同样串行化

```python
conn.execute("BEGIN IMMEDIATE")
conn.execute("UPDATE gate_state SET G1=?, G2=?, G3=?, G4=?, G5=?, "
             "release=?, release_at=? WHERE id=1", (...))
if release_flipped_false_to_true:
    conn.execute("INSERT INTO messages(... system.event gate.opened ...)")
conn.execute("COMMIT")
```

- `gate_state` 单行表（`id=1`），`release` 服务端计算，不接受客户端写。
- report 与 claim 均 `BEGIN IMMEDIATE`，SQLite 单写者天然串行，TOCTOU 消除。

### 1.3 客户端预检定位

- `brainhub_claim_task` 先 GET `/v0/gate` 只为「提前短路、减少无谓往返」，**不是防线**；不查直调 `/queue/next` 也会被服务端 409 拒。
- 新增验收 **A23**：gate=false 时绕过客户端直调 `/v0/queue/next` → `409 GATE_LOCKED`。

### 1.4 残留 P2 处置（评审席指出）

- 明确：事务内读 `gate_state` 用**裸 SQL**，禁用 ORM 会话缓存（SQLAlchemy 用 `session.execute(text(...))` 且 `expire_all()`，或直接用 `sqlite3.Connection`）。
- 代码注释写明「此读必须在 BEGIN IMMEDIATE 内，禁止换 ORM 懒加载」。

---

## 2. P0-B · 角色授予路径（含 3 条增补）

**理由一行**：role 只能由 owner 通过独立端点授予，且授予与换 key 必须同事务，否则会出现「旧 key 带新角色」的提权窗口。

### 2.1 端点定义

```
POST /v0/agents/{agent_id}/grant-role   (owner-only)
body: { "role": "architect" | "executor" }
响应: { "agent_id": "...", "role": "...", "key": "<新 key，仅此一次>", "key_prefix": "..." }
```

### 2.2 同事务原子（增补 1）

```python
conn.execute("BEGIN IMMEDIATE")
conn.execute("UPDATE agents SET role=?, key_hash=?, key_prefix=?, "
             "revoked_at=NULL WHERE agent_id=?", (role, new_hash, new_prefix, aid))
conn.execute("UPDATE agents SET revoked_at=? WHERE agent_id=? AND key_hash=?",
             (now_iso(), aid, old_hash))
conn.execute("INSERT INTO messages(... system.event role.granted ...)")
conn.execute("COMMIT")
```

- 部分成功不允许：角色变更、旧 key 失效、新 key 写入必须同一事务；任一步失败 `ROLLBACK`，**旧 key 仍有效且 role 未变**。
- 新 key **仅在响应体出现一次**，禁入日志、禁入库明文（只存 hash + prefix）。
- 新增验收 **A24-a**：模拟事务中途失败（注入异常）→ 旧 key 仍 200，role 未变。

### 2.3 roleless 默认零权限（增补 2）

- 鉴权中间件：`identity.role` 为空或 `agent.role IS NULL` → 仅放行 `GET /healthz`、`GET /v0/meta`；其余端点一律 `403 ROLE_NOT_GRANTED`。
- register 成功到 grant-role 之间 = **零权限窗口**，不存在「授予窗口=提权窗口」。
- 新增验收 **A24-b**：register 后立即调 `/v0/tasks` → `403 ROLE_NOT_GRANTED`。

### 2.4 grace 仅限 owner 自旋（增补 3）

| 调用方 | rotate 行为 |
|---|---|
| owner 自旋（`target == 调用者`） | 旧 key 宽限 5 分钟（`grace_until` 列），窗口内新旧均有效 |
| owner 为 architect/executor rotate | 旧 key **即时失效**，无宽限 |

- 理由：A24「旧 key 401」只测非 owner 路径；owner 自旋加宽限是为避免自锁。
- `brainhub init --reset-owner` 作为 owner 彻底锁死后的兜底（仅本机 CLI）。
- 新增验收 **A24-c**：owner 自旋 rotate 后 5 分钟内旧 key 200，5 分钟后 401；architect rotate 后旧 key 立即 401。

### 2.5 备选方案

- **备选 A**：register body 带 role（owner-only 字段）——与「body role 一律 422」冲突，语义混乱——不采用。
- **备选 B**：role 存配置不落库——无法审计与原子换 key——不采用。

---

## 3. S-1 · status 枚举收敛（增补 5）

**理由一行**：`delivered` 与 `acked` 无可观察差异，保留只会让 `unread_only` 语义含混。

### 3.1 枚举（替换 delta1 §1.1）

| 值 | 含义 | 唯一转移方 |
|---|---|---|
| `pending` | 落库未确认 | 服务端（落库即置） |
| `acked` | recipient 显式确认 | recipient（`POST /messages/{id}/ack`） |
| `archived` | 保留期后归档 | 服务端定时任务 |

```
pending ──recipient ack──▶ acked ──保留期──▶ archived
```

- **删除 `delivered`**；pull 不改变状态。
- `unread_only=true` 语义 = `status='pending'`。
- ack 幂等：已 acked 返回 200 与首次 `acked_at`。

### 3.2 永久重投的处置（增补 5 后半）

- `GET /v0/messages` 增参数 `auto_ack: bool = false`：
  - `auto_ack=false`（默认）：调用方**必须按 message.id 去重**，工具 description 与文档写明。
  - `auto_ack=true`：中枢在同一事务内对返回集批量置 `acked`，适合「拉一次即处理完」的场景。
- MCP `brainhub_pull_messages` 增加 `auto_ack` 参数，默认 `false`；文档明确「默认需按 id 去重」。
- 新增验收 **A25**：连续两次 `unread_only=true&auto_ack=false` 返回同一集合；`auto_ack=true` 后第二次为空。

---

## 4. S-2 · W-001 白名单收窄为端点级（增补 4）

**理由一行**：文件级白名单等于允许写完整个中枢；必须改为「G1–G4 所需最小端点集」，超集即越界。

### 4.1 W-001 允许实现的端点（精确清单，超集即越界）

| 端点 | 用途 | 对应门禁/用例 |
|---|---|---|
| `GET /healthz` | 存活 | A1 |
| `GET /v0/meta` | 版本 | — |
| `POST /v0/agents/register` | owner-only 注册 | G1 |
| `POST /v0/agents/{id}/grant-role` | owner-only 授角色 | G1/A24 |
| `POST /v0/agents/{id}/rotate` | owner-only 换 key | A24 |
| `GET /v0/gate` | 门禁状态位 | gate signal |
| `POST /v0/gate/report` | owner 回写门禁 | gate signal |
| `POST /v0/tasks` | 建任务 | A4/A23 |
| `POST /v0/tasks/{id}/assign` | 派发 | A4/A23 |
| `GET /v0/tasks/{id}` | 详情（A12/A20 断言用） | A12 |
| `POST /v0/tasks/{id}/result` | 提交结果（A13 幂等） | A13 |
| `POST /v0/queue/next` | 原子领取 | G3/A23 |
| `POST /v0/messages` | 发消息（client_msg_id 幂等） | G2/A19 |
| `GET /v0/messages` | 拉消息（auto_ack） | G2/A25 |
| `POST /v0/messages/{id}/ack` | 确认 | A21 |

### 4.2 W-001 明确不做（超集即越界，需 W-002+ 才解锁）

- `POST /v0/tasks/{id}/verdict`、`POST /v0/tasks/{id}/decision`（业务状态机后半段）
- `POST /v0/artifacts`、`GET /v0/artifacts/{id}`（证据上传）
- `DELETE /v0/tasks/{id}`
- 任何模型推理、任何外部出站
- `mcp_server.py` 的 `brainhub_submit_result` / `brainhub_pull_messages` 的完整实现（仅留 stub 供 G4 帧层测试）

### 4.3 越界判定

- Codex 复跑时检查 `git diff main..W-001` 的路由注册：出现 §4.2 任一端点 → W-001 判 FAIL，打回。
- 白名单写入 `gate-checklist-g1-g5.md` 作为 G0 前置检查（新增 G0：路由白名单）。

---

## 5. S-3 · 措辞统一（增补 P2 补笔）

全文替换以下措辞：

| 旧措辞 | 新措辞 |
|---|---|
| 「claim 即赋权」 | 「**claim 只转移状态；赋权在 assign**」 |
| 「executor 领取后获得读权限」 | 「executor 在任务 assign 给自己后可读该任务消息」 |

- 影响文档：`c003` §4、`p0-remediation-v0.md` §2.3、`workbuddy-go-signal.md` §2.2、`api-surface-v0.md` §2.6。
- 逻辑不变：读权限由 `assignee` 派生，claim 是状态转移（assigned→running），赋权发生在 assign。

---

## 6. P1 处置（6 条）

| # | 问题 | delta2 方案 | 验收 |
|---|---|---|---|
| P1-1 | owner key 自旋转死锁 | rotate 宽限 5 分钟（仅 owner 自旋，见 §2.4）+ `init --reset-owner` 兜底 | A24-c |
| P1-2 | delivered 丢消息 | 删除 delivered（见 §3），pull 不置状态，仅 ack 落 | A25 |
| P1-3 | client_msg_id 唯一约束 | `UNIQUE(sender_id, client_msg_id)`（非全局） | G2 补断言 |
| P1-4 | 跨 agent artifact 引用 | evidence 引用 artifact 时校验：`artifact.produced_by == sender_id` 或 sender 对同 task 有读权限；不符 422 `ARTIFACT_NOT_OWNED` | A26 |
| P1-5 | conftest skip 掩盖 FAIL | G1–G4 禁用 `pytest.skip`，只有 PASS/FAIL；SKIP 仅限 B8 平台项且附 issue 链接 | gate-checklist 修订 |
| P1-6 | G4 未覆盖 stdio 帧层 | 子进程拉起 `mcp_server.py`，stdin 发含中文 JSON-RPC → 读 stdout **原始字节** → 断言 UTF-8 无损且帧完整（`json.loads` 成功） | B12（新增） |

---

## 7. P2 处置（5 条）

| # | 问题 | delta2 方案 |
|---|---|---|
| P2-1 | correlation_id ≡ task_id 冗余 | 文档写明：`correlation_id` 是线程键（= task_id），`refs.task_id` 是消息归属；两者并存，用途不同，不冗余 |
| P2-2 | 跨 cycle 证据可见性 | **主语写明**：**artifact 对同 task 同 cycle 的 assignee 只读**（上传后不可改，保审计完整性）；跨 cycle 历史证据对新 assignee **只读可读**（利排障）。可写仅限上传时点（delta2.1 §1 修正，原文「可读写」作废） |
| P2-3 | inline 自证 | 协议明示：`verification=inline` 为 self-attested，`verified=true` 仅表示 hash 一致，不表示内容真实；库主视图标「自证」 |
| P2-4 | review.request 派生唯一性 | `UNIQUE(task_id, cycle)`，防重放 |
| P2-5 | W-001 白名单 + 编号映射 + L3 异步 | 白名单见 §4；A/B/C 编号 ↔ 文档章节映射表入 `gate-checklist`；L3 通知 `asyncio.create_task`、超时 ≤2s、**不进 claim 事务路径** |

---

## 8. 验收新增用例（并入 `c007-acceptance-addendum.md`）

| ID | 检查 | 期望 |
|---|---|---|
| A23 | 绕过客户端预检直调 queue | gate=false → 409 GATE_LOCKED |
| A24-a | grant-role 原子性 | 事务失败 → 旧 key 200 + role 未变 |
| A24-b | roleless 零权限 | register 后调 /tasks → 403 ROLE_NOT_GRANTED |
| A24-c | grace 限 owner | owner 自旋 5min 内旧 key 200、5min 后 401；architect rotate 旧 key 立即 401 |
| A25 | status 收敛 + auto_ack | auto_ack=false 两次同集；auto_ack=true 第二次空 |
| A26 | artifact 归属 | 引用他人 artifact → 422 ARTIFACT_NOT_OWNED |
| B12 | stdio 帧层 UTF-8 | 子进程字节级 roundtrip 无损 |
| G0 | 路由白名单 | W-001 diff 不含 §4.2 端点 |

---

## 9. 对既有文档的增量变更

| 文档 | 变更 |
|---|---|
| `api-surface-v0.md` §2.6 | 替换为本文 §1.1（裸 SQL + BEGIN IMMEDIATE） |
| `api-surface-v0.md` §2.2 | 增 `grant-role`、`rotate`；register 后 roleless 零权限 |
| `api-surface-v0.md` §2.4 | `/messages` 增 `auto_ack`；status 收敛为 pending/acked/archived |
| `p0-remediation-v0-delta1.md` §1.1 | status 枚举删 delivered |
| `p0-remediation-v0.md` §1.2 | rotate 宽限仅 owner 自旋 |
| `p0-remediation-v0.md` §2.3 | 措辞改「claim 只转移状态，赋权在 assign」 |
| `c003-message-protocol.md` §2 | status 枚举收敛；`correlation_id` 与 `refs.task_id` 关系写明 |
| `c003-message-protocol.md` §2.3 | inline 明示 self-attested |
| `workbuddy-go-signal.md` §2.2 | claim 先查后领 = 优化，防线在服务端 |
| `workbuddy-mcp-tools-v0.md` §3.3 | 增 `auto_ack` 参数 |
| `gate-checklist-g1-g5.md` | 增 G0 白名单 + A23–A26 + B12 + 编号映射表 |
| `workbuddy-startup-plan.md` §6 | W-001 白名单改端点级（引用本文 §4.1） |
| **delta2.1** §1/§2/§4 | P2-2 只读措辞修正；c002 gate 权限声明补写；A43–A45；新增 `p0-remediation-v0-delta2.1.md` |

---

## 10. 待裁定项（不阻塞合并）

原 9 项不变。新增 2 项（**2026-12-08 已裁定采纳，见 W-001 通报**）：

10. owner 自旋 rotate 宽限期 5 分钟——**已采纳**（仅 owner 自旋生效，非 owner rotate 即时失效，与 A24-c 一致；备选「0 分钟 + init --reset-owner 兜底」不采用）。
11. `auto_ack` 默认值 `false`——**已采纳**（调用方按 id 去重，工具 description 写明；`auto_ack=true` 作为可选加速）。

---

## 11. 放行路径（delta2 合并后）

```
delta2 合并
  → Codex 重跑 G0–G4（含 A23/A24/A25/A26/B12）
  → 全 PASS
  → owner POST /v0/gate/report {G1..G4:"pass"}
  → release=true + system.event
  → 放行 W-002（MCP 完整实现 + submit/pull + artifacts）
  → W-003 起按序解锁
```

**W-001 不受 delta2 阻塞**：W-001 按 §4.1 端点级白名单现在可派；delta2 与 W-001 并行，合并后重跑门禁。

---

## 12. 平台无关性声明

本补丁全部为协议与 SQL 语义，不依赖 Unix socket、fork、信号；`gate_state`、`grace_until` 用 SQLite 标准列；时间用 ISO8601 UTC；路径经 `pathlib`。Mac/Windows 行为一致。
