# Device identity and write convergence

> A shared brain that several machines write to needs more than a rule saying "the maintainer
> writes the authoritative documents". It needs the rule to be **checkable**, and it needs a
> device to be a **nameable** participant rather than an anonymous IP.
>
> This document is method only. It names no product, no device, no internal decision number, and
> no real project.

## 1. What "the maintainer writes the rules" leaves open

The classic rule in a multi-agent shared brain is:

> authoritative documents are read-only; only the maintainer writes them.

That rule is necessary and it is not sufficient. Three questions remain unanswered:

1. **Who is the maintainer?** With three machines on one account, every one of them holds the
   same credentials, so "the maintainer" is a name, not an enforceable role.
2. **What does a non-maintainer device actually do?** If the answer is "anything but touch the
   authoritative documents", then a device can still write half the ledger and call it a day.
3. **If something does go wrong, how do you get it back?** "Roll back to the previous version"
   only works on the machine that kept a copy — and the other devices did not.

This document turns those three questions into four judgements that can each be checked.

## 2. The device register

One table, one row per device, and it is the **only** place a device is registered. If a device
appears in two places, the second place will drift.

| Field | What goes in it | What must never go in it |
| --- | --- | --- |
| device id | a stable identifier, unique across the account | a hostname that changes with DHCP |
| **call sign** | the human-assigned nickname used in conversation (ordinal nicknames like "the elder/second/third" are fine); optional, but stable once assigned and recorded the day it was decided | using it as a technical identifier: git remotes, credential paths, registry keys, or any field a script parses |
| role | maintainer session / contributing device | nothing inferred from behaviour |
| onboarded on | the date the device was actually admitted | the date someone planned to admit it |
| **watermark anchor** | the fingerprint of the authoritative entry document the device has actually read | a version number copied from a changelog |
| **proven capabilities** | only capabilities that were **observed to work on that device** | anything plausible, or "should work" |
| credential form | `connector-managed`, `token in <path>` | the credential itself |

A call sign is for **conversation**, not for configuration. Agents may use it to recognize
which machine the human means, but every technical reference resolves through the device id —
nicknames get reassigned, device ids do not. Machine characteristics (OS, observed role, quirks)
belong in `role` and `proven capabilities`, not in the call sign cell; a characteristic that has
not been observed yet stays blank rather than guessed.

### 2.1 The two fields people get wrong

**The watermark anchor.** A device that has read the entry document holds a fingerprint of it. A
device that was merely told which version is current holds a claim, not a fingerprint. The
difference is checkable: the fingerprint either matches the current document or it does not, and
the tool that reads it returns one of five verdicts.

**The proven-capability list.** This is the field that prevents drift into fiction. If a device
has not been observed to run a self-check, the cell says `unverified` — not `probably works`.
An observed capability is written the day it is observed, not when it is expected.

> The single most expensive defect in a shared brain is a capability recorded before it was
> observed. It then gets cited as evidence by everything downstream, and the fiction compounds.

### 2.2 The register is append-only

A device's row is never edited in place. When something changes — a new capability is observed,
the watermark advances — a **new row** is appended. The history of what was known when is then
readable, which is what you need when a failure happens.

## 3. Write convergence: four judgements

These extend "the maintainer writes the rules" from a convention into something checkable.

| # | Judgement | What it means | How it is checked |
| --- | --- | --- | --- |
| **W1** | **Role separation** | Authoritative documents and the shared ledger are written by the maintainer; devices write only their own shard and their own delivery entry | The operator column of every ledger row is attributable to a role |
| **W2** | **Shard exclusivity** | A device writes exactly one local shard file and one delivery entry per batch — never the shared ledger | The shared ledger has no row whose target is another device's shard |
| **W3** | **Content-level verification** | Before and after every write batch, the authoritative documents' fingerprints are recomputed locally and compared | A fingerprint check that must pass; a mismatch pauses the batch |
| **W4** | **Convergence and rollback** | Any write can be reverted to the previous known-good content, and the revert is verified by content, not by version counter | A drill: change something, restore it, confirm the fingerprint returns |

