# T-CODEX-001 可审计交付物清单（SHA256）

登记人：执行 Agent | 日期：2026-12-07 | 验证对象：agent-super-brain @ `7f4c38fb5966c369261a504b8ff9a449e8614ecb`

| 文件 | SHA256 | 说明 |
|---|---|---|
| CODEX_VERIFICATION_REPORT.md | `ac32ee41cd2df7c2af436fc46ae85ae2cea2699b89709e105587c956907d5755` | 验证报告（结论：通过） |
| probes/probe1_tamper_snapshot_candidate.py | `9b9c6c36b8e55f13cec7a2270873cc0489ead111697203f4c9902ea1dc33d2b6` | 攻击探针 1：篡改快照候选内容 |
| probes/probe2_forge_rejected_batch.py | `300c98b2e4e78a51a420fe2539384969684139a644210790cd72f50814caf899` | 攻击探针 2：伪造 rejected_batch 轨迹与证据删除 |
| probes/probe3_delete_fingerprint.py | `1c748acc7204b89c65c50ba5d41f2ed15ee1be7d2f667132cb0f6629f5bbb7c3` | 攻击探针 3：删除有效记录指纹 |
| original_execution_output.txt | `fbb5bc6095ddf0977085155530af561c2a099b736a183c285fa6b375255e3623` | 原始执行输出（test_m1 / seed / demo / 三探针复跑，含退出码） |
| ENVIRONMENT.md | `c94a7200239e19146cd7cb61c494ec73c3de8cc46f00f59ce54902e783bbb659` | 环境信息 |

原始会话证据（本地留存，不入库）：
- Codex 第 6 轮完整会话日志 SHA256：`c3719fde9aeae18626accb1455cd0ac9d84e833dad4e23c57b9e07da083b7145`
- 路径：`/Users/doudou/.codex/sessions/2026/12/07/rollout-2026-12-07T08-51-47-01a24dfc-4347-7301-b5a1-d5ddbd651ebc.jsonl`

复核方式：任一方可用 `shasum -a 256 <文件>` 对表核验。
