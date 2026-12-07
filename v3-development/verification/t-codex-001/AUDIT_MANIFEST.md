# T-CODEX-001 可审计交付物清单（SHA256）v3

登记人：执行 Agent | 日期：2026-12-07 | 验证对象：agent-super-brain @ `7f4c38fb5966c369261a504b8ff9a449e8614ecb`

> v3 修订（架构最终复核收尾指令）：新增双布局实测证据、67 例 verbose 逐例运行、H-011 逐项矩阵；「8 子例」更正为「7 个攻击探针子场景」；证据册 SHA 因修订更新。
> v2 修订：探针路径依赖修复后 SHA 更新，新增全量复跑输出、会话日志导出、证据册。

| 文件 | SHA256 | 说明 |
|---|---|---|
| CODEX_VERIFICATION_REPORT.md | `ac32ee41cd2df7c2af436fc46ae85ae2cea2699b89709e105587c956907d5755` | 验证报告（结论：通过） |
| probes/probe1_tamper_snapshot_candidate.py | `524e67d0756718698cc5892db1e65ed5bf6922069b538193899461cf79046395` | 攻击探针 1（路径自适应，v2） |
| probes/probe2_forge_rejected_batch.py | `d00026151cd2fe95f5f9e962fd8e4e9d2071ca6ddf0b7f63054d68df7c061419` | 攻击探针 2（路径自适应，v2） |
| probes/probe3_delete_fingerprint.py | `a6ac69b5ce44267a4c44548eb841fdce7158a38a4361b7b5ca3e4d90b0979dc9` | 攻击探针 3（路径自适应，v2） |
| original_execution_output.txt | `fbb5bc6095ddf0977085155530af561c2a099b736a183c285fa6b375255e3623` | 首轮原始输出（tail 截断版，历史留存） |
| probe_full_rerun_2026-12-07.txt | `99ada80cb775738435e7c794c85cf3c0f90957039361d3242dcea8addf91c3ab` | 全量复跑输出（7 个攻击探针子场景全 PASS） |
| probe_dual_layout_evidence_2026-12-07.txt | `2c7e2b0f50f365b0be8e60ac6ba2c8fe6dd19b8f2199dda4a70b88808e0b10eb` | 双布局各自实测证据（命令/SHA 自证/输出/退出码分开留痕） |
| codex_session_probe_outputs.txt | `378b3017d2bd433827dbba87057ed60dab24b570391872c3e47ad2febd06da73` | Codex 会话日志原始导出（探针迭代史：v1 崩溃/v2 C 失败/v3 通过） |
| test_m1_verbose_run_2026-12-07.txt | `3935edf603ad03ae71ec99061e14646bec7ea7b938765330a1dc52227fc6b67c` | test_m1 逐例 verbose 运行（67 例逐行 ok，退出码 0） |
| H011_TEST_EVIDENCE.md | `89317caec02cf06e9b581298dec77060104045a63095d3b17d448d1d59e44ad5` | H-011 测试证据册（v2：含 7 子场景勘误与逐项矩阵引用） |
| H011_TEST_MATRIX.md | `9be745c112d7552007a8d6c2f18acb1e43aa2a7ee194b72e3a5d52a0b4699948` | H-011 逐项测试用例矩阵（67 例编号 + 覆盖点 + 逐例结果） |
| ENVIRONMENT.md | `c94a7200239e19146cd7cb61c494ec73c3de8cc46f00f59ce54902e783bbb659` | 环境信息 |

原始会话证据（本地留存，不入库）：
- Codex 第 6 轮完整会话日志 SHA256：`c3719fde9aeae18626accb1455cd0ac9d84e833dad4e23c57b9e07da083b7145`
- 路径：`/Users/doudou/.codex/sessions/2026/12/07/rollout-2026-12-07T08-51-47-01a24dfc-4347-7301-b5a1-d5ddbd651ebc.jsonl`

复核方式：`shasum -a 256 <文件>` 对表核验。探针可在任意布局独立运行：归档布局自动定位 `../../runtime`；或设 `PROBE_RUNTIME` 指向任意 runtime 副本（双布局实测见 probe_dual_layout_evidence_2026-12-07.txt）。

诚实申明：H011_TEST_MATRIX.md 为用例级编号矩阵 + 逐例 verbose 运行结果；逐例完整输入数据以 test_m1.py 源码为唯一权威来源，本清单不逐例复制原始输入（类别级覆盖说明 + 用例级编号与结果的组合交付，非逐例输入粘贴）。
