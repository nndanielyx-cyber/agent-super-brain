# 中枢 REST API 面 v0（合并版：含 delta2 增量）

> Base：`http://127.0.0.1:8787`（`BRAINHUB_BASE_URL`）
> 鉴权：`X-Agent-Key`
> 存储：SQLite（`~/.brainhub/brainhub.db`，`BRAINHUB_DB` 可覆盖）
> 启动：`uvicorn --workers 1`（单写者约束）

## 1. 设计理由

最小 REST 面覆盖注册 / 授角色 / 领取 / 交结果 / 拉消息 / 门禁 / 终裁，全部同步可测。

## 2. 路由清单（15 端点 = W-001 白名单，delta2 §4.1）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/healthz` | 无 | 存活 |
| GET | `/v0/meta` | 无 | 版本、能力、时间 |
| POST | `/v0/agents/register` | owner | 注册 agent（roleless，零权限） |
| POST | `/v0/agents/{id}/grant-role` | owner | 授角色（同事务换 key） |
| POST | `/v0/agents/{id}/rotate` | owner | 换 key（宽限规则见 c002 §2.4） |
| GET | `/v0/gate` | 无 | 门禁状态位（只读） |
| POST | `/v0/gate/report` | owner | 回写门禁（BEGIN IMMEDIATE） |
| POST | `/v0/tasks` | architect/owner | 建任务（draft） |
| POST | `/v0/tasks/{id}/assign` | architect/owner | draft→assigned |
| GET | `/v0/tasks/{id}` | 按角色 | 详情 + 时间线 |
| POST | `/v0/tasks/{id}/result` | executor 本人 | running→review + 证据 + 派生 review.request |
| **POST** | `/v0/queue/next?agent_id=` | executor | **原子领取**（delta2 修正：POST，非 GET） |
| POST | `/v0/messages` | 按角色 | 发消息（client_msg_id 幂等） |
| GET | `/v0/messages` | 按角色 | 拉消息（auto_ack） |
| POST | `/v0/messages/{id}/ack` | recipient | 确认 |

**W-002 起解锁（delta2 §4.2，W-001 不做）**：`POST /tasks/{id}/verdict`、`POST /tasks/{id}/decision`、`POST /artifacts`、`GET /artifacts/{id}`、`DELETE /tasks/{id}`、`GET /v0/agents`、`GET /v0/agents/{id}`、`POST /agents/{id}/revoke`。

**W-006 业务端点（大哥 22:41 裁定，A27–A30）**：

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/v0/tasks?status=&assignee=&correlation_id=&cursor=&limit=` | architect/owner 全量；executor 仅本人（assignee 或 claimed_by） | 稳定游标分页（id 升序，多取一条判下一页）；`correlation_id` ≡ task_id；`limit` 1–200 |
| GET | `/v0/stats/tasks` | architect/owner | `total` / `by_status`（全状态零值补齐）/ `by_agent` / `avg_cycle_seconds`（done 任务创建→完成均值，空值 null）；executor 403 |
| POST | `/v0/tasks/batch` | architect/owner | body `{tasks:[{id,title}], idempotency_key}`；1–50 条 `BEGIN IMMEDIATE` 单事务；批内重复 id / 已存在 id / 超量 → 422 全回滚；同幂等键重放返回同一批 id，`replayed=true` |
| POST | `/v0/tasks/{id}/debate` | architect/executor/owner | 辩证辩论（c010）：body `{move, content, parent_message_id?, client_msg_id}`；三 move=thesis/antithesis/synthesis；不改 task 状态机、不调模型；详见 `docs/c010-debate-protocol-v0.md` |
| POST | `/v0/tasks/{id}/cognition` | architect/executor/owner | 认知分工（c011）：body `{move, content, cognitive:{style,temperature_declared,prompt_stance}, refs?, client_msg_id}`；三 move=logic/creative/fusion；fusion 须引 1 logic+1 creative 且不同 agent；温度仅审计不校验；不改状态机、不调模型；详见 `docs/c011-cognitive-division-v0.md` |
| POST | `/v0/chat/say` | architect/executor/owner | 同窗发言（c013）：body `{text, channel?, client_msg_id}`；落 chat.utterance，correlation_id=`room:<channel>`，不改状态机；详见 `docs/c013-cowindow-v0.md` |
| GET | `/v0/chat/stream` | architect/executor/owner | SSE 实时推送（c013）：`?channel=main`；text/event-stream，发言后 ≤2s 推送 |
| GET | `/v0/chat/history` | architect/executor/owner | 拉历史发言（c013）：`?channel=main&limit=100` |
| POST | `/v0/presence/beat` | architect/executor/owner | 在线心跳（c013）：TTL 30s；刷新 last_seen_at |
| GET | `/v0/presence` | architect/executor/owner | 查在线角色（c013）：`?channel=main`；返回 30s 内有心跳的 agent 列表 |

## 3. 关键实现规范

### 3.1 `/v0/queue/next` 原子事务（delta2 §1.1）

```python
conn.execute("BEGIN IMMEDIATE")
# 裸 SQL 读 gate，禁用 ORM 会话缓存
row = conn.execute("SELECT release FROM gate_state WHERE id=1").fetchall()
if not row or row[0]["release"] != 1:
    conn.execute("ROLLBACK"); return 409 GATE_LOCKED

row = conn.execute(
    "SELECT id FROM tasks WHERE state='assigned' AND assignee=? "
    "ORDER BY created_at, id LIMIT 1", (agent_id,)).fetchall()
if not row:
    conn.execute("ROLLBACK"); return 204

