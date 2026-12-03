# Illegal States, Normative Authority, and Immediate Catch-up

> Scope: method and templates only. No real decision IDs, batch numbers, datetime,
> project names, or private conventions appear here.

## 1. Why an explicit ruling is needed

Two failure modes recur in shared brains:

- **Authority drift.** A conflicting instruction is written somewhere that looks
  authoritative but is not. Without a written hierarchy, the agent that reads it last
  wins, and the result cannot be reproduced.
- **Illegal state accepted silently.** A record carries a status value that was never
  defined, or a state transition that is not permitted. If it is neither rejected nor
  reported, later readers treat it as fact.

A written hierarchy plus a fixed illegal-state verdict turns both from judgement calls
into checkable facts.

## 2. Normative authority order (highest first)

| Tier | Source | Rule |
| --- | --- | --- |
| 1 | The library owner's live instruction | Overrides every stored document, but must be recorded afterwards |
| 2 | The fact-baseline / terminology document | Authoritative for definitions and constants |
| 3 | The registered authoritative source, inside its declared domain only | Outside that domain it drops a tier |
| 4 | Reference sources and distribution mirrors | Leads only, never an arbitration basis |
| 5 | Unregistered sources | Not admissible until registered |

When two sources cannot be separated, **record the disagreement** instead of picking
one. Do not silently promote a source to break a tie.

## 3. Illegal-state verdicts

| Situation | Verdict | Action |
| --- | --- | --- |
| Status value not in the legal set | Reject the whole record, not just the bad field | Report the offending value; do not write a partial row |
| Undeclared actor writes the authoritative document | Reject with a specific exit code | Keep the original untouched; report who attempted it |
| A wrong verdict was already recorded | Do not add another row claiming the same thing | Write a new ruling row that explicitly supersedes the earlier one; leave history intact |
| A merge batch contains one illegal row | Refuse the whole batch | Zero rows written; fix the source shard and resubmit |

The last rule is load-bearing: partial merges leave the ledger in a state no replay can
reproduce.

## 4. Five catch-up moments

| Moment | Who | Trigger | Done when |
| --- | --- | --- | --- |
| T1 source advance | Maintainer | Library changed | Own watermark advanced and verified |
| T2 onboarding | New agent | First contact | Reading proof submitted, watermark created |
| T3 task start | Every agent | Before each task | Check is zero, or delta learned in the same turn |
| T4 periodic fallback | Every agent | Weekly sweep | Full check passes |
| T5 immediate catch-up | Every agent | A gap is noticed at any moment | Same-turn catch-up to current library state |

T3 prevents drift before work; T5 handles the gap noticed *during* work. T5 has no
waiting period: do not defer to the next task, do not accumulate gaps into a batch.
The target is always the library's current state, never a particular machine's state —
a peer machine may itself be behind.

## 5. Severity of a gap

- Ordinary delta: one minor version or fewer, fewer than three decisions → learn incrementally.
- Forced catch-up: more than one minor version, or three or more decisions → full guided onboarding.
- Ahead of the library: treat as a forged watermark or a rolled-back library, escalate as a security event.

## 6. Anti-patterns

- "The maintainer owns the baseline, so peers should sync to the maintainer's machine." — no, the target is the library.
- "I'll catch up at the next checkpoint." — that is T3 thinking applied to a T5 situation.
- "One bad row out of ten is fine." — the whole batch is refused until the source is fixed.
