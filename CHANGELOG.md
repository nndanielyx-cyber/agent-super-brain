# Changelog

All notable changes to this skill are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Version scheme: `vMAJOR.MINOR.PATCH`
- **MAJOR**: incompatible changes to directory structure, core workflow, or template format — migration required.
- **MINOR**: backward-compatible additions (new reference, script, template, checklist item).
- **PATCH**: backward-compatible corrections (typos, wording, non-functional fixes).

Each release entry records: version, date, type, changes, impact, migration. Entries are appended in reverse-chronological order; historical entries are never removed or overwritten.

---

## [v2.6.0] - 2026-12-17

- **Type**: MINOR (backward-compatible addition; no template, directory, or exit-code change)
- **Changes**: Device register in `references/device-identity-and-convergence.md` gains a **call sign** field: the human-assigned nickname used in conversation (ordinal nicknames acceptable), recorded the day it was decided, and strictly separated from technical identity — call signs are for conversation only and never appear in git remotes, credential paths, registry keys, or script-parsed fields. Machine characteristics (OS, observed role, quirks) stay in `role` / `proven capabilities`; unobserved characteristics remain blank rather than guessed. `SKILL.md`: version anchor moved to v2.6.0, description extended.
- **Impact**: None for behavior or existing installations. Registers without call signs are unaffected; adding the column is append-only.
- **Motivation**: Field observation 2026-12-17 — a multi-device deployment where conversation nicknames for machines were settled verbally but never registered, causing agents to confuse the human owner's appellation with a machine's nickname.

## [v2.5.0] - 2026-12-17

- **Type**: MINOR (backward-compatible addition; no template, directory, or exit-code change)
- **Changes**: Added `references/capability-distribution.md`: the four-ring reading chain (sync / inject / read / use) with the core rule that **sync is not reading**, and the failure signature "repos synced on all machines but agents show no reaction"; four distribution patterns — forced silent sync (hook-driven, pull-only, fail-silent, three-ring checklist), quick-reference card injection (single source of truth + idempotent marker-block injector into the auto-loaded memory layer, size-disciplined), capability packages riding in the repo (sync/bootstrap scripts gain an idempotent install step so the ability to read travels with the content; end-to-end acceptance = delete local package, resync, package restored byte-identical), and a question routing table (situation → entry to consult before asking the human); plus dispatch minimal set in-repo distribution and bootstrap source selection (probe connectivity, prefer reachable fast mirror, shallow clone with unshallow before push). `SKILL.md`: version anchor moved to v2.5.0; new optional Step 13 and resource entry added. `README.md`: directory table and version schedule extended.
- **Impact**: None for behavior or existing installations. Purely additive: single-machine knowledge bases unaffected; multi-machine deployments that already install skills manually gain an automatable pattern.
- **Motivation**: Field failure observed 2026-12-17 — a multi-machine deployment where every machine held a fully synced knowledge repo yet agents on non-maintainer machines never consulted it, because the operational capability package existed only on the maintainer's machine and no routing told agents which entry to read.

## [v2.4.0] - 2026-12-09

- **Type**: MINOR (backward-compatible addition; no template, directory, or exit-code change)
- **Changes**: Added `references/platform-adapters.md`: the platform adapter registry — three adapter tiers (coding-type / conversational-type / knowledge-base-type) sharing one unchangeable kernel and one content package; a four-field per-platform onboarding declaration (`tier | ledger-verified version | gate | registration`) with dual-track version annotation and no version skipping; two verifiable C-tier admission statements (no copying or building a second authority; connector write surfaces sealed by default); the eight-probe acceptance set with per-tier extras and a tier-sequencing baseline. `SKILL.md`: version anchor moved to v2.4.0; new optional Step 12 and resource entry added. `README.md`: directory table and version schedule extended.
- **Impact**: None for behavior or existing installations. Purely additive: agents that never onboard new platforms are unaffected.
- **Migration**: None.

## [v2.3.0] - 2026-12-07

- **Type**: MINOR (backward-compatible addition; no template, directory, or exit-code change)
- **Changes**: Added `references/agent-orchestration.md`: the collaboration runtime layer of the orchestration system — three-layer boundary (knowledge governance / unified protocol / orchestration runtime), AI identity registration via append-only ledgers (states `idle` / `working` / `blocked` / `retired`), task-routing registration, arbitration rules reusing the five-tier authority order, receipt-based task closure, and resource-constraint principles. `SKILL.md`: version anchor moved to v2.3.0; resource list extended with the new reference. `README.md`: version schedule extended through v2.3.0 and the directory table now lists all references.
- **Impact**: None for behavior or existing installations. Purely additive: agents that never orchestrate multiple AIs are unaffected.
- **Migration**: None.

## [v2.2.2] - 2026-12-05

