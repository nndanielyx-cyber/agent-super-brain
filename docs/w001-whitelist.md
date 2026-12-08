# W-001 白名单文件清单（门禁骨架，2026-12-08 修订 v2）

- 依据 v1：c008-review-verdict-v3 第三轮复核 P1-4「W-001 白名单收窄为 G1–G4 所需最小端点集，app.py/db.py 整文件白名单=范围失控」+ P2-5「W-001 需白名单文件清单限定可动的 hub 代码范围」。
- 依据 v2（本修订）：`p0-remediation-v0-delta2.md`（草案 v0）§4 端点级白名单。**库主裁定（2026-12-08）：4 处口径冲突以 delta2 §4.1 为准；其中 `/v0/queue/next` 方法裁定为 POST——delta2 §4.1 所写 GET 为笔误，与其 §1.1 claim 实现（BEGIN IMMEDIATE + UPDATE 状态转移）自洽的是 POST。**
- 效力：W-001 一切代码改动只允许落在本清单内。清单外任何文件的新建/修改/删除 = 范围失控；§二清单外任何端点注册 = 越界（delta2 §4.2），实现评审与 G0 路由白名单门禁应打回。
- 注意：W-001 是新建骨架（仓库尚无 hub 代码），故本清单为「允许创建」清单；合入后升级为「允许修改 + 端点级范围」清单。

## 一、允许创建/修改的文件（W-001 全部范围）

> 脚注（2026-12-08 主架构师裁定）：包标记文件（`__init__.py`，零逻辑）不属于越界判定范围。

| 文件 | 允许内容 | 明确禁止 |
|---|---|---|
| `hub/config.py` | 环境变量读取、路径常量 | 任何网络出站、任何写文件 |
| `hub/db.py` | SQLite 连接（WAL/busy_timeout/foreign_keys）、schema、`BEGIN IMMEDIATE` 事务上下文 | 业务逻辑、HTTP 相关代码 |
| `hub/auth.py` | X-Agent-ID + X-Agent-Key 双头校验、key 哈希（hash + prefix，禁明文）、role 判定、roleless 零权限中间件、错误码枚举 | key 明文落库/落日志 |
| `hub/bootstrap.py` | 首启生成 owner 引导密钥并打印（仅此一次）；`init --reset-owner` 本机兜底 CLI | owner key 入 API/日志/库明文 |
| `hub/app.py` | 仅 §二「端点级白名单」中的端点 | 清单外任何端点（delta2 §4.2）、后台线程、定时任务 |
| `mcp/stdio_server.py` | stdio JSON-RPC 帧层（utf-8 + ensure_ascii）、`brainhub_claim_task`（即时返回）、`brainhub_pull_messages`（仅 stub，供 G4 帧层测试） | sleep/轮询阻塞、本地状态缓存、submit/pull 完整实现（W-002 解锁） |
| `gates/*.py` | G0–G4 门禁跑器（确定性实跑，PASS/FAIL+退出码，禁 pytest.skip） | 任何 SKIP 分支（B8 平台项除外且须附 issue 链接）、任何「预期失败豁免」 |
| `docs/w001-whitelist.md` | 本清单 | — |
| `ledger/ledger.md` | append-only 台账行 | 修改/删除旧行 |

## 二、app.py 端点级白名单（delta2 §4.1 精确清单，超集即越界）

| 端点 | 方法 | 鉴权 / 约束 | 对应门禁/用例 |
|---|---|---|---|
| `/healthz` | GET | 无（roleless 可达） | A1 |
| `/v0/meta` | GET | roleless 可达（delta2 §2.3 零权限窗口） | — |
| `/v0/agents/register` | POST | owner-only；body role → 422 ROLE_NOT_CLIENT_SETTABLE | G1 |
| `/v0/agents/{id}/grant-role` | POST | owner-only；grant 与新 key 签发同事务，失败整体 ROLLBACK（A24-a）；新 key 仅响应体出现一次 | G1/A24 |
| `/v0/agents/{id}/rotate` | POST | owner-only；grace 仅限 owner 自旋（5 分钟，A24-c），非 owner 即时失效 | A24 |
| `/v0/gate` | GET | 任意有角色 agent | gate signal |
| `/v0/gate/report` | POST | owner 回写；release 服务端计算、不接受客户端写；BEGIN IMMEDIATE 串行（delta2 §1.2） | gate signal |
| `/v0/tasks` | POST | architect | A4/A23 |
| `/v0/tasks/{id}/assign` | POST | architect（赋权发生在 assign，claim 只转移状态） | A4/A23 |
| `/v0/tasks/{id}` | GET | 详情（A12/A20 断言用） | A12 |
| `/v0/tasks/{id}/result` | POST | 提交结果（A13 幂等） | A13 |
| `/v0/queue/next` | POST | executor；BEGIN IMMEDIATE 事务内裸 SQL 读 gate + 单条 UPDATE 状态守卫（禁 ORM 会话缓存） | G3（GATE_LOCKED→409）/A23 |
| `/v0/messages` | POST | 任意有角色 agent；UNIQUE(sender_id, client_msg_id) 幂等 | G2/A19 |
| `/v0/messages` | GET | 按 recipient 过滤，id 游标，auto_ack 默认 false（A25） | G2/A25 |
| `/v0/messages/{id}/ack` | POST | 仅 recipient；pending→acked，幂等返回首次 acked_at | A21 |

- status 枚举收敛为 `pending→acked→archived`（delta2 §3，delivered 删除）；pull 不改变状态。

## 三、A/B/C 编号 → 文档章节映射表（c007 门禁 grep 项）

- 状态：**待补**。PR v2 全套文档（c002 / api-surface-v0 / workbuddy-mcp-tools-v0 / c007 及 delta2 后的 c003）在私有仓 brainhub-collab，Windows 侧无凭据尚未 clone，无法生成映射表。delta2 原文已落盘本目录（`p0-remediation-v0-delta2.md`），可作为 §4/§8 引用锚点。
- 承诺：拿到 PR v2 文档后本节补齐映射表，并把映射表纳入 G2 门禁 grep（判据：grep 命中每条 A/B/C 编号均有章节锚点）。
- 不假装完成：映射表缺位期间 G2 文档 grep 半项如实报 FAIL/SKIP 缺口，不降级为 PASS。

## 四、范围外（W-002 及以后，W-001 不得触碰）

- delta2 §4.2 明确不做：`POST /v0/tasks/{id}/verdict`、`POST /v0/tasks/{id}/decision`（业务状态机后半段）、`POST /v0/artifacts`、`GET /v0/artifacts/{id}`（证据上传）、`DELETE /v0/tasks/{id}`、任何模型推理、任何外部出站、`brainhub_submit_result` / `brainhub_pull_messages` 完整实现。
- 其余 W-002+ 项：spool 防丢重传（G5）、reopen 流程、review.request 派生完整实现、L3 通知。
- 任何对仓库其他文档、CI、发布脚本、superbrain 主仓（M2.1 冻结面）的改动。
- 越界判定（delta2 §4.3）：Codex 复跑检查 `git diff main..W-001` 路由注册，出现上列任一端点 → W-001 判 FAIL 打回；白名单作为 G0 前置检查写入 gate-checklist。
