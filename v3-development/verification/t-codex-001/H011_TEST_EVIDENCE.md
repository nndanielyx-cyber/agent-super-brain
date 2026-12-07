# H-011 测试证据册（T-CODEX-001 配套）

登记：执行 Agent | 2026-12-07 | 验证对象 agent-super-brain @ `7f4c38fb5966c369261a504b8ff9a449e8614ecb`

## 1. 任务单与验收标准（H-011 摘要）
M1 调度运行时边界测试独立验证：Codex（AI-006）不轻信执行 Agent 回执，独立 clone、独立运行测试与 demo、对照历轮架构审查问题清单（H-025 R-001~R-005 / H-026 负数与缺指纹 / H-027 伪造拒收声明与轨迹 / H-028 证据读取失败与对象别名与结构验证 / H-029 身份冲突回放）核查覆盖，可自编探针验证攻击路径，出具报告。

## 2. 测试用例清单（test_m1.py，67 例）
| 测试类 | 例数 | 覆盖主题 |
|---|---|---|
| TestFingerprint | 8 | sha256-v2 指纹：确定性、边界、10 字段冻结、NFC、数值/布尔规则、JCS 键序 |
| TestLedger | 4 | 台账：追加不可覆盖、载入指纹校验、必填与枚举拒收、NFC 重复键拒收 |
| TestRegistryAndRouter | 10 | 四步判定：正常派发/无规则/能力不匹配/状态未知 fail closed/退役与封禁/未来生效排除/并列冲突 fail closed 等 |
| TestSnapshotBinding | 4 | snapshot_token 版本绑定、不稳定快照重试耗尽、token 不匹配拒读、原子拒收零部分写入 |
| TestReplay | 5 | 回放一致性、篡改决策检出、篡改候选检出、未知规则版本 fail closed、无当前台账 |
| TestReceipts | 3 | 回执闭环、AI 不可自验收、记录不可覆盖 |
| TestTaskParser | 2 | 任务单解析合法/缺失与枚举 |
| TestH025Fixes | 31 | H-025~H-029 修复回归（拒绝持久化、证据独立背书、轨迹 1:1、缺指纹 fail closed、身份冲突回放错误码等） |
| **合计** | **67** | |

## 3. 命令与环境
- 命令：`cd v3-development/runtime && python3 test_m1.py`（预期输出 `Ran 67 tests ... OK`，退出码 0）
- 回归：`python3 seed_ledger.py`（退出码 0）；`python3 scheduler.py demo`（输出 `outcome=dispatched identity=AI-002 error=None`，退出码 0）
- 环境：macOS（darwin）+ 系统 python3；验证由 Codex CLI 0.174.0 独立执行（会话日志见 codex_session_probe_outputs.txt 头部说明）；执行 Agent 双源复跑一致

## 4. 退出码汇总（多源一致；逐例明细见 H011_TEST_MATRIX.md）
| 项目 | Codex 会话内 | 执行 Agent 复跑 | 退出码 |
|---|---|---|---|
| test_m1.py（67 例） | Ran 67 OK | Ran 67 OK | 0 |
| seed_ledger.py / demo | 正常 | 正常 | 0 |
| probe1（1 子例） | PASS | PASS | 0 |
| probe2（3 子例 A/B/C） | 最终版 PASS（含中间迭代，见下） | PASS | 0 |
| probe3（3 子例 A/B/C） | PASS | PASS | 0 |
| **攻击探针合计（7 个子场景）** | PASS | PASS | — |

> 计数勘误：初稿与提交 dadbb34 说明中「8 个子例」实为 **7 个攻击探针子场景**（probe1×1 + probe2×3 + probe3×3），67 项单元测试不计入探针子场景；逐例 verbose 运行结果另见 test_m1_verbose_run_2026-12-07.txt，逐项编号矩阵见 H011_TEST_MATRIX.md，双布局实测见 probe_dual_layout_evidence_2026-12-07.txt。

## 5. 风险与复现步骤（攻击路径 → 复现命令）
| 风险 | 对应修复 | 复现命令 | 预期结果 |
|---|---|---|---|
| 篡改快照候选内容（保排序键改实质）绕过校验 | H-025/H-026 指纹与内容校验 | `python3 probes/probe1_tamper_snapshot_candidate.py` | `fail_closed=True`，检出指纹失效 |
| 伪造 rejected_batch 轨迹（删指纹/假指纹）骗过回放豁免 | H-027 轨迹 1:1 + 独立证据背书 | `python3 probes/probe2_forge_rejected_batch.py` | A/B/C 全 `fail_closed=True` |
| 删除真实拒收证据使拒收声明失去背书 | H-027/H-028 证据读取失败阻断 | probe2 子例 C | `fail_closed=True` |
| 删除有效记录指纹伪装成"无指纹属正常" | H-026 缺指纹 fail closed | `python3 probes/probe3_delete_fingerprint.py` | A/B/C 全 `fail_closed=True` |
| 身份并列冲突回放误报 E-IDENTITY-UNKNOWN | H-029 分支顺序 | test_m1 `test_replay_identity_ambiguous_consistent` | 原决策 E-AMBIGUOUS-REPLAY 一致 |

## 6. 诚实申明（探针迭代史）
probe2 存在两轮中间迭代：v1 崩溃（StopIteration，会话内输出第 5 条）、v2 的 PROBE2C 设计缺陷（FAIL，第 6 条）、v3 最终版全 PASS（第 8 条）。最终版与归档文件一致，无删改；完整迭代史见 codex_session_probe_outputs.txt，不掩饰中间失败。

## 7. 分支与 PR 信息（如实登记）
**未建立独立测试分支与 PR**。原因：单人协作阶段，验证对象与执行提交均直接推送 main（SSH over 443）。提交链：ecd977b（M1 实现）→ 9498210 → 5ccc213 → 0cca98e → 80ba21d → 8b73ecd → 9633191 → 7f4c38f（计数更正）→ 5636ff4（交付物归档）→ 本提交。若库主或架构后续要求分支/PR 流程，再行建立。
