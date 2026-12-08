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
