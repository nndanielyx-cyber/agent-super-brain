# C-007 验收追加（A11–A26 / B9–B12 / C5–C6）
## A. 中枢/协议追加
| ID | 检查 | 期望 |
|---|---|---|
| A11 | 并发领取唯一性 | 双连接并发 claim，恰一方 200，无重复 claim 消息 |
| A12 | reopen 分段 | rejected→reopen→再走一轮，cycle=2，`?cycle=2` 只返回新段，旧证据可读 |
| A13 | submit 幂等 | 同 Idempotency-Key 两次返回同一 message_id，messages 仅 1 条 |
| A14 | register 提权防护 | executor 调 register → 403；body role → 422 ROLE_NOT_CLIENT_SETTABLE |
| A15 | 监听面 | 仅 127.0.0.1:8787 |
| A16 | 单写者 | `--workers 1`；50 次并发 claim 无未捕获 SQLITE_BUSY |
| A17 | 隔离与赋权 | 未 assign 读消息 403；assign 后 200 |
| A18 | key 轮换/吊销 | rotate 后旧 key 按 c002 §2.4 处理；revoke 后 401 |
| A19 | client_msg_id 幂等 | 重复返回同一 message_id |
| A20 | review.request 禁止手工发 | 客户端发 → 422 FORBIDDEN_TYPE |
| A21 | status 转移 | pending→acked；sender ack → 403 |
| A22 | 证据分级 | 纯 content_ref → verified=false；inline 校验失败 422 |
| **A23** | 绕过预检直调 queue | gate=false → 409 GATE_LOCKED |
| **A24-a** | grant-role 原子性 | 事务失败 → 旧 key 200 + role 未变 |
| **A24-b** | roleless 零权限 | register 后调 /tasks → 403 ROLE_NOT_GRANTED |
| **A24-c** | grace 限 owner | owner 自旋 5min 内旧 key 200、5min 后 401；architect rotate 旧 key 立即 401 |
| **A25** | status 收敛 + auto_ack | auto_ack=false 两次同集；auto_ack=true 第二次空 |
| **A26** | artifact 归属 | 引用他人 artifact → 422 ARTIFACT_NOT_OWNED |
## B. MCP 追加
| ID | 检查 | 期望 |
|---|---|---|
| B9 | 非 ASCII 往返（Win 重点，不许 SKIP） | claim→submit→pull 中文无损，无 UnicodeDecodeError |
| B10 | stdout 纯净 | 仅 JSON-RPC 帧，无日志 |
| B11 | 宕机不丢成果 | submit 断网 → PENDING_FLUSH + outbox 文件；恢复后重放成功，服务端仅 1 条 |
| **B12** | stdio 帧层 UTF-8 | 子进程拉起 mcp_server，stdin 中文 JSON-RPC → stdout 原始字节 UTF-8 无损且 json.loads 成功 |
## C. 边界追加
| ID | 检查 | 期望 |
|---|---|---|
| C5 | 凭证不落库明文 | DB 仅 key_hash/key_prefix |
| C6 | 凭证不进 Git | `git grep -E "bh_(own\|exec\|arch)_"` 无命中（排除 .env.example） |

## W-006 业务端点追加（大哥 2026-12-08 22:41 裁定范围）

| ID | 检查 | 期望 |
|---|---|---|
| A27 | `GET /v0/tasks` 过滤分页 | `status`/`assignee`/`correlation_id` 组合过滤正确；`cursor` 稳定不重不漏；`limit` 1–200，超限 422 |
| A28 | 角色隔离 | executor 仅见本人（assignee 或 claimed_by）；他人任务不可见；executor 调 `/v0/stats/tasks` → 403 |
| A29 | 聚合一致 | `/v0/stats/tasks` 的 `by_status`/`by_agent` 与逐条查询实数相等；空状态返回 0 值 |
| A30 | 批量原子 | `POST /v0/tasks/batch` ≤50 条单事务；批内重复/已存在 id 任一条非法 → 422 全回滚；同幂等键重放返回同一批 id |

## W-007 协同闭环追加（主架构师 2026-12-08 22:58 指令，大哥 23:00 裁定按新编号施工）

> 定位：从「能领能交」到「能审能裁能归档」。27 端点白名单不变；本包零新增路由（bh 为独立 CLI）。

