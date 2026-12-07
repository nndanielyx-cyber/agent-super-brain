# S2 独立验证证据（Codex / AI-006）

- 验证基线：`a445de738d3cda2ebc5ca238dfc224ec96164a30`（远端全新检出，HEAD 一致、工作树 0 改动）。
- 验证通道：codex-cli 0.174.0 + 本地 bridge（glm-4-flash 免费层），单任务 exec、不 resume、未启用付费资源。
- 隔离目录：`/tmp/asb-codex-s2-verify/repo`（独立于执行方仓库）；原始日志由 Codex 自产，落在 `/tmp/asb-codex-s2-verify/evidence/`，本目录为其归档副本。
- 结论：`CODEX_VERDICT=PASS`。

## Codex 结构化结论（原文见 codex-exec-transcript.txt 末段）

```
CODEX_VERDICT=PASS
VERIFY_HEAD=a445de738d3cda2ebc5ca238dfc224ec96164a30
FULL_DRILL_RESULT=PASS RUN_RC=0 CHECKS_FAILED=0
INJECT_ROLE_PREEXIST=PASS INJECT_LEDGER_PREEXIST=PASS INJECT_PROOF_TAMPER=PASS INJECT_SCRIPT=PASS
SCRIPT_REACHED_STEP2=yes SCRIPT_DRYRUN_RESULT=FAIL INJECTED_RUN_RC=1 TEMP_CLEAN=yes
DB_VERSION=4 DB_DIRTY=false LEDGER_ROWS=3 SECDEF_FUNCS=3 APP_DIRECT_TABLE_PRIVS=0
PARITY_FUNC_DIFF_LINES=0 PARITY_PHYSICAL_DIFF_LINES=0 SHA256=OK
PORTS_5433_5435_UNTOUCHED=yes
```

## 五项独立执行（Codex 自产日志）

1. `run_s2.log` / `S2-RUN-FULL.log`：`S2_DRYRUN_RESULT=PASS`、`CHECKS 0 FAILED`。
2. `fail_drill_role_preexist.log`：`ROLE_PREEXIST_DRILL=PASS`。
3. `fail_drill_ledger_preexist.log`：`LEDGER_PREEXIST_DRILL=PASS`。
4. `fail_drill_proof_tamper.log`：`PROOF_TAMPER_DRILL=PASS`。
5. `fail_drill_script.log` + `fail-drill-script-r2.log`：`SCRIPT_CLOSURE_DRILL=PASS`，到达 STEP 2（`INJECTED_MIGRATE_STEP_REACHED=YES` + `FAIL: migrate up rc=0`）、`S2_DRYRUN_RESULT=FAIL`、`INJECTED_RUN_RC=1`、`TEMP_SCRIPT_REMOVED=yes`、`TEMP_EVIDENCE_DIR_REMOVED=yes`。

## 执行方独立复核（leader-recheck/，仅复核结论、不代跑验证）

- **RUN_RC 空值澄清**：Codex 用 zsh wrapper，`${PIPESTATUS[0]}` 在 zsh 下标从 1 起，导致 `run_s2.log` 末尾 `RUN_RC=` 为空；其结论 `RUN_RC=0` 系由 `S2_DRYRUN_RESULT=PASS` 推断。执行方用 bash 独立复跑（`leader-recheck/run.log`）捕获真实退出码 `LEADER_RECHECK_RUN_RC=0`，确认该结论正确、非虚报。
- **SHA 复算**：`leader-recheck/sha.log` 对 migrations/ 现算，8 个文件全 OK（不依赖 Codex 读取的已归档 `20-sha256-verify.log`）。
- **实时终态**：复核时实时库 `version=4 dirty=false`、`ledger=3`、`secdef=3`、`app_privs=0`，与 Codex 结论一致。
- **函数体 parity**：`leader-recheck/live-func-md5.txt` 实时 dump 三函数 md5，对 S2 parity 快照（仅比 md5 列）diff 0 行；S1 基线 `00-function-body-parity.txt` 三函数 `prosrc_raw byte_identical=True`（3194/3438/393 字节）、`PARITY=PASS`。

## 端口与边界

- Codex 实际 psql/migrate 连接串仅 `127.0.0.1:5436`；transcript 中 5433/5435 仅出现在 prompt 约束文本与结论行，无真实连接；两端口复核时仍在线未受扰。
- 冻结面零改动：M1 / Runtime / 冻结契约 / 设计基线 / 冻结 tag / GATE-001 原始证据未触碰；GATE-002 保持 PARTIAL 未改写；未进 S3；未连生产。
- 本目录仅证据归档与说明，无任何权限 SQL / 脚本改动（被审基线仍为 `a445de7`）。
