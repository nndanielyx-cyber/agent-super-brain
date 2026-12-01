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

## 5. Anti-patterns

- No daily or weekly full re-reads of all meta documents.
- No per-agent local copies treated as the knowledge base.
- No waiting to be told — sync is proactive.
- No answering with old wording after a version change; conflicts follow the arbitrated source of truth.
- No treating a baseline mismatch as a normal update to skip — that is a security event.
