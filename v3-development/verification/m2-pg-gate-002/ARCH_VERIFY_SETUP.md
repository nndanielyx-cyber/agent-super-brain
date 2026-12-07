# 架构侧独立数据库验证 — 干净环境接入说明

> 用途：供架构复核方**自行独立执行** PostgreSQL 14 项门禁。执行方仅备置环境，不代跑、不产出架构验收结论。
> 被审代码基线：`0919566fff0222d32ccc5f4e58790c2c589256f2`（H-PG-002-R4 代码基线，与执行方复跑所针对版本一致）。

## 1. 环境位置与状态（执行方备置，未跑门禁）

| 项 | 值 |
|---|---|
| 主机 | 执行方本机 macOS（darwin / Apple Silicon） |
| PG 版本 | PostgreSQL 17.12 (Homebrew) |
| 监听 | `127.0.0.1:5435`（已切换：原脏实例停止、数据目录 `/tmp/pg-gate-standby` 原样保留未删） |
| 干净实例数据目录 | `/tmp/asb-pg-arch-verify`（全新 initdb，与执行方历史实例完全隔离） |
| 库 / 角色 | `m2gate2` / `m2_admin`(superuser)、`m2_app2`、`m2_evil2` |
| 环境指纹（备置后核对） | 8 张 m2 表、4 个函数、`task_record=0` 行、`event_record=0` 行；授权抽查 `app2 USAGE/INSERT/EXECUTE=t`、`evil2 audit_log SELECT=f` |
| 隔离说明 | 未在此环境跑过门禁；schema/functions 由被审 SHA 0919566 原样灌入；gate-001 实例（5433，数据目录 `/tmp/asb-pg-gate-001`）全程未触碰 |

## 2. 被审脚本（逐字节等于 0919566，未做任何端口/逻辑改动）

检出位置：`/tmp/asb-arch-verify/v3-development/verification/m2-pg-gate-002/scripts/`

已核对 `run_all.sh` / `reset_db.sh` / `test_item4.sh` / `lib.sh` 的 SHA-256 与 `git show 0919566:<path>` 完全一致（MATCH）。脚本内连接串仍为 `127.0.0.1:5435 / m2gate2 / m2_admin`，与新实例一致——因此**无需改一行代码即可原样运行**。

## 3. 独立执行步骤（架构方自行操作）

```bash
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
cd /tmp/asb-arch-verify/v3-development/verification/m2-pg-gate-002
scripts/reset_db.sh          # 可选：确保初始干净（当前已为 0 行）
scripts/run_all.sh
echo "EXIT_CODE=$?"
```

预期（与执行方 `8849aeb` 归档相互印证，但**须以架构方自己的原始输出为准**）：

- 14 项逐项输出，`raw ITEMP records: 14`；
- `counts: PASS=12 PARTIAL=2 FAIL=0`（项 8、11 为 PARTIAL）；
- `GATE-002 OVERALL: PARTIAL`，`EXIT_CODE=0`。

## 4. 边界与责任

- 本环境由执行方备置，**验证责任与结论归架构方**；执行方不代跑、不把本机复跑冒充架构侧独立验证。
- 执行方归档（`8849aeb` 的 transcript）与架构方独立输出应相互印证；两者一致与否由架构方判定。
- 被审代码、gate-001 证据、双冻结 tag、M1/Runtime 均未因本次备置而修改；本文件为新增接入文档，不含任何代码/门禁逻辑变更。
- 当前提交 `8849aeb` 之后若新增本文归档提交，属文档性质；被审代码基线仍锁定 `0919566`。
- M2.1 继续冻结，是否解冻由库主裁定。
