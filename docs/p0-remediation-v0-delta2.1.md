# P0 修复补丁 delta2.1（返工工单 20261208-001-v3 小修）

- 状态：草案 v0 → **大哥 2026-12-08 裁定方案 A，落库**
- 性质：delta2 文档级增量，不新增 P0，不改判据
- 覆盖：delta2 §7 P2-2 措辞修正 + c002 gate 权限声明补写
- 基线：c008-review-verdict-v3 第三轮复核 NO_NEW_P0

## 0. 复核与裁定摘要

- 评审方复核结论：NO_NEW_P0；1 处硬冲突（C1）+ 2 处澄清（Q1/Q2）+ 2 处 P2 提示。
- **Q1 已撤回**：A41/A42 在 `c007-acceptance-addendum.md` 已存在（artifact 持久 / review 超时），A43–A45 编号连续，无缺位。
- **C1 裁定 = 方案 A**：roleless 白名单扩为 `{/healthz, /v0/meta, GET /v0/gate}`（gate 只读无提权面，排障需要）；A45 保持 `GET → 200`。v3 P1 增补第 2 条措辞同步改写。
- **Q2 澄清并入**：artifact sha256 去重键限定 `(task_id, produced_by, sha256)`，跨 task 不去重，防 produced_by 归属错乱。
- P2-a：新增 `system.event artifact.deleted` 事件类型，c003 §2.1 枚举同步登记。
- P2-b：owner 删除 artifact 不追溯已 submit 证据，留 event 供审计。

## 1. 修正 artifact 读写口径（delta2 §7 P2-2）

**delta2 §7 P2-2 原文**：

> 同 task 同 cycle 的 assignee 可读写；跨 cycle 历史证据对新 assignee 只读可读（利排障）

**修正为**：

> **artifact 对同 task 同 cycle 的 assignee 只读**（上传后不可改，保审计完整性）；跨 cycle 历史证据对新 assignee 只读可读。
> **可写仅限上传时点**：`POST /v0/artifacts` 由 `produced_by` 本人发起，落库即冻结；任何角色后续只能读，不能改、不能删（删除仅 owner 显式操作，且留 `system.event artifact.deleted`）。

**连带修正**：

- c003 §2.3 Evidence 校验规则：artifact 校验只比对 `sha256`，不允许「重新上传覆盖同 id」。
- api-surface-v0 §3.5 `/result` 的 `path` 上传：同内容同 sha256 去重返回同 id，不同内容不得覆盖已有 id；去重键 `(task_id, produced_by, sha256)`，跨 task 不去重（Q2）。
- c007-addendum A40 断言「executor 读他人 artifact → 403」保留；新增 A43：executor 尝试改/删自己 artifact → 405 或 403（只读语义）。

## 2. 补写 c002 对 gate 的权限声明（delta2 §1 落点）

**c002 §5 纵深防御 追加**：

> **gate 状态位权限**：`GET /v0/gate` 对所有角色只读（含未授予角色）；`POST /v0/gate/report` 仅 owner。claim 权限受 gate 约束——`release=false` 时任何角色调用 `/v0/queue/next` 一律 `409 GATE_LOCKED`，服务端事务内强制，客户端预检不构成防线（详见 delta2 §1）。

**c002 §3 权限矩阵追加行**：

| 资源 \ 操作 | architect | executor | owner |
|---|---|---|---|
| gate 读取 | ✅ 只读 | ✅ 只读 | ✅ |
| gate 回写（report） | ❌ | ❌ | ✅ |

**c002 §2.3 roleless 白名单（方案 A）**：

> `agent.role IS NULL` 或 role 为空 → 仅放行 `GET /healthz`、`GET /v0/meta`、`GET /v0/gate`；其余一律 `403 ROLE_NOT_GRANTED`。v3 P1 增补第 2 条「仅 /healthz」作废，以本条为准。

## 3. 验收编号新增

| ID | 检查 | 期望 |
|---|---|---|
| A43 | artifact 只读语义 | executor 对自己已上传 artifact 尝试改/删 → 405 或 403 |
| A44 | artifact 不可覆盖 | 同 id 不同 sha256 上传 → 409 或拒绝，旧 artifact 不变 |
| A45 | gate 全局只读 | 未授予角色 GET /v0/gate → 200；POST /v0/gate/report → 403 |

## 4. 对 delta2 §9 变更表的追加

| 文档 | 变更 |
|---|---|
| `c002-identity-permissions.md` §2.3 | roleless 白名单增 `GET /v0/gate`（方案 A） |
| `c002-identity-permissions.md` §3 | 权限矩阵增 gate 读取/回写两行 |
| `c002-identity-permissions.md` §5 | 增 gate 状态位权限声明 |
| `c003-message-protocol.md` §2.1 | 增 `system.event artifact.deleted` 事件类型（P2-a） |
| `c003-message-protocol.md` §2.3 | artifact 只读、不可覆盖 |
| `api-surface-v0.md` §3.5 | 同 sha256 去重（限定键 `(task_id, produced_by, sha256)`）、不同内容不覆盖 |
| `c007-acceptance-addendum.md` | 增 A43/A44/A45 |
| `p0-remediation-v0-delta2.md` §7 | P2-2 措辞改为只读 |
| `p0-remediation-v0-delta2.md` §9 | 变更表追加 delta2.1 行 |

## 5. 不新增待裁定项

delta2 §10 的 11 项 + c009 §待裁定的 3 项不变；delta2.1 只做措辞与落点补写。

## 6. 放行边界

1. 本文不新增 P0、不改判据、不放行。
2. delta2.1 落定 → 监督席跑 G1–G4 全 PASS → 维护者回写台账 W 行 + 水位 → 放行 W-002。
3. 对外注册须大哥单独授权（D-047）；元规范 00–04 只读，本文不写回。
