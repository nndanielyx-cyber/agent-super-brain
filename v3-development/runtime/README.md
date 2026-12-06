# BrainHub v3 M1 — 调度运行时（T003_DESIGN v0.7 / 契约 v0.9 已冻结）

纯本地确定性调度引擎，不调用大模型推理。实现依据：`../INTERFACE_CONTRACTS.md`（IC-001 / IC-002 v0.9）+ `../T003_DESIGN.md`（v0.7，库主已批准）。

## 模块（六模块职责分离）

| 文件 | 模块 | 职责 |
| --- | --- | --- |
| `scheduler.py` | Task Parser + 编排 | 任务输入解析（枚举/必填校验）、入口 |
| `ledger.py` | 身份台账 | 唯一事实源；append-only JSONL；schema 校验（§2.1）先行；整批原子拒收；拒收留痕 |
| `registry.py` | Identity Registry | 四接口唯一实现（`registry_read_rule` / `registry_read_identity` / `registry_read` / `commit_dispatch`）；snapshot_token 版本绑定；过滤轨迹；E-AMBIGUOUS-RECORD fail closed |
| `router.py` | Route Resolver + Constraint Validator | 四步判定（规则先行）；快照重试上限 3 次 → `E-SNAPSHOT-UNSTABLE`；replay_snapshot 当场生成并落账（派发与阻塞均落账） |
| `replay.py` | 历史回放 | 仅凭快照重跑过滤/排序/冲突/状态/能力/约束检查；rule_versions 四项版本锁定；不回查当前台账 |
| `receipts.py` | Receipt Manager | 派发账；执行回执 + 架构审查 + 库主验收三类独立追加；完成 = 三者齐备；验收为人工节点（AI 代行抛异常） |
| `fingerprint.py` / `jcs.py` | 指纹 | `sha256-v2`：10 字段、外层码点序、嵌套 RFC 8785、NFC 先于 JCS、转义、逐字节载荷比对区分幂等与碰撞 |

## 快速开始

```bash
python3 seed_ledger.py     # 生成 ledger/identity_ledger.jsonl（12 行种子：4 身份 + 4 状态 + 4 规则）
python3 scheduler.py demo  # 派发一条 implementation/execute 任务 → AI-002
python3 test_m1.py         # 测试套件（36 例，退出码 0 = 全过）
```

## 错误码（IC-001 §4 稳定枚举）

`E-NO-RULE` / `E-IDENTITY-UNKNOWN` / `E-IDENTITY-STATE-UNKNOWN` / `E-IDENTITY-RETIRED` / `E-IDENTITY-BLOCKED` / `E-CAPABILITY-MISMATCH` / `E-CONSTRAINT-CONFLICT` / `E-LEDGER-VERSION-CHANGED` / `E-SNAPSHOT-UNSTABLE` / `E-AMBIGUOUS-RECORD`——全部 fail closed，不猜测、不以历史记录替代。

## 约束策略 v1

能力匹配 = 任务能力 ⊆ 登记行 `capabilities`；约束检查 v1 仅支持空约束列表，任何非空约束 → `E-CONSTRAINT-CONFLICT`（fail closed）。扩展约束须升 `constraint_policy_version`。

## 已知边界（M1，H-025 修订后）

- 被拒收批次行不落有效记录集合；拒收批次**持久化**至 `<ledger>.rejected.jsonl`，重启可追溯，候选集中以 `rejected_batch` 处置参与轨迹对账；
- 快照重试耗尽（`E-SNAPSHOT-UNSTABLE`）：**不伪造稳定快照**——落「失败证据记录」（`snapshot_valid=false` + 逐轮局部决策输入），保证阻塞结果可追溯；
- 重复键 NFC 检测：文件载入路径（保留重复键解析）与程序化 dict 入参（NFC 键冲突检测）双路径同口径；`nfc_deep` 对对象键一并规范化；
- `commit_dispatch` 版本校验与落账在台账共用锁的临界区内执行，关闭检查与提交之间的并发变化窗口；
- 回放完整性：规则候选、状态候选、身份登记副本指纹全部复验；选中行按规范化载荷全字段比对（含 state / capabilities）；
- 回放中候选处置标记取自快照 `filter_trace` 固定枚举，不依赖当前台账；
- `runtime/ledger/*.jsonl` 为运行时状态（不入库），种子可由 `seed_ledger.py` 随时重建。
