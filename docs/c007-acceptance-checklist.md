# C-007 验收清单 v0（合并版）
> 执行者：Codex。每条 PASS/FAIL + 证据。通过判据见 §4，追加用例见 `c007-acceptance-addendum.md`。
## 1. 设计理由
可脚本化、可复跑原子检查项。
## 2. A. 中枢/协议
| ID | 检查 | 操作 | 期望 |
|---|---|---|---|
| A1 | 健康探针 | GET /healthz | 200 `{"status":"ok"}` |
| A2 | 鉴权拒绝 | 无 Key 调 /v0/tasks | 401 |
| A3 | 角色越权 | executor key 建任务 | 403 |
| A4 | 非法转移 | draft 直接 claim | 409 INVALID_TRANSITION |
| A5 | 全链路 | 建→assign→claim→result→verdict→approve | done，消息 ≥5 |
| A6 | 证据强制 | verdict 无 evidence | 422 |
| A7 | 证据防篡改 | inline hash 错 | 422 EVIDENCE_HASH_MISMATCH |
| A8 | done 独占 | architect 调 decision | 403 |
| A9 | 消息过滤 | GET /messages?correlation_id=t-x | 仅该任务 |
| A10 | 读隔离 | executor 读他人任务 | 403 |
## 3. B. MCP / C. 边界
| ID | 检查 | 期望 |
|---|---|---|
| B1 | mcp.json 合法 + 路径存在 + 连接器页已信任 | 解析成功，工具可见 |
| B2 | 工具可见 | 含 4 工具名 |
| B3 | 空队列 | QUEUE_EMPTY 或 task:null |
| B4 | 领任务 | task 返回，中枢 running |
| B5 | 交结果 | 中枢 review，消息落库 |
| B6 | 拉消息 | 返回未读 |
| B7 | 中枢不可达 | BRAINHUB_UNAVAILABLE 不崩溃 |
| B8 | 双平台 | Mac PASS；Windows 实测前 SKIP 须附 issue 链接，>14 天整批降级 PENDING_WIN |
| C1 | 无外部付费出站 | 断网沙箱实跑（Mac pfctl / Win netsh / Linux unshare -n），代码走查不算 |
| C2 | 架构端非常驻 | 架构端离线仍能 claim/submit |
| C3 | 主仓零改动 | `git -C agent-super-brain status --short` 空 |
| C4 | 双镜像 | `git ls-remote origin main` 与 `git ls-remote gitee main` SHA 相同 |
## 4. 通过判据
- A1–A10 + B1–B8 + C1–C4 + addendum A11–A26 / B9–B12 / C5–C6 全部 PASS。
- B8 Windows 子项可 SKIP（附 issue）；**B9 Windows 子项不允许 SKIP**。
- 任一 FAIL → 任务 rejected，附 `report.json` 与复现命令。
## 5. 执行
```bash
python gates/run_gates.py            # 执行席确定性自跑器（非 pytest）
# 或逐门：python gates/g0_whitelist.py / g1_register.py / g2_protocol.py / g3_atomic.py / g4_utf8.py
```
退出码：0=PASS，非 0=FAIL。
## 6. 平台无关性
自跑器 + pathlib，Mac/Windows 通用。