- **Type**: PATCH (brand naming only; no behavior, structure, or template change)
- **Changes**:
  - Public English brand name **BrainHub** is now shown in the skill's `description` and document title, and in `README.md`'s opening line. Brain = thinking and learning; Hub = the central hub that multiple Agents share.
  - The technical identifier `name: agent-super-brain` is intentionally unchanged — changing it would break skill loading.
- **Impact**: None for behavior or existing installations. This is a naming/clarity release; no workflows, scripts, templates, or exit codes changed.
- **Migration**: None.

## [v2.2.1] - 2026-12-04

- **Type**: PATCH (backward-compatible correctness fixes; no template, directory, or advertised feature-surface change)
- **Changes**:
  - `scripts/deliver_shard.py`: repeat-batch guard — redelivering the same batch with unchanged content stays idempotent (recovery case), but changed fingerprints or dedup keys are refused with exit code 3 and a prompt to use a new batch number. Previously the same batch number silently overwrote the local delivery record, hiding drift from what was already uploaded.
  - `scripts/merge_shards.py`: added an exclusive file lock (`fcntl.flock`) around the whole ledger read-modify-write-receipt path. Two concurrent mergers previously computed the same next line id and both wrote `W-001`; serialization keeps line ids unique. The shared store has no compare-and-swap, so the local merger supplies the guarantee.
  - `scripts/merge_shards.py`: added `repair_pending_receipts()` — when a merge reached the ledger but the receipt write failed, the delivery record stayed unmerged and a replay wrote no rows (idempotent skip), leaving the state permanently inconsistent. The repair maps ledger rows back by fingerprint (or dedup key), writes the missing receipt, marks the record merged, and tags `receipt_repaired`. Conflict-pending and resolved records are excluded so their intentionally-unmerged state is preserved. Repair runs only under `--apply`; dry runs remain read-only.
- **Impact**: None for normal single-process flows. Exit code 3 is newly used for changed-content redelivery; existing 0/1/2 semantics are unchanged.
- **Migration**: None. Optional: run the merger with `--receipt` on an existing manifest to heal any historic "merged in ledger but receipt missing" entries.

## [v2.2.0] - 2026-12-04

- **Type**: MINOR (backward-compatible additions; no template or directory format changed)
- **Changes**: Internal maintenance release. No user-visible feature changes.
- **Impact**: None for existing users.
- **Migration**: None.

## [v2.1.0] - 2026-12-03

- **Type**: MINOR (backward-compatible additions; no template or directory format changed)
- **Changes**:
  - Added `references/skill-package-distribution.md`: a skill package is a prompt-injection host, not a passive document. Installing it imports external instructions, widens the approval surface from one tool call to knowledge and documents, and most packages declare no schema. Default position: classify as distribution mirror or reference source, never an arbitration basis; ship method and fictional examples only, never an installable package entity; if a package must be introduced, register it, write down the approval surface and validation boundary, and obtain the library owner's authorization. Detection-layer controls only, not technical isolation.
  - Added `references/illegal-state-ruling.md`: a five-tier normative authority order (live owner instruction > fact baseline > registered authoritative source within its declared domain > reference source > unregistered); illegal-state verdicts including whole-batch refusal with zero rows written; and five catch-up moments T1–T5, where T5 means closing a gap noticed at any moment in the same turn, targeting the library's current state rather than any peer machine's state.
  - `SKILL.md`: version anchor moved to v2.1.0; added optional step 11 (skill-package distribution and ruling boundaries); resource list extended with the two new references.
  - `README.md`: resource table extended with the two new references.
  - Fixed a de-identification leak in `scripts/merge_shards.py`: the default ledger path was a real internal entry name; it is now a neutral placeholder. No behaviour change — callers pass `--ledger` explicitly.
- **Impact**: No breaking change. Existing libraries, templates, and scripts keep working. Teams that install external skill packages now have an explicit review checklist and a written authority order for illegal states.
- **Migration**: None required. Optional: review any existing external skill packages against the new checklist, and record the approval surface where one was never written down.
- **Scope boundary**: Method, templates, and fictional examples only. No real identity, library ID, path, credential, project, decision ID, or private convention.
- **Artifacts**: `agent-super-brain-v2.1.0.zip`

---

## [v2.0.0] - 2026-12-03

