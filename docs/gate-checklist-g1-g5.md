# gate-checklist G1–G5（W-001 侧落盘骨架）

> 状态：**骨架版**。2026-12-08 主架构师裁定（W-001 通报）授权落盘附录 A 编号映射表与 G3 实现备注。
> 权威版随 PR v2 文档集落盘后合并（缺：c002 / api-surface-v0 / workbuddy-mcp-tools-v0 / c007 双件 / delta1）。
> 本文件当前仅承载裁定已明确的内容，不假装完成权威判据正文。

## 附录 A · A/B/C 编号 ↔ 文档章节映射

| 编号 | 文档锚点 |
|---|---|
| A1 | api-surface-v0 §2.1 |
| A4 | c003 §3.2 |
| A11 | c007-addendum A11 |
| A12 | c003 §3.2 + delta1 §2.2 |
| A13 | api-surface-v0 §2.3 + delta1 §2.2 |
| A19 | delta2 §3.1 |
| A20 | delta1 §4.1 |
| A21 | delta2 §3.1 |
| A23 | delta2 §1.1 |
| A24-a/b/c | delta2 §2.2/2.3/2.4 |
| A25 | delta2 §3.2 |
| A26 | delta2 §7 P1-4 |
| B1/B2 | workbuddy-mcp-tools-v0 §2/§3 |
| B9/B10 | workbuddy-mcp-tools-v0 §4 |
| B11 | workbuddy-mcp-tools-v0 §5 |
| B12 | delta2 §6 P1-6 |
| C1 | c007 §C1 |
| C4 | gate-checklist C4 |
| C5/C6 | p0-remediation-v0 §1.2d |
| G0 | delta2 §4 |
| G1–G4 | gate-checklist §G1–G4 |

## G3 实现备注（2026-12-08 施工踩坑固化，主架构师裁定接受）

1. SELECT 一律 `fetchall()` 耗尽游标——sqlite `fetchone()` 半途而废滞留读事务，WAL 旧快照导致并发领取读到陈旧任务池。
2. 响应取回已领任务用 `UPDATE…RETURNING` 原子返回，禁止「事后 SELECT 最新 running」（created_at 并列捞旧任务；对应规范备注待写入 api-surface-v0 §2.6）。
3. B12 用例注明：run_gates 进程内直跑 G4，不嵌套管道，避免 CI 环境差异（本机沙箱对四级进程树 + 嵌套结构管道交互不稳定）。

## G0 前置检查

- 路由白名单：`git diff main..W-001` 路由注册不得出现 delta2 §4.2 任一端点（超集即越界）。
- `/v0/queue/next` 为 POST（2026-12-08 库主裁定：delta2 §4.1 原写 GET 系笔误；领取是写操作，POST 与幂等键配合）。