| ID | 检查 | 期望 |
|---|---|---|
| A35 | verdict 可覆盖 | 同 task 同 cycle 多次 POST，`tasks.latest_verdict_id` 指向最新；review.verdict 消息追加不删；最新 PASS 使状态回 review |
| A36 | decision 不可逆 | 同 cycle 已有 owner.decision 后再 decision → 409 INVALID_TRANSITION |
| A37 | reopen 改判 | 唯一改判路径 owner.reopen → cycle+1，旧 cycle 的 decision 消息仍可查 |
| A38 | artifact 去重 | 同 sha256 复用同 artifact id，磁盘仅一份；第二上传 `deduplicated=true` |
| A39 | artifact 上限 | `BRAINHUB_ARTIFACTS_MAX_MB`（默认 50）超限 → 413 ARTIFACT_TOO_LARGE |
| A40 | artifact 越权 | executor 读他人 artifact → 403 ARTIFACT_NOT_OWNED；owner/architect 可读 |
| A41 | artifact 持久 | done 后 artifact 仍可读（归档只动 messages，不动 artifacts） |
| A42 | review 超时 | `BRAINHUB_REVIEW_TIMEOUT_HOURS`（默认 72）；超时写 system.event(review.timeout) 给 architect+owner，状态不变；幂等键防重复 |
| A43 | artifact 只读语义（delta2.1） | executor 对自己已上传 artifact 尝试改/删 → 405 或 403；owner 显式删除 → 200 + `system.event artifact.deleted` |
| A44 | artifact 不可覆盖（delta2.1） | 同 id 不同 sha256 上传 → 409 或拒绝，旧 artifact 不变；同 sha256 去重键 `(task_id, produced_by, sha256)`，跨 task 不去重 |
| A45 | gate 全局只读（delta2.1 方案 A） | 未授予角色 `GET /v0/gate` → 200；`POST /v0/gate/report` → 403；未授予角色对 gate 的非 GET → 403 |
| A46 | debate 轮次串联（c010） | 三 move 可发；thesis 无 parent；antithesis/synthesis 缺合法 parent（同任务、辩论类）→ 422 |
| A47 | debate 不同 AI 交锋（c010） | antithesis 发送方与被引用方同 agent → 422 |
| A48 | debate 角色约束（c010） | executor 发 synthesis / owner 发 thesis·antithesis → 403 |
| A49 | debate 不改状态机（c010） | 各 move 前后 task.state 一致；辩论消息与 verdict 在 timeline 共存可见 |
| A50 | debate 幂等（c010） | 同 sender+client_msg_id 重放 → duplicate=true、message_id 相同、消息数不增 |
| A51 | cognition 双风格可发（c011） | logic / creative 两类消息可发，cognitive 画像随消息落库可查 |
| A52 | cognition 融合引用（c011） | fusion 须同时引 1 条 logic + 1 条 creative 且不同 agent；缺一/同类/同 agent → 422 |
| A53 | cognition 角色约束（c011） | executor 发 fusion / owner 发 logic·creative → 403 |
| A54 | cognition 不改状态机（c011） | 各 move 前后 task.state 一致；与 debate/verdict 在 timeline 共存可见 |
| A55 | cognition 零推理（c011） | 端点体内无模型调用、无外部出站（mock 断言）；幂等复用底座（同 sender+client_msg_id → duplicate=true） |
| A56 | chat 发言落库（c013） | chat.utterance 三类角色可发；14 字段齐全、payload.text 落库、correlation_id=`room:<channel>`；client_msg_id 重放 duplicate=true |
| A57 | chat SSE 实时性（c013） | 一方 /chat/say 发言后，另一方 /chat/stream 在 ≤2s 内收到（基于 SSE 事件流真实推送，非轮询） |
| A58 | presence 在线判定（c013） | /presence/beat 后对应用色在线可见；TTL(30s) 过期自动离线；多角色可同时在线 |
| A59 | chat 隔离性（c013） | chat 消息不改 task.state、不派生 review/verdict；G0–G11 无回归 |
| A60 | chat 零推理（c013） | chat/presence 端点体内无模型调用、无外部出站（mock 断言） |
| B19 | bh review | `bh review <id>` 输出含 result + evidence 等级（verified/unverified） |
| B20 | bh 回执 | `bh verdict --pass` / `bh decision --approve` 均回显 message_id |

自跑器：`gates/g8_w007.py`（G8，退出码 0=PASS）。入口：`run.sh bh ...` / `run.ps1 bh ...`。