- **Type**: MAJOR (breaking change to the external-object workflow)
- **Changes**:
  - **The external-object workflow changed.** The old workflow was "connect it and start citing it". From v2.0.0 it is "**decide what role it plays before you cite it**". Every external source now gets one role — authoritative source, reference source, or distribution mirror — and a named declared domain, recorded on a registration card before the first citation. A source used before its role is defined cannot be arbitrated later, and nothing reports it.
  - Added `references/cross-domain-arbitration.md`: one authoritative brain per account domain (everything else is a projection or an index, never a second copy); the three roles and what each may be used for; the five-tier arbitration order, with the user's live instruction first and unregistered sources last; per-question authority (a source whose declared domain does not cover the question drops a tier); the tie rule — if two sources cannot be separated, record the disagreement instead of picking one; the three-element cross-domain citation format; the four-step onboarding protocol with the credential-form and data-purity rules.
  - Added `references/device-identity-and-convergence.md`: the device register (six fields, append-only, proven capabilities only — `unverified` otherwise), and four judgements W1–W4 that turn "only the maintainer writes the authoritative documents" from a convention into something checkable. Two details are load-bearing: rollback is verified by **content fingerprint**, never by version counter or media id, because restoring a document necessarily changes both; and the rollback case that matters is the one where the writing machine holds **no local copy** — it must fetch the known-good original from the shared store. Includes the rollback drill, the continuous-detection signals, and an explicit note that these are detection-layer controls, not technical isolation.
  - Added `references/scenarios-and-execution-surface.md`: single-point scenarios as the unit of real-world integration (one sensor, one decision rule, one action), with the probe-before-you-choose discipline and the rule that an absent capability is a boundary rather than a blocker; the execution whitelist with reversibility as the admission criterion; the line that **a reading reports change and never directly produces an action**; the zero-gate guard placed in the tool rather than in a convention; separation of acting from recording; the rule that decision rules must have a source in the shared brain (reuse an existing exit-code contract; prefer delta-over-previous-snapshot over an invented absolute threshold); and the rule against collecting user content.
  - Added `references/code-distribution.md`: code that travels through a document store arrives broken, because the store renders markdown and rendering eats indentation and module markers. The file uploads successfully and still does not run. The method: base64 payloads one per line, each block line carrying a resource id, a sequence number and a payload checksum, with three levels of verification (per block, per file, executable) and no partial file written on failure. Includes the self-reference trap — an artifact containing a digest of itself cannot be self-verifying.
  - Added `scripts/scenario_probe.py`: the reference implementation of the single-point pattern — read-only sensing across six machine-state sensors, delta comparison against the previous snapshot using the shared five-verdict exit-code contract, a three-action whitelist (notification, append-only snapshot, dry run), the zero-gate guard, and separation of `act` from `snapshot`. Verified end to end: a first reading returns verdict 3, a load spike returns verdict 1, and the guard refuses with exit code 2 when the write target matches the protected document set.
  - Added `assets/external-object-card.md`: the registration card template — role and declared domain, the truth-ownership block, the four protocol steps with their evidence, the execution surface table, and an honesty boundary that a card does not mean the layer is complete.
  - `SKILL.md`: version anchor moved to v2.0.0; two new workflow steps (external-object onboarding, multi-device convergence and single-point scenarios); core boundary 5 added — external objects are positioned before they are cited; resource list extended with the four new references, the new script, and the new asset.
- **Impact**: **Breaking, for anyone who connects external knowledge.** A shared brain that followed the old flow now has citations whose authority is undefined: two agents can quote the same external fact, one treating it as settled and the other as a lead, with no way to settle it. Migrating means going back through every connected source, assigning it a role and a domain, and recording it on a registration card. Sources already cited without a card are, in the new model, tier 5 — not citable until registered. Existing method, templates and scripts are unchanged; the earlier five documents are untouched and no template format changed.
- **Migration**: (1) List every external source currently cited. (2) For each, assign one role and a named declared domain; if the domain cannot be named, it is a reference source. (3) Record each on the registration card template and file it as a business-layer entry. (4) Add the arbitration tier to the entry, and update the baseline so conflicts resolve by tier instead of by whoever read it first. (5) If sources are copied into the library, move them to pointers — the library holds the pointer and the resolution, not the content. (6) For multi-machine setups, add the device register and the four judgements; confirm a rollback drill has been run, including the no-local-copy case.
- **Scope boundary**: Method, templates and parameterised tooling only. No real knowledge-base content, no real entry or decision identifiers, no real library or account identifiers, no real paths, no credentials, no real device or project references, and no first-person account of how these rules were arrived at. The new references describe mechanisms and their failure modes; they do not carry the internal history that produced them.
- **Artifacts**: `agent-super-brain-v2.0.0.zip`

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
  - Fixed the batch-anchor comparison in `scripts/watermark.py`. The sort key sliced the first 8 characters of the batch id (`B-20300102-01` → `-2030010`, prefix hyphen included), so two batches from different days produced the same key and only the trailing sequence decided the order. A batch from a later day could therefore be read as the older one, and the watermark would keep reporting a change that was not there. Batch ids are now parsed into (date, sequence) before comparison.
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
| v2.0.0 | 2026-12-03 | **Released** | MAJOR: external-object role assignment before citation; device register and W1–W4 write convergence; single-point scenarios with an execution whitelist; code distribution that survives a document store | The external-object workflow changed: role and declared domain must be settled before the first citation, and unresolved conflicts now have a defined order |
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