### 3.1 W3 is why the fingerprint is content-level

Version numbers and media ids are **not** reliable rollback evidence. Restoring a document
necessarily produces a new id and a new version — so a rollback verified by "did the id change?"
reports failure on every successful rollback, and one verified by "did the version go down?"
reports success on a rollback that restored the wrong content.

Verify by **content**: recompute the fingerprint of the restored document and compare it to the
fingerprint of the known-good document. Same fingerprint, same content. Nothing else counts.

### 3.2 W4 has two cases, and the second one is the real one

Most write-ups assume the rollback case where the writing machine keeps a local copy of the
authoritative documents. That is the easy case. The hard case is a device that has **no local
copy**:

| Case | Situation | How to roll back |
| --- | --- | --- |
| 1 | the writing machine holds a local authoritative copy | take the original from the local copy, restore, verify by fingerprint |
| 2 | **the writing machine holds no local copy** | fetch the known-good original from the shared store, restore, verify by fingerprint — **not by id or version** |

Case 2 is the one that shows up in practice, and it is the one that proves convergence is real
rather than aspirational. A rule that only works on the machine that already had a copy is not a
convergence rule.

### 3.3 The rollback drill is what makes it credible

Do not conclude that rollback works; **drill it**. Change the content, break the fingerprint,
restore from the known-good original, and confirm the fingerprint returns and the self-check
passes again. A rollback plan that has never been executed is a hypothesis.

### 3.4 What this does not give you

None of the four judgements is a technical permission boundary. They are checkable rules
enforced by a maintainer discipline plus tooling that reports violations. If the platform can
give you real per-role credentials or read-only mounts, use them — but do not describe what you
have as isolation you do not have.

## 4. Detecting a violation continuously

The judgements are only useful if something checks them on a schedule, not only when a human
remembers to look.

| Signal | Catches | Signal quality |
| --- | --- | --- |
| authoritative-document fingerprints recomputed locally | any write to the authoritative set | exact — a mismatch means the content changed |
| the device register read against the tools' own output | a device whose capabilities are claimed but not installed | exact, once the tooling exists |
| the delivery chain checked end to end | a broken handoff that would otherwise be invisible | exact — the chain names the broken link |
| a watermark comparison against the current baseline | a device that has fallen behind without noticing | graded — five verdicts, not a boolean |

Each of these is a **detection** signal. A detection signal turns a convention into something
that fails loudly, which is the difference between a rule and a hope.

## 5. Common mistakes

1. **Treating "the maintainer writes the rules" as the whole control.** It leaves identity,
   device scope and rollback unspecified.
2. **Registering a capability before observing it.** Write `unverified` instead; the fiction
   compounds downstream.
3. **Editing a device row in place.** Append a row; the history of what was known when is
   evidence.
4. **Verifying a rollback by id or version.** Both change on every successful restore; verify by
   content fingerprint.
5. **Skipping the no-local-copy case.** It is the case that actually occurs.
6. **Never drilling the rollback.** An undrilled rollback plan is a hypothesis.
7. **Describing detection-layer controls as technical isolation.** Say what you have.
8. **Checking only at the start of a session.** The checks have to run on a schedule, or they
   only catch what someone was looking for anyway.

## 6. Boundaries

- The device register describes **what was observed**, not what is possible. Nothing here grants
  a device a capability.
- Role separation here is a **maintainer discipline plus detection**, not a permission boundary.
- Watermark comparison answers "is this device current?", never "is this device correct?".
- The judgements assume devices cooperate. A hostile device is outside this method; the
  detection signals exist to notice quickly, not to prevent.
- Rollback restores **content**. It cannot restore intent: if a bad decision was written down
  in several places, restoring one document does not undo the reasoning behind it.
