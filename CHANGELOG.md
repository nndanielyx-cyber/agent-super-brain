# Changelog

All notable changes to this skill are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Version scheme: `vMAJOR.MINOR.PATCH`
- **MAJOR**: incompatible changes to directory structure, core workflow, or template format — migration required.
- **MINOR**: backward-compatible additions (new reference, script, template, checklist item).
- **PATCH**: backward-compatible corrections (typos, wording, non-functional fixes).

Each release entry records: version, date, type, changes, impact, migration. Entries are appended in reverse-chronological order; historical entries are never removed or overwritten.

---

## [v1.0.0] - 2026-12-01

- **Type**: MAJOR (initial public release)
- **Changes**:
  - `SKILL.md` with trigger conditions, scope, and core boundaries.
  - Five reference documents: methodology, meta templates, naming and traceability, update cycle, release checklist.
  - Three parameterized scripts: `selfcheck.py`, `verify_baseline.py`, `cycle.py`.
  - Four asset templates: entry meta, decision row, changelog row, baseline row.
  - `README.md` and MIT `LICENSE`.
- **Impact**: First public version. Provides the full methodology and toolchain for building and maintaining a shared external brain across multiple agents.
- **Migration**: None (first release).
- **Scope boundary (frozen)**: This release contains no real knowledge-base content, no real entry IDs, no real credentials, no product-specific or account-specific information. Public artifacts are methodology, templates, and fictional examples only.
- **Artifacts**: published on two public code-hosting platforms, tag `v1.0.0`, asset `agent-super-brain.zip`. Repository URLs are provided out of band; account identifiers are intentionally omitted from this file.

---

## [v1.2.0] - 2026-12-01

- **Type**: MINOR (backward-compatible addition)
- **Changes**:
  - Added the sync-watermark mechanism to `references/sync-and-versioning.md`: four per-agent anchors (meta version, decision ID, batch ID, structure projection), stored locally and never in the shared library; watermark differences precisely drive change-triggered sync; timeliness criteria and cross-agent consistency checks added.
  - Added two anti-patterns: no per-agent watermark in the shared library, no re-deriving sync state from scratch each connection.
- **Impact**: No breaking change. Existing v1.1.0 users can upgrade by replacing the directory.
- **Migration**: None.
- **Scope boundary**: Methodology only; no internal decision IDs, real paths, credentials, or account-specific conventions.
- **Artifacts**: `agent-super-brain-v1.2.0.zip`

---

## [v1.1.0] - 2026-12-01

- **Type**: MINOR (backward-compatible additions)
- **Changes**:
  - Added `references/versioning.md`: public version boundaries, semantic version rules, three required release artifacts, release-schedule discipline, and release checks.
  - Added this `CHANGELOG.md` with a release schedule table.
  - Added `version:` and `released:` anchors to `SKILL.md` frontmatter.
- **Impact**: No breaking change. Existing v1.0.0 users can upgrade by replacing the directory; no workflow, template, or script behavior changed.
- **Migration**: None.
- **Scope boundary**: Methodology only. No internal decision IDs, real knowledge-base IDs, real paths, credentials, or account-specific conventions are included.
- **Artifacts**: `agent-super-brain-v1.1.0.zip`

---

## [v1.5.2] - 2026-12-02

- **Type**: PATCH (bug fixes)
- **Changes**:
  - `scripts/merge_shards.py` now writes a **conflict receipt** when a merge is refused: the sending device gets an answer instead of silence. The receipt records that nothing was merged and that a human decision is pending.
  - A conflict receipt no longer marks the delivery record as merged — nothing reached the ledger, so the record must not claim otherwise.
  - When the delivery entry has no receipt section, the merger creates a complete one (title, header, separator, receipt) instead of leaving a bare line that renders as nothing.
  - Entries already answered with a conflict receipt are skipped on later runs, so the same conflict is not announced over and over.
  - The receipt section is recognised under either a Chinese or an English heading.
- **Impact**: No breaking change. Merges that succeed behave as before; the difference is that a refused merge now closes the loop with the sender.
- **Migration**: None.
- **Scope boundary**: Bug fixes in tooling only.

---

## [v1.5.1] - 2026-12-02

- **Type**: PATCH (bug fix)
- **Changes**:
  - `scripts/merge_shards.py`: a delivery entry marked as `resolved` is skipped instead of being re-reported as a conflict on every run. A conflict that has already been judged must not keep raising the same alarm.
- **Impact**: No breaking change. Entries that were merged or resolved are left untouched; only the repeat-reporting of judged conflicts stops.
- **Migration**: None.
- **Scope boundary**: Bug fix in tooling only.

---

## [v1.5.0] - 2026-12-02

- **Type**: MINOR (backward-compatible addition)
- **Changes**:
  - Added `scripts/deliver_shard.py`: turns a local shard into a delivery entry with a unique name and a fingerprint manifest, plus a local delivery record.
  - Added `scripts/merge_shards.py`: merges shards into a shared ledger — idempotent, append-only, replayable, auditable, conflicts reported instead of auto-merged, malformed rows rejected.
  - Added `references/multi-device-delivery.md`: the manual for a second machine to contribute to a shared brain, including the per-row fingerprint algorithm and the device-side steps.
- **Impact**: No breaking change. A shared brain can now accept contributions from other machines without any two devices ever writing the same file.
- **Migration**: None.
- **Scope boundary**: Method and tooling only. No account-specific information, no real paths, no real identifiers.

---

## [v1.4.0] - 2026-12-02

