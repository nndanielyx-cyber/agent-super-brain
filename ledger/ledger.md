# W-001 门禁骨架 · 本地台账（append-only）

> 权威台账在 ima / agent-super-brain 仓治理体系；本文件是 W-001 施工过程的设备侧留痕，行号前缀 L 区别于主台账 W 行。合并/回写主台账须维护者执行。

| 行号 | 时间戳 | 动作 | 目标 | 执行者 | 状态 | 备注 |
|---|---|---|---|---|---|---|
| L-001 | 2026-12-08T09:40+08:00 | 新增 | brainhub/ W-001 骨架（白名单 v1 起步） | WorkBuddy / 执行席（大哥 09:39 令「开工 W-001」） | 完成 | 白名单 v1：6 端点起步；hub 最小端点集 + G1–G4 跑器 |
| L-002 | 2026-12-08T10:35+08:00 | 对齐 | hub/mcp/gates 全量重写到白名单 v2 | WorkBuddy / 执行席 | 完成 | 并行会话（09:48）取得 delta2 原文与库主三项裁定（queue/next=POST 等），agent-super-brain 仓 clone 落地；本席按 delta2 §4.1 端点级白名单重写：15 端点、grant-role/rotate 独立端点+同事务原子、roleless 零权限（ROLE_NOT_GRANTED）、gate_state G1–G5+release 服务端计算、owner 回写、assignee 派生领取、status 收敛+acked_at、A23/A24/A25 断言、pull_messages 收敛为 stub（delta2 §4.2）、新增 G0 路由白名单门禁 |
| L-003 | 2026-12-08T11:05+08:00 | 实跑 | G0/G1/G3/G4 门禁终态 | WorkBuddy / 执行席 | PASS | G0 15 路由精确一致；G1 401/403/422/roleless/grant 原子/rotate 宽限；G3 100 轮双连接并发恰 1 方成功+WAL/busy_timeout+A23 409；G4 源码 utf-8+子进程中文帧字节级 roundtrip+帧纯 ASCII |
| L-004 | 2026-12-08T11:05+08:00 | 实跑 | G2 门禁终态 | WorkBuddy / 执行席 | FAIL（半项） | 行为半项全过（幂等/status 收敛/A13/A25/ack 幂等）；文档 grep 半项 FAIL：PR v2 权威 c003 无实体（并行会话已核实 delta2 §9 引用的 PR v2 文档集不在仓内），本地命中的是 v0 旧草案——如实 FAIL 不降级，待文档落盘后重跑 |
| L-005 | 2026-12-08T11:05+08:00 | 留痕 | 施工踩坑 3 条 | WorkBuddy / 执行席 | 已固化 | ①sqlite fetchone 半途而废会滞留读事务锁死 WAL 旧快照（并发领取读到陈旧任务池），全库 SELECT 一律 fetchall 耗尽；②响应取回任务禁止「事后 SELECT 最新 running」（created_at 并列捞到旧任务），改 UPDATE…RETURNING 原子返回；③本沙箱：嵌套 try/finally+嵌套函数包管道交互的脚本会被 SIGTERM，平铺结构稳定；四级进程树（runner→gate→子进程）卡死，G4 已改 run_gates 进程内直跑 |
| L-006 | 2026-12-08T11:06+08:00 | 待办 | 落仓与 G2 收口 | 待大哥裁定 | 开放 | ①brainhub/ 代码按白名单 v2 §一迁入 agent-super-brain 仓根并本地 commit（不 push，等大哥令）；②PR v2 c003 落盘 docs/ref/ 后重跑 G2 → G1–G4 全 PASS → 按 delta2 §11 owner POST /v0/gate/report → 放行 W-002 |
| L-007 | 2026-12-08T15:03+08:00 | 落仓 | hub/mcp/gates/ledger → agent-super-brain 仓根 | WorkBuddy / 执行席（大哥 15:02 令「继续」） | 完成 | 本地 commit 07b9c8d（15 文件 1681 行，未 push）；hub/__init__.py 为包标记，白名单 §一 未列、零逻辑，已留评审席裁定项；仓内布局烟测 G0 PASS；delta2 原文大哥贴文与仓内 docs/p0-remediation-v0-delta2.md 已核对一致（§4.1 GET /queue/next 笔误按库主裁定 POST） |
| L-008 | 2026-12-08T15:28+08:00 | 闭环 | G2 缺口闭环 → 全门 PASS → 门禁放行 | WorkBuddy / 执行席（DS 裁定 + 大哥 8 步令） | 完成 | ①PR v2 文档 9 份落盘（DS 全文投喂：c002/c003 全/api-surface/mcp-tools/c007×2/delta1/c008/delta2/gate-checklist 骨架，commit 7115c70 等）；②DS 四项裁定落盘（包标记不越界脚注、§10 两项已采纳、delta2 §4.1 GET→POST 修正）；③gate-checklist 附录 A 编号映射表落盘（grep PASS）；④G2 doc-grep 改仓内权威路径 + 守卫更新（commit 4bdc748）；⑤重跑 G0–G4 全 PASS（G2 行为半项+doc-grep 半项均过）；⑥owner POST gate/report G1..G4=pass → release=1 flipped=true；⑦system.event gate.opened 落库；⑧W-002 解锁条件达成。仍未 push，等大哥指令 |
| L-009 | 2026-12-08T15:38+08:00 | 监督席复跑 | W-001 G0–G4 | Codex CLI 0.174.0 + 智谱 glm-4-flash（桥接 key 取自本机 models.json；Groq 线不通：0.174 弃用 wire_api=chat 且 Groq 不支持 responses 载荷） | PASS | 五门退出码全 0：G0/G1/G2/G4 秒级，G3 30.4s（100 轮并发）；工作树零改动（git status 空，C3 过）；session 01a25496；汇报表在 codex 输出留档 |
