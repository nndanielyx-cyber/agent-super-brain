# H-011 逐项测试用例矩阵（67 例）

登记：执行 Agent | 2026-12-07 | 生成方式：AST 解析 test_m1.py @ `7f4c38fb5966c369261a504b8ff9a449e8614ecb`

**逐例实际结果**：全部 OK（证据：`test_m1_verbose_run_2026-12-07.txt`，`python3 -m unittest test_m1 -v` 退出码 0，67 例逐行 `... ok`）。

**覆盖点申明（诚实标注）**：本矩阵为用例级编号清单；「覆盖点」取自各用例 docstring 首行（类级主题为类 docstring）。**逐例的完整输入数据与断言细节以用例源码为准**（test_m1.py 为唯一权威来源），本矩阵不复制原始输入，不宣称逐例粘贴输入输出——此为类别级覆盖说明 + 用例级编号与逐例运行结果的组合交付。

| # | 测试类 | 用例名 | 类级主题 | 用例覆盖点（docstring 首行，无则空） | 实际结果 |
|---|---|---|---|---|---|
| 1 | TestFingerprint | `test_deterministic` |  |  | ok |
| 2 | TestFingerprint | `test_nfc_equivalence` |  |  | ok |
| 3 | TestFingerprint | `test_escape_boundaries` |  |  | ok |
| 4 | TestFingerprint | `test_nested_jcs_key_order_utf16` |  |  | ok |
| 5 | TestFingerprint | `test_number_and_bool_rules` |  |  | ok |
| 6 | TestFingerprint | `test_nan_rejected` |  |  | ok |
| 7 | TestFingerprint | `test_field_list_fixed_10` |  |  | ok |
| 8 | TestFingerprint | `test_payload_byte_comparison_idempotent_vs_collision` |  |  | ok |
| 9 | TestLedger | `test_reject_missing_required` |  |  | ok |
| 10 | TestLedger | `test_reject_state_enum_and_conditional_required` |  |  | ok |
| 11 | TestLedger | `test_duplicate_key_nfc_rejected_on_load` |  |  | ok |
| 12 | TestLedger | `test_load_verifies_fingerprints` |  |  | ok |
| 13 | TestRegistryAndRouter | `test_read_rule_latest_effective` |  |  | ok |
| 14 | TestRegistryAndRouter | `test_future_effective_excluded` |  |  | ok |
| 15 | TestRegistryAndRouter | `test_no_rule` |  |  | ok |
| 16 | TestRegistryAndRouter | `test_happy_path_dispatch` |  |  | ok |
| 17 | TestRegistryAndRouter | `test_identity_unknown_state_row_is_not_registration` |  |  | ok |
| 18 | TestRegistryAndRouter | `test_state_unknown_fail_closed` |  |  | ok |
| 19 | TestRegistryAndRouter | `test_retired_and_blocked` |  |  | ok |
| 20 | TestRegistryAndRouter | `test_capability_mismatch` |  |  | ok |
| 21 | TestRegistryAndRouter | `test_constraint_conflict_fail_closed` |  |  | ok |
| 22 | TestRegistryAndRouter | `test_ambiguous_record_fail_closed` |  |  | ok |
| 23 | TestSnapshotBinding | `test_token_mismatch_read_rejected` |  |  | ok |
| 24 | TestSnapshotBinding | `test_commit_dispatch_atomic_reject_zero_partial_writes` |  |  | ok |
| 25 | TestSnapshotBinding | `test_router_retry_recovers_within_limit` |  |  | ok |
| 26 | TestSnapshotBinding | `test_snapshot_unstable_after_retries` |  |  | ok |
| 27 | TestReplay | `test_replay_consistent` |  |  | ok |
| 28 | TestReplay | `test_replay_without_current_ledger` |  |  | ok |
| 29 | TestReplay | `test_replay_detects_tampered_decision` |  |  | ok |
| 30 | TestReplay | `test_replay_fails_closed_on_unknown_rule_versions` |  |  | ok |
| 31 | TestReplay | `test_replay_tampered_candidate_detected` |  |  | ok |
| 32 | TestReceipts | `test_full_loop_completion` |  |  | ok |
| 33 | TestReceipts | `test_ai_cannot_accept` |  |  | ok |
| 34 | TestReceipts | `test_records_not_overwritten` |  |  | ok |
| 35 | TestTaskParser | `test_valid_parse` |  |  | ok |
| 36 | TestTaskParser | `test_missing_and_enum` |  |  | ok |
| 37 | TestH025Fixes | `test_jcs_es6_number_vectors` |  |  | ok |
| 38 | TestH025Fixes | `test_jcs_non_finite_rejected` |  |  | ok |
| 39 | TestH025Fixes | `test_rejected_persist_across_restart` |  |  | ok |
| 40 | TestH025Fixes | `test_rejected_rows_enter_candidate_set_after_restart` |  |  | ok |
| 41 | TestH025Fixes | `test_nfc_key_collision_rejected` |  |  | ok |
| 42 | TestH025Fixes | `test_replay_tampered_state_content_detected` |  |  | ok |
| 43 | TestH025Fixes | `test_replay_tampered_identity_row_detected` |  |  | ok |
| 44 | TestH025Fixes | `test_replay_tampered_state_candidate_fingerprint_detected` |  |  | ok |
| 45 | TestH025Fixes | `test_replay_identity_unknown_consistent` |  |  | ok |
| 46 | TestH025Fixes | `test_replay_forged_rejected_batch_disposition_fails_closed` |  |  | ok |
| 47 | TestH025Fixes | `test_replay_tampered_disposition_with_valid_fingerprint_fails_closed` |  |  | ok |
| 48 | TestH025Fixes | `test_replay_trace_missing_entry_fails_closed` |  |  | ok |
| 49 | TestH025Fixes | `test_replay_trace_duplicate_ref_fails_closed` |  |  | ok |
| 50 | TestH025Fixes | `test_replay_trace_out_of_range_ref_fails_closed` |  |  | ok |
| 51 | TestH025Fixes | `test_replay_genuine_rejected_row_with_evidence_passes` |  |  | ok |
| 52 | TestH025Fixes | `test_evidence_read_failure_blocks_dispatch` |  |  | ok |
| 53 | TestH025Fixes | `test_evidence_object_independence` |  |  | ok |
| 54 | TestH025Fixes | `test_replay_malformed_evidence_fails_closed` |  |  | ok |
| 55 | TestH025Fixes | `test_replay_duplicate_evidence_fails_closed` |  |  | ok |
| 56 | TestH025Fixes | `test_replay_bool_record_ref_fails_closed` |  |  | ok |
| 57 | TestH025Fixes | `test_replay_disposition_enum_fails_closed` |  |  | ok |
| 58 | TestH025Fixes | `test_replay_reason_mismatch_fails_closed` |  |  | ok |
| 59 | TestH025Fixes | `test_replay_trace_fingerprint_mismatch_fails_closed` |  |  | ok |
| 60 | TestH025Fixes | `test_replay_identity_ambiguous_consistent` |  |  | ok |
| 61 | TestH025Fixes | `test_commit_dispatch_critical_section` |  |  | ok |
| 62 | TestH025Fixes | `test_jcs_negative_number_vectors` |  |  | ok |
| 63 | TestH025Fixes | `test_replay_missing_rule_candidate_fingerprint_fails_closed` |  |  | ok |
| 64 | TestH025Fixes | `test_replay_missing_identity_row_fingerprint_fails_closed` |  |  | ok |
| 65 | TestH025Fixes | `test_replay_missing_state_candidate_fingerprint_fails_closed` |  |  | ok |
| 66 | TestH025Fixes | `test_replay_rejected_row_without_fingerprint_allowed` |  |  | ok |
| 67 | TestH025Fixes | `test_commit_dispatch_concurrent_workers` |  |  | ok |

合计：67 例，全部 OK。