- **Type**: MINOR (backward-compatible addition)
- **Changes**:
  - Added the drift check to `scripts/selfcheck.py` (S9, three judgements): every script under `scripts/` must be mentioned in the documentation and every script mentioned in the documentation must exist; the version anchor in `SKILL.md` must equal the newest `CHANGELOG.md` entry; any statement in the documentation that claims a current version must match that anchor.
- **Impact**: No breaking change. The self-check now fails when the skill's own files and its own documentation disagree, which is the failure mode that stays invisible while everything still runs.
- **Migration**: None.
- **Scope boundary**: Methodology and tooling only. No new reference, no content changes, no account-specific information.

---

## [v1.3.1] - 2026-12-02

- **Type**: PATCH (bug fix, no behavior change beyond the fix)
- **Changes**:
  - Fixed the batch-anchor comparison in `scripts/watermark.py`. The sort key sliced the first 8 characters of the batch id (`B-20261202-01` → `-2026120`, prefix hyphen included), so two batches from different days produced the same key and only the trailing sequence decided the order. A batch from a later day could therefore be read as the older one, and the watermark would keep reporting a change that was not there. Batch ids are now parsed into (date, sequence) before comparison.
- **Impact**: The log-batch anchor now resolves to the newest batch across day boundaries. Everything else is unchanged.
- **Migration**: None. Existing watermark files stay valid; delete and re-create one with `onboard` if its stored batch anchor is stale.
- **Scope boundary**: Bug fix only. No new feature, no new reference, no content changes.

---

## [v1.3.0] - 2026-12-02

- **Type**: MINOR (backward-compatible addition)
- **Changes**:
  - Added `scripts/watermark.py`: the sync watermark as an executable state machine. Six subcommands (`snapshot` / `check` / `onboard` / `advance` / `init` / `verify`) and six exit codes (`0` in sync, `1` changes detected, `2` missing or invalid, `3` ahead of the library, `4` far behind, `5` onboarding proof rejected). Read-only towards the shared library; writes only an individual-side file.
  - `references/sync-and-versioning.md` section 5.1 documents the subcommands, the exit-code contract, and the two properties that matter (read-only checks, never writing the library); section 5.2 documents proof of onboarding and why a reset command is not proof of reading.
  - Added three anti-patterns: no first watermark created by a reset command, no eyeballing a "far behind" verdict, no continuing work after an "ahead of library" verdict.
- **Impact**: No breaking change. The watermark is now checkable by a party other than the agent that wrote it, so "I already synced" stops being a self-report. Existing v1.2.0 watermarks still parse; the new `guide{version, sha16, bytes}` block is optional but marks a watermark as proven.
- **Migration**: None required. To gain the reading-proof property, re-run `onboard` once with the current entry-guide fingerprint.
- **Scope boundary**: Methodology and parameterized tooling only. No real knowledge-base content, no real entry IDs, no real paths, no credentials, no account-specific conventions.
- **Artifacts**: `agent-super-brain-v1.3.0.zip`

---

## Release schedule

Dates are targets, not commitments. A version is published only after verification (sanitization scan, tool tests, and a full update cycle) passes. Historical entries stay in this file.

| Version | Date | Status | Content boundary | Trigger |
| --- | --- | --- | --- | --- |
| v1.0.0 | 2026-12-01 | **Released — frozen** | Core methodology, templates, self-check, baseline verification, five-stage update cycle | Initial public release |
| v1.1.0 | 2026-12-01 | **Released — frozen** | Added version boundaries and release workflow reference, CHANGELOG, and version anchors | Requirement to keep all agents' knowledge current without overhead, and to make public version boundaries explicit |
| v1.2.0 | 2026-12-01 | **Released — frozen** | Added sync-watermark mechanism for per-agent incremental learning and timeliness | Requirement that different agents under one brain each get the latest content with minimal impact and maximum efficiency |
| v1.5.2 | 2026-12-02 | **Released** | `merge_shards.py`: conflict receipts, complete receipt sections, no repeat announcements, bilingual section headings | A refused merge still owes the sender an answer |
| v1.5.1 | 2026-12-02 | **Released** | `merge_shards.py`: skip entries already marked resolved, so a judged conflict stops re-reporting on every run | A conflict that has been judged should stay judged |
| v1.5.0 | 2026-12-02 | **Released** | Added multi-device contribution: `scripts/deliver_shard.py`, `scripts/merge_shards.py`, `references/multi-device-delivery.md` | A shared brain that only one machine can write to is a single brain with extra steps |
| v1.4.0 | 2026-12-02 | **Released** | Added the drift check (S9) to `scripts/selfcheck.py`: script inventory, version anchor and current-version statements must match the documentation | Requirement that "the docs match the tools" be a machine check rather than a manual review |
| v1.3.1 | 2026-12-02 | **Released** | PATCH: fixed cross-day batch-anchor comparison in `scripts/watermark.py` | Defect found while verifying the watermark against a live library: the batch anchor reported an older batch than the one actually recorded |
| v1.3.0 | 2026-12-02 | **Released** | Verifiable sync watermark: executable script, exit-code contract, onboarding proof | Requirement that "already synced" be checkable rather than self-reported, and that a new device cannot self-certify without reading |
| Later | As needed | Undefined | MINOR only for real methodology additions; PATCH for corrections; MAJOR only for incompatible restructuring | Driven by verified capability increments, not by version numbering for its own sake |

When a future version is published: change its status to `Released`, replace the target date with the actual date, append artifact links, and add its entry above the schedule table. Do not rewrite earlier entries.
