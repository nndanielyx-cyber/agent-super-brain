# Agent Sync-Learning Cadence

A shared knowledge base is a single source of truth: every read returns the current version. "Syncing" therefore does not mean copying files or re-reading everything on a schedule — it means detecting what changed and learning only the delta. This reference gives a layered cadence that keeps agents current with bounded cost.

## 1. Two design principles

1. **No scheduled full re-reads.** Re-reading unchanged documents is waste that grows with library size.
2. **Trigger on change signals.** If nothing changed, learn nothing. If something changed, learn only the changed part.

## 2. Layered cadence

| Layer | Trigger | Frequency | What to learn | Cost |
| --- | --- | --- | --- | --- |
| A · Access | New session or new device connects | Every time, mandatory | The entry guide in full | Fixed, unavoidable |
| B · Task | Each formal task | Every task, on demand | Section index plus only the entries relevant to the task, located by ID | Low |
| C · Change | Any change signal detected (see section 3) | Event-driven, immediate | Only the changed document plus its log line | Lowest, incremental |
| D · Periodic fallback | No change signal, but review threshold elapsed | Weekly (default, configurable) | Terminology table, decision ledger summary, quick-reference index | Low, fixed weekly cost |
| E · Major update | Meta-document version bump / structural update / new top-level decision | Same cycle, immediately | Full changed documents plus self-check and structure reconciliation | High but necessary |

Why "event-driven + weekly fallback" beats "full daily/weekly sweep": full re-read cost grows linearly with the library, while incremental learning depends only on the change volume. The weekly fallback prevents knowledge from quietly going stale when no trigger fires.

## 3. Change signals (low cost first, stop on first hit)

| Order | Signal | Where | Hit condition |
| --- | --- | --- | --- |
| 1 | Version anchor | Top of each meta document (`version: vX.Y`) | Differs from last recorded version |
| 2 | Decision ledger tail | Last row ID in the decision table | ID increased |
| 3 | Change-log tail | Last batch ID / date in the log | Batch ID increased |
| 4 | Structure projection | Component index version fields | Index version lags source documents |
| 5 | Baseline fingerprint (deep) | Baseline verification script | Local authoritative mirror disagrees with published table → treat as a security event, not a normal sync |

Signals 1–4 read only a few lines. Signal 5 is a security check, run only on access self-check or a suspicious event.

## 4. Bounded cost and efficiency targets

| Metric | Target | How to verify |
| --- | --- | --- |
| Per-task extra reading (layer B) | Only task-relevant fragments, never whole-library pulls | Locate by ID; do not fetch everything |
| Change-triggered reading (layer C) | One changed document plus one log line | Stop as soon as a signal hits |
| Periodic fallback (layer D) | At most three summary-level documents weekly | Read summaries, not full bodies |
| Major update response (layer E) | Completed in the same cycle, never deferred | Same cycle as the update workflow |
| Missed-update rate | Zero — every change is caught by a signal | Spot-check: after a change, ask an agent for the latest decision; a wrong answer means sync failed |

## 5. Sync watermark — how each agent stays current independently

Multiple agents connect to the same shared library at different times. If every agent re-derives "did anything change?" from scratch, the work is duplicated and wording drifts. The lightweight solution is a **sync watermark**: each agent remembers how far it has read.

| Watermark anchor | What it records | Where stored | Cost |
| --- | --- | --- | --- |
| Meta version | The `version:` value of each core document | That agent's own session or local memory — **never written to the shared library** | Four short strings |
| Decision watermark | Last decision ID in the decision ledger | Same | One ID |
| Log watermark | Last batch ID in the change log | Same | One batch ID |
| Structure watermark | Version projection in the component index | Same | Four version numbers |

Per-connection steps:

1. Read your own watermark anchors (local only, no network cost).
2. Check the four current values in the change-signal order (section 3) — read a few lines, never pull full documents.
3. Compare: identical → nothing changed, continue the task; any difference → learn only the changed document plus its log line.
4. Advance your own watermark to the new values (still local only; never write back to the shared library).

Why local, not shared: a watermark is an individual reading position. Writing it to the shared library would create single-writer conflicts and changelog noise, and would violate the rule that the business layer holds only long-term information. Individual state belongs on the individual side — that is the lowest-cost, highest-efficiency choice.

Timeliness criteria (verifiable):

| Metric | Criterion | On failure |
| --- | --- | --- |
| Version lag | At most one version behind when answering | Force a change-triggered sync |
| Decision lag | Knows the latest decision ID | Treat as unsynced; catch up that cycle |
| Log lag | Knows the most recent batch ID | Catch up during the weekly fallback |
| Cross-agent consistency | Two agents cite the same decision ID for the same question | Check whether their watermarks are aligned |

Relation to the layered cadence: layers A/B/D/E run as before; **layer C is driven by watermark differences** — a watermark change is the precise trigger, which is what "不定期 but timely" means in practice. Without a watermark, layer C can only guess; with one, it is exact.

## 6. Anti-patterns

- No daily or weekly full re-reads of all meta documents.
- No per-agent local copies treated as the knowledge base.
- No waiting to be told — sync is proactive.
- No answering with old wording after a version change; conflicts follow the arbitrated source of truth.
- No treating a baseline mismatch as a normal update to skip — that is a security event.
- No writing per-agent watermarks into the shared library — individual state belongs on the individual side.
- No re-deriving sync state from scratch every connection — compare your own watermark instead.