cur = conn.execute(
    "UPDATE tasks SET state='running', updated_at=? "
    "WHERE id=? AND state='assigned' AND assignee=? RETURNING id",
    (now_iso(), row[0]["id"], agent_id)).fetchall()
if not cur:
    conn.execute("ROLLBACK"); return 409 INVALID_TRANSITION

conn.execute("INSERT INTO messages(... task.claimed ...)")
conn.execute("COMMIT")
```

- **踩坑固化（W-001 通报）**：所有 SELECT 一律 `fetchall()` 耗尽游标（`fetchone()` 半途会滞留读事务，WAL 旧快照）；用 `UPDATE…RETURNING` 原子返回已领任务，禁止事后 SELECT。
- 客户端预检 `/v0/gate` 仅为优化，**不是防线**；不查直调也会被 409 拒。

### 3.2 `/v0/gate/report`（owner-only）

```python
conn.execute("BEGIN IMMEDIATE")
conn.execute("UPDATE gate_state SET G1=?,G2=?,G3=?,G4=?,G5=?,release=?,release_at=? WHERE id=1", ...)
if release_flipped_false_to_true:
    conn.execute("INSERT INTO messages(... system.event gate.opened ...)")
conn.execute("COMMIT")
```

`gate_state` 单行表（`id=1`），`release = (G1..G4 全 pass)` 服务端计算。

### 3.3 grant-role 同事务

见 c002 §2.2：UPDATE role + 旧 key revoked + 新 key 写入 + `system.event` 必须同一 `BEGIN IMMEDIATE`；失败 `ROLLBACK`，旧 key 仍有效、role 未变。

### 3.4 `/v0/messages` 幂等与 ack

- body 含 `client_msg_id` → `UNIQUE(sender_id, client_msg_id)`；重复返回同一 `message_id`。
- `GET /v0/messages?unread_only=true&auto_ack=false`（默认）：返回 `status='pending'`，**调用方按 id 去重**。
- `auto_ack=true`：同事务批量置 `acked`，第二次为空。
- `POST /v0/messages/{id}/ack`：recipient-only，幂等。

### 3.5 `/v0/tasks/{id}/result`

- body：`{summary, evidence[]}`；evidence 内 `path` 可触发 artifact 上传（W-002 起）。
- artifact 上传（delta2.1 §1）：`POST /v0/artifacts` 由 `produced_by` 本人发起，落库即冻结；同内容同 sha256 去重返回同 id，去重键 `(task_id, produced_by, sha256)`，**跨 task 不去重**（防 produced_by 归属错乱）；不同内容不得覆盖已有 id（同 id 不同 sha256 → 409 或拒绝，A44）。上传后任何角色只读，改/删 → 405/403（A43）；删除仅 owner 显式操作并留 `system.event artifact.deleted`。
- 同事务：`running→review` + 落 `task.result` + 派生 `review.request`（system）。
- 头 `Idempotency-Key: <task_id>:<cycle>:<result_id>` 幂等。

## 4. 请求/响应示例

**register**
```http
POST /v0/agents/register
X-Agent-Key: <owner-key>
{"agent_id":"workbuddy-win","platform":"windows","version":"5.12.3"}
```
```json
200 {"agent_id":"workbuddy-win","role":null,"registered_at":"...Z"}
```
（role=null，零权限，须 grant-role）

**grant-role**
```http
POST /v0/agents/workbuddy-win/grant-role
{"role":"executor"}
```
```json
200 {"agent_id":"workbuddy-win","role":"executor","key":"bh_exec_...","key_prefix":"bh_exec_ab12"}
```

**queue/next（POST）**
```http
POST /v0/queue/next?agent_id=workbuddy-win
X-Agent-Key: <exec-key>
```
```json
200 {"task":{"id":"t-abc","state":"running","spec":{...}},"message_id":"m-claim-1"}
204 // 无任务
409 {"error":{"code":"GATE_LOCKED"}}
409 {"error":{"code":"INVALID_TRANSITION"}}
```

**gate**
```http
GET /v0/gate
```
```json
200 {"gates":{"G1":"pass","G2":"pass","G3":"pass","G4":"pass","G5":"pending"},
     "release":true,"release_at":"...Z","blocked_reason":null}
```

**错误统一**
```json
{"error":{"code":"...","message":"...","current_state":"..."}}
```
状态码：400 / 401 / 403 / 404 / 409 / 413 / 422。

## 5. SQLite 表

- `agents(agent_id PK, role, platform, version, key_hash UNIQUE, key_prefix, grace_until, revoked_at, last_seen_at, created_at)`
- `tasks(id PK, title, spec_json, state, assignee, created_by, cycle, created_at, updated_at)`
- `messages(id PK, correlation_id, cycle, sender_role, sender_id, recipient_role, recipient_id, type, client_msg_id, refs_json, payload_json, status, acked_at, created_at)`；`UNIQUE(sender_id, client_msg_id)`；`UNIQUE(task_id, cycle)` on review.request via refs
- `evidence(id PK, message_id FK, kind, label, content_ref, inline, hash, verified, verification, produced_by, produced_at)`
- `artifacts(id PK, sha256, path, size, produced_by, created_at)`
- `gate_state(id PK=1, G1..G5, release, release_at)`
- `idempotency(key PK, message_id, created_at)`

PRAGMA：`journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, `synchronous=NORMAL`。

## 6. 平台无关性

仅监听 `127.0.0.1` TCP；无 Unix socket；`BRAINHUB_DB` 用 `Path.home()`；启动脚本 `.sh` / `.ps1` 等价。
