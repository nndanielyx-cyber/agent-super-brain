# T-CODEX-001 可审计交付物清单（SHA256）v2

登记人：执行 Agent | 日期：2026-12-07 | 验证对象：agent-super-brain @ `7f4c38fb5966c369261a504b8ff9a449e8614ecb`

> v2 修订（架构指示收口）：探针路径依赖修复后 SHA 更新；新增全量复跑输出、会话日志导出、H-011 证据册三份文件。

| 文件 | SHA256 | 说明 |
|---|---|---|
| CODEX_VERIFICATION_REPORT.md | `ac32ee41cd2df7c2af436fc46ae85ae2cea2699b89709e105587c956907d5755` | 验证报告（结论：通过） |
| probes/probe1_tamper_snapshot_candidate.py | `524e67d0756718698cc5892db1e65ed5bf6922069b538193899461cf79046395` | 攻击探针 1（已修路径依赖，v2） |
| probes/probe2_forge_rejected_batch.py | `d00026151cd2fe95f5f9e962fd8e4e9d2071ca6ddf0b7f63054d68df7c061419` | 攻击探针 2（已修路径依赖，v2） |
| probes/probe3_delete_fingerprint.py | `a6ac69b5ce44267a4c44548eb841fdce7158a38a4361b7b5ca3e4d90b0979dc9` | 攻击探针 3（已修路径依赖，v2） |
| original_execution_output.txt | `fbb5bc6095ddf0977085155530af561c2a099b736a183c285fa6b375255e3623` | 首轮原始输出（tail 截断版，历史留存） |
| probe_full_rerun_2026-12-07.txt | `99ada80cb775738435e7c794c85cf3c0f90957039361d3242dcea8addf91c3ab` | 全量复跑输出（未删节，8 子例全 PASS，双布局验证） |
| codex_session_probe_outputs.txt | `378b3017d2bd433827dbba87057ed60dab24b570391872c3e47ad2febd06da73` | Codex 会话日志原始导出（含探针迭代史：v1 崩溃/v2 C 失败/v3 通过） |
| ENVIRONMENT.md | `c94a7200239e19146cd7cb61c494ec73c3de8cc46f00f59ce54902e783bbb659` | 环境信息 |
| H011_TEST_EVIDENCE.md | `cf4a5a13d33a1a9720c6171751f6887bbd296b980b8be523c1054ae23ebb43cf` | H-011 测试证据册（用例清单/命令/环境/退出码/风险复现/分支 PR 如实登记） |

原始会话证据（本地留存，不入库）：
- Codex 第 6 轮完整会话日志 SHA256：`c3719fde9aeae18626accb1455cd0ac9d84e833dad4e23c57b9e07da083b7145`
- 路径：`/Users/doudou/.codex/sessions/2026/12/07/rollout-2026-12-07T08-51-47-01a24dfc-4347-7301-b5a1-d5ddbd651ebc.jsonl`

复核方式：`shasum -a 256 <文件>` 对表核验。探针可在任意布局独立运行：归档布局（本目录）自动定位 `../../runtime`；或设 `PROBE_RUNTIME` 环境变量指向任意 runtime 副本。
