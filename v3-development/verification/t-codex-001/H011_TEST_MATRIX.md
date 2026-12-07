# H-011 逐项测试用例矩阵 v2（67 例：输入/预期/定位/复现）

登记：执行 Agent | 2026-12-07 | AST 机械提取 @ `7f4c38fb5966c369261a504b8ff9a449e8614ecb`

**逐例实际结果**：全部 OK（`test_m1_verbose_run_2026-12-07.txt`，退出码 0，67 行逐例 `... ok`）。

**填写规则（诚实标注）**：「类级主题」为类别级预期行为说明（与 H011_TEST_EVIDENCE.md 第 2 节一致，非逐例推测）；test_m1.py 67 例均无 docstring。「输入/预期」列为 **AST 机械提取的事实摘要**（被测调用序列、预期异常类型、断言数量），非人工撰写、非推测；完整输入数据与断言细节以标注的源码方法体为唯一权威来源（符合架构口径：引用源码方法定位，不重复粘贴代码）。复现列在 v3-development/runtime/ 下执行。

| # | 测试类 | 用例（源码定位） | 类级主题 | 被测操作与预期（机械提取） | 实际结果 | 复现 |
|---|---|---|---|---|---|---|
| 1 | TestFingerprint | `test_deterministic` (L83) |  | 断言数≈1 | ok | `test_m1.TestFingerprint.test_deterministic` |
| 2 | TestFingerprint | `test_nfc_equivalence` (L87) |  | 断言数≈2 | ok | `test_m1.TestFingerprint.test_nfc_equivalence` |
| 3 | TestFingerprint | `test_escape_boundaries` (L96) |  | 断言数≈2 | ok | `test_m1.TestFingerprint.test_escape_boundaries` |
| 4 | TestFingerprint | `test_nested_jcs_key_order_utf16` (L103) |  | 断言数≈2 | ok | `test_m1.TestFingerprint.test_nested_jcs_key_order_utf16` |
| 5 | TestFingerprint | `test_number_and_bool_rules` (L113) |  | 断言数≈1 | ok | `test_m1.TestFingerprint.test_number_and_bool_rules` |
| 6 | TestFingerprint | `test_nan_rejected` (L121) |  | 断言数≈1 | ok | `test_m1.TestFingerprint.test_nan_rejected` |
| 7 | TestFingerprint | `test_field_list_fixed_10` (L128) |  | 断言数≈1 | ok | `test_m1.TestFingerprint.test_field_list_fixed_10` |
| 8 | TestFingerprint | `test_payload_byte_comparison_idempotent_vs_collision` (L134) |  | 预期异常: LedgerError；断言数≈4 | ok | `test_m1.TestFingerprint.test_payload_byte_comparison_idempotent_vs_collision` |
| 9 | TestLedger | `test_reject_missing_required` (L148) |  | 预期异常: LedgerError；断言数≈3 | ok | `test_m1.TestLedger.test_reject_missing_required` |
| 10 | TestLedger | `test_reject_state_enum_and_conditional_required` (L156) |  | 预期异常: LedgerError；断言数≈2 | ok | `test_m1.TestLedger.test_reject_state_enum_and_conditional_required` |
| 11 | TestLedger | `test_duplicate_key_nfc_rejected_on_load` (L165) |  | 预期异常: LedgerError；断言数≈1 | ok | `test_m1.TestLedger.test_duplicate_key_nfc_rejected_on_load` |
| 12 | TestLedger | `test_load_verifies_fingerprints` (L181) |  | 预期异常: LedgerError；断言数≈1 | ok | `test_m1.TestLedger.test_load_verifies_fingerprints` |
| 13 | TestRegistryAndRouter | `test_read_rule_latest_effective` (L196) |  | 断言数≈2 | ok | `test_m1.TestRegistryAndRouter.test_read_rule_latest_effective` |
| 14 | TestRegistryAndRouter | `test_future_effective_excluded` (L205) |  | 断言数≈2 | ok | `test_m1.TestRegistryAndRouter.test_future_effective_excluded` |
| 15 | TestRegistryAndRouter | `test_no_rule` (L213) |  | 断言数≈2 | ok | `test_m1.TestRegistryAndRouter.test_no_rule` |
| 16 | TestRegistryAndRouter | `test_happy_path_dispatch` (L220) |  | 断言数≈5 | ok | `test_m1.TestRegistryAndRouter.test_happy_path_dispatch` |
| 17 | TestRegistryAndRouter | `test_identity_unknown_state_row_is_not_registration` (L233) |  | 断言数≈2 | ok | `test_m1.TestRegistryAndRouter.test_identity_unknown_state_row_is_not_registration` |
| 18 | TestRegistryAndRouter | `test_state_unknown_fail_closed` (L243) |  | 断言数≈2 | ok | `test_m1.TestRegistryAndRouter.test_state_unknown_fail_closed` |
| 19 | TestRegistryAndRouter | `test_retired_and_blocked` (L254) |  | 断言数≈2 | ok | `test_m1.TestRegistryAndRouter.test_retired_and_blocked` |
| 20 | TestRegistryAndRouter | `test_capability_mismatch` (L267) |  | 断言数≈1 | ok | `test_m1.TestRegistryAndRouter.test_capability_mismatch` |
| 21 | TestRegistryAndRouter | `test_constraint_conflict_fail_closed` (L274) |  | 断言数≈1 | ok | `test_m1.TestRegistryAndRouter.test_constraint_conflict_fail_closed` |
| 22 | TestRegistryAndRouter | `test_ambiguous_record_fail_closed` (L281) |  | 断言数≈3 | ok | `test_m1.TestRegistryAndRouter.test_ambiguous_record_fail_closed` |
| 23 | TestSnapshotBinding | `test_token_mismatch_read_rejected` (L325) |  | 预期异常: RegistryError；断言数≈2 | ok | `test_m1.TestSnapshotBinding.test_token_mismatch_read_rejected` |
| 24 | TestSnapshotBinding | `test_commit_dispatch_atomic_reject_zero_partial_writes` (L334) |  | 被测调用: commit_dispatch；预期异常: RegistryError；断言数≈4 | ok | `test_m1.TestSnapshotBinding.test_commit_dispatch_atomic_reject_zero_partial_writes` |
| 25 | TestSnapshotBinding | `test_router_retry_recovers_within_limit` (L347) |  | 断言数≈2 | ok | `test_m1.TestSnapshotBinding.test_router_retry_recovers_within_limit` |
| 26 | TestSnapshotBinding | `test_snapshot_unstable_after_retries` (L362) |  | 断言数≈7 | ok | `test_m1.TestSnapshotBinding.test_snapshot_unstable_after_retries` |
| 27 | TestReplay | `test_replay_consistent` (L402) |  | 断言数≈4 | ok | `test_m1.TestReplay.test_replay_consistent` |
| 28 | TestReplay | `test_replay_without_current_ledger` (L410) |  | 断言数≈1 | ok | `test_m1.TestReplay.test_replay_without_current_ledger` |
| 29 | TestReplay | `test_replay_detects_tampered_decision` (L422) |  | 断言数≈3 | ok | `test_m1.TestReplay.test_replay_detects_tampered_decision` |
| 30 | TestReplay | `test_replay_fails_closed_on_unknown_rule_versions` (L431) |  | 断言数≈3 | ok | `test_m1.TestReplay.test_replay_fails_closed_on_unknown_rule_versions` |
| 31 | TestReplay | `test_replay_tampered_candidate_detected` (L439) |  | 断言数≈2 | ok | `test_m1.TestReplay.test_replay_tampered_candidate_detected` |
| 32 | TestReceipts | `test_full_loop_completion` (L451) |  | 断言数≈4 | ok | `test_m1.TestReceipts.test_full_loop_completion` |
| 33 | TestReceipts | `test_ai_cannot_accept` (L466) |  | 预期异常: ValueError；断言数≈1 | ok | `test_m1.TestReceipts.test_ai_cannot_accept` |
| 34 | TestReceipts | `test_records_not_overwritten` (L470) |  | 断言数≈1 | ok | `test_m1.TestReceipts.test_records_not_overwritten` |
| 35 | TestTaskParser | `test_valid_parse` (L480) |  | 断言数≈1 | ok | `test_m1.TestTaskParser.test_valid_parse` |
| 36 | TestTaskParser | `test_missing_and_enum` (L485) |  | 预期异常: ValueError；断言数≈3 | ok | `test_m1.TestTaskParser.test_missing_and_enum` |
| 37 | TestH025Fixes | `test_jcs_es6_number_vectors` (L501) |  | 断言数≈1 | ok | `test_m1.TestH025Fixes.test_jcs_es6_number_vectors` |
| 38 | TestH025Fixes | `test_jcs_non_finite_rejected` (L512) |  | 预期异常: JcsError；断言数≈1 | ok | `test_m1.TestH025Fixes.test_jcs_non_finite_rejected` |
| 39 | TestH025Fixes | `test_rejected_persist_across_restart` (L519) |  | 预期异常: LedgerError；断言数≈5 | ok | `test_m1.TestH025Fixes.test_rejected_persist_across_restart` |
| 40 | TestH025Fixes | `test_rejected_rows_enter_candidate_set_after_restart` (L530) |  | 预期异常: LedgerError；断言数≈2 | ok | `test_m1.TestH025Fixes.test_rejected_rows_enter_candidate_set_after_restart` |
| 41 | TestH025Fixes | `test_nfc_key_collision_rejected` (L544) |  | 预期异常: LedgerError；断言数≈1 | ok | `test_m1.TestH025Fixes.test_nfc_key_collision_rejected` |
| 42 | TestH025Fixes | `test_replay_tampered_state_content_detected` (L551) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_tampered_state_content_detected` |
| 43 | TestH025Fixes | `test_replay_tampered_identity_row_detected` (L562) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_tampered_identity_row_detected` |
| 44 | TestH025Fixes | `test_replay_tampered_state_candidate_fingerprint_detected` (L573) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_replay_tampered_state_candidate_fingerprint_detected` |
| 45 | TestH025Fixes | `test_replay_identity_unknown_consistent` (L584) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_identity_unknown_consistent` |
| 46 | TestH025Fixes | `test_replay_forged_rejected_batch_disposition_fails_closed` (L598) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_forged_rejected_batch_disposition_fails_closed` |
| 47 | TestH025Fixes | `test_replay_tampered_disposition_with_valid_fingerprint_fails_closed` (L614) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_replay_tampered_disposition_with_valid_fingerprint_fails_closed` |
| 48 | TestH025Fixes | `test_replay_trace_missing_entry_fails_closed` (L629) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_trace_missing_entry_fails_closed` |
| 49 | TestH025Fixes | `test_replay_trace_duplicate_ref_fails_closed` (L638) |  | 被测调用: append；断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_trace_duplicate_ref_fails_closed` |
| 50 | TestH025Fixes | `test_replay_trace_out_of_range_ref_fails_closed` (L647) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_replay_trace_out_of_range_ref_fails_closed` |
| 51 | TestH025Fixes | `test_replay_genuine_rejected_row_with_evidence_passes` (L655) |  | 被测调用: append；断言数≈1 | ok | `test_m1.TestH025Fixes.test_replay_genuine_rejected_row_with_evidence_passes` |
| 52 | TestH025Fixes | `test_evidence_read_failure_blocks_dispatch` (L674) |  | 预期异常: RuntimeError；断言数≈2 | ok | `test_m1.TestH025Fixes.test_evidence_read_failure_blocks_dispatch` |
| 53 | TestH025Fixes | `test_evidence_object_independence` (L685) |  | 预期异常: LedgerError；断言数≈5 | ok | `test_m1.TestH025Fixes.test_evidence_object_independence` |
| 54 | TestH025Fixes | `test_replay_malformed_evidence_fails_closed` (L707) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_malformed_evidence_fails_closed` |
| 55 | TestH025Fixes | `test_replay_duplicate_evidence_fails_closed` (L715) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_duplicate_evidence_fails_closed` |
| 56 | TestH025Fixes | `test_replay_bool_record_ref_fails_closed` (L728) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_replay_bool_record_ref_fails_closed` |
| 57 | TestH025Fixes | `test_replay_disposition_enum_fails_closed` (L735) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_replay_disposition_enum_fails_closed` |
| 58 | TestH025Fixes | `test_replay_reason_mismatch_fails_closed` (L742) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_replay_reason_mismatch_fails_closed` |
| 59 | TestH025Fixes | `test_replay_trace_fingerprint_mismatch_fails_closed` (L751) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_trace_fingerprint_mismatch_fails_closed` |
| 60 | TestH025Fixes | `test_replay_identity_ambiguous_consistent` (L762) |  | 断言数≈5 | ok | `test_m1.TestH025Fixes.test_replay_identity_ambiguous_consistent` |
| 61 | TestH025Fixes | `test_commit_dispatch_critical_section` (L777) |  | 被测调用: commit_dispatch；断言数≈3 | ok | `test_m1.TestH025Fixes.test_commit_dispatch_critical_section` |
| 62 | TestH025Fixes | `test_jcs_negative_number_vectors` (L797) |  | 断言数≈2 | ok | `test_m1.TestH025Fixes.test_jcs_negative_number_vectors` |
| 63 | TestH025Fixes | `test_replay_missing_rule_candidate_fingerprint_fails_closed` (L817) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_missing_rule_candidate_fingerprint_fails_closed` |
| 64 | TestH025Fixes | `test_replay_missing_identity_row_fingerprint_fails_closed` (L826) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_missing_identity_row_fingerprint_fails_closed` |
| 65 | TestH025Fixes | `test_replay_missing_state_candidate_fingerprint_fails_closed` (L834) |  | 断言数≈3 | ok | `test_m1.TestH025Fixes.test_replay_missing_state_candidate_fingerprint_fails_closed` |
| 66 | TestH025Fixes | `test_replay_rejected_row_without_fingerprint_allowed` (L843) |  | 被测调用: append；断言数≈1 | ok | `test_m1.TestH025Fixes.test_replay_rejected_row_without_fingerprint_allowed` |
| 67 | TestH025Fixes | `test_commit_dispatch_concurrent_workers` (L861) |  | 被测调用: commit_dispatch；断言数≈4 | ok | `test_m1.TestH025Fixes.test_commit_dispatch_concurrent_workers` |

合计：67 例，全部 OK。
