# C-002 身份权限 v0（合并版：含 delta2 增量）

## 1. 设计理由

最小三角色 + 资源级读写矩阵，角色只能由 owner 授予，杜绝提权。

## 2. 角色与凭证

| 角色 | role 值 | agent_id 示例 |
|---|---|---|
| 架构端 | `architect` | `architect-deepseek` |
| 执行端 | `executor` | `workbuddy-mac` / `workbuddy-win` |
| 库主 | `owner` | `owner` |
| 系统 | `system` | `brainhub-core` |

- 静态本地 API Key（`X-Agent-Key`），`.env` 注入，不入库、不进 Git。
- 角色**不可由请求体设置**：body 带 `role` → `422 ROLE_NOT_CLIENT_SETTABLE`。
- 所有请求的 `sender.role` 由 `X-Agent-Key` 反查得出，服务端覆盖 payload 中 `sender`。

### 2.1 owner 引导（bootstrap）

- `python -m brainhub init`：生成 `bh_own_<32 hex>`，写 `~/.brainhub/.env`（`Path.home()`，双平台），DB 仅存 `sha256+prefix`；stdout 打印一次。
- `.env` 权限：Mac `chmod 600`；Windows `icacls .env /inheritance:r /grant:r "%USERNAME%:F"`。
- `init` 拒绝覆盖已有 owner key（退出码 2）。
- `brainhub init --reset-owner` 作为 owner 彻底锁死后的兜底（仅本机 CLI）。

### 2.2 角色授予（delta2 §2，**唯一路径**）

- **`POST /v0/agents/{agent_id}/grant-role`**（owner-only）
  - body: `{"role": "architect" | "executor"}`
  - 响应：`{agent_id, role, key: "<新 key 仅此一次>", key_prefix}`
  - **同事务原子（delta2 §2.2）**：UPDATE role + 旧 key revoked + 新 key 写入 + `system.event role.granted` 必须同一 `BEGIN IMMEDIATE`；失败 `ROLLBACK`，旧 key 仍有效、role 未变。
  - 新 key 仅响应体出现一次，禁入日志、禁入库明文。
- role 落库不可改；改角色 = grant-role 新角色（同事务换 key）。
- `init` 只创建 owner；architect / executor 必经 grant-role。

### 2.3 roleless 默认零权限（delta2 §2.3）

- 鉴权中间件：`agent.role IS NULL` 或 role 为空 → 仅放行 `GET /healthz`、`GET /v0/meta`、`GET /v0/gate`；其余一律 `403 ROLE_NOT_GRANTED`（**delta2.1 方案 A**：gate 只读无提权面，排障需要；v3 P1「仅 /healthz」措辞作废）。
- register 成功到 grant-role 之间 = **零权限窗口**，不存在提权窗口。
- `GET /v0/gate` 放行仅限 GET：roleless 对 `/v0/gate` 的 POST/PUT/DELETE 一律 `403 ROLE_NOT_GRANTED`。

### 2.4 rotate 与宽限（delta2 §2.4）

| 调用方 | rotate 行为 |
|---|---|
| owner 自旋（target == 调用者） | 旧 key 宽限 5 分钟（`grace_until` 列），窗口内新旧均有效 |
| owner 为 architect/executor rotate | 旧 key **即时失效** |

### 2.5 存储

`agents` 表：`agent_id PK, role, platform, version, key_hash UNIQUE, key_prefix, grace_until, revoked_at, last_seen_at, created_at`。校验用 `hmac.compare_digest`，日志只打 `key_prefix`。

### 2.6 轮换/吊销（owner-only）

- `POST /v0/agents/{id}/rotate` → 新 key 一次，旧 key 按 2.4 处理。
- `POST /v0/agents/{id}/revoke` → `revoked_at=now`，后续 401 `KEY_REVOKED`。

## 3. 权限矩阵

| 资源 \ 操作 | architect | executor | owner |
|---|---|---|---|
| agents register | ❌ | ❌ | ✅ |
| agents grant-role / rotate / revoke | ❌ | ❌ | ✅ |
| tasks 创建 | ✅ | ❌ | ✅ |
| tasks 读取 | ✅ 全部（只读） | ✅ 仅 assignee=自己 | ✅ 全部 |
| tasks 状态转移 | ⚠️ 仅 review→rejected（建议） | ✅ 仅 assigned→running→review（本人） | ✅ 全部含 done/reopen |
| tasks 删除 | ❌ | ❌ | ✅ |
| messages 发送 | ✅（review.verdict） | ✅（task.claimed / task.result） | ✅ |
| messages 读取 | ✅ 全部 | ✅ 仅 assign 给自己的任务线程（含历史 cycle 只读） | ✅ 全部 |
| artifacts 上传 | ✅ | ✅ 仅随自己 task.result | ✅ |
| artifacts 读取 | ✅ 全部 | ✅ 同 task 同 cycle 只读；跨 cycle 只读 | ✅ 全部 |
| artifacts 改/删 | ❌ | ❌（只读语义，405/403） | ✅ 显式删除 + `system.event artifact.deleted` |
| gate 读取 | ✅ 只读 | ✅ 只读 | ✅ |
| gate 回写（report） | ❌ | ❌ | ✅ |
| config 读写 | ❌ | ❌ | ✅ |

## 4. 鉴权中间件

```python
async def auth(request):
    key = request.headers.get("X-Agent-Key")
    ident = KEYSTORE.lookup(key)          # {role, agent_id} 或 None
    if not ident:
        raise HTTPException(401)
    roleless_allow = (
        request.url.path in ("/healthz", "/v0/meta")
        or (request.method == "GET" and request.url.path == "/v0/gate")
    )
    if ident.role is None and not roleless_allow:
        raise HTTPException(403, "ROLE_NOT_GRANTED")
    request.state.identity = ident

## 5. 纵深防御（delta2.1）

**gate 状态位权限**：`GET /v0/gate` 对所有角色只读（含未授予角色）；`POST /v0/gate/report` 仅 owner。claim 权限受 gate 约束——`release=false` 时任何角色调用 `/v0/queue/next` 一律 `409 GATE_LOCKED`，服务端事务内强制，客户端预检不构成防线（详见 delta2 §1）。
