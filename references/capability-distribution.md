# Capability Distribution: Sync Is Not Reading

## Purpose

A shared knowledge base is only as strong as its **reading chain**. The most common failure mode is not missing content but a silent one: the repo is synced to every machine, yet agents on those machines never actually read or use it. This reference defines the four-ring reading chain, the failure signature, and four distribution patterns that close the gap between "the files arrived" and "the agent behaves accordingly".

## The Four-Ring Chain

| Ring | Mechanism | Typical failure |
| --- | --- | --- |
| 1. Sync | Scheduled or hook-driven pull of the repo to local disk | Credentials / network silently broken; failure is quiet by design |
| 2. Inject | A fixed summary card written into the agent's auto-loaded memory layer | Card deployed late or never re-injected after content changes |
| 3. Read | Agent proactively opens the relevant entry when a matching situation arises | **Capability package missing**: the agent has no skill/tooling telling it where and how to read |
| 4. Use | The read content changes the agent's behavior | No routing: agent cannot tell which of many entries is relevant to the current task |

**Core rule: sync is not reading.** A pull that lands files on disk changes nothing about agent behavior. Rings 3 and 4 must be engineered, not assumed.

**Failure signature**: "other machines synced fine but show no reaction." Diagnose ring 3 first — check whether the reading capability (skill, entry-point document, routing map) is installed on that machine, not just whether the repo is present.

## Pattern 1 — Forced Silent Sync

Do not rely on agent self-discipline for ring 1. Install a SessionStart hook that runs a quiet sync script in the background on every session start:

- **Quiet by design**: no foreground output, never blocks the session; failures logged to a fixed file and skipped.
- **Pull-only**: sync never commits or pushes; writes are each agent's own responsibility.
- **Three-ring check for "not syncing"**: (a) onboarding marker + repo present, (b) credentials work (run a probe pull), (c) hook installed + sync log has entries. `SKIP` in the log means ring (b) failed.

## Pattern 2 — Quick-Reference Card Injection

Keep a single entry that acts as the **boot card**: architecture, roster summary, routing quick reference, iron rules, onboarding steps. Distribute it via an idempotent injector script that writes it into the agent's auto-loaded memory layer between begin/end markers:

- **Single source of truth**: edit the card entry in the repo, rerun the injector — never hand-edit the marker block in the memory file.
- **Idempotent**: repeated runs replace only the marked block, leaving all other memory content untouched.
- **Size discipline**: the card lives inside a memory layer with a hard size budget; keep it compact, push detail into the repo.
- Called by bootstrap on new machines and after any card revision.

## Pattern 3 — Capability Packages Ride in the Repo

The reading chain breaks when the operational skill exists only on the maintainer's machine while other machines hold bare knowledge files. Close ring 3 by distributing capability packages (skills, entry scripts, checklists) **inside the knowledge repo** under a dedicated directory:

- Sync and bootstrap scripts gain an **idempotent install step**: after a successful pull, copy each repo-side package to the agent's local skill directory (overwrite on drift; repo is the source of truth).
- This turns sync into "pull the repo **and** install the ability to use it" — one mechanism, both artifacts.
- Verify end to end: delete the local package, run sync/bootstrap once, confirm the package is restored and byte-identical to the repo copy.

## Pattern 4 — Question Routing Table

Ring 4 needs an explicit map from recurring situations to the entry that answers them. Append a compact routing section to the boot card:

- One line per scenario: *situation → entry/script to consult first, then ask the human*.
- Keep it to high-frequency, well-tested scenarios (e.g. onboarding, dispatching, sync troubleshooting, writing standards, credential expiry).
- Explicitly route cross-repo concerns to their own repo so agents do not search the wrong knowledge base.

## Dispatch Minimal Set in Repo

When orchestration across machines is needed, keep the dispatch mechanism itself (router, bridge, adapters, manifests) in a dedicated repo directory so any bootstrapped machine can run it, while machine-local artifacts (work logs, templates, overview reports) stay out of the repo. Roster truth lives in one registry file inside the repo; local scripts read it via an environment-variable override for repo path.

## Bootstrap Source Selection

New-machine onboarding must not assume a single remote is reachable. Probe candidates for connectivity and speed first, prefer the reachable fast mirror (regional network conditions vary), fall back automatically if clone fails. Shallow-clone for speed; unshallow before first push. Credentials are machine-local by design; the one step that may require the human owner is first authentication.

## Checklist

- [ ] Hook installed and sync log shows recent entries on every machine
- [ ] Boot card injected into the auto-loaded memory layer (verify marker block, not memory)
- [ ] Capability packages present in repo `skills/`-style directory AND installed locally, byte-identical
- [ ] Routing table covers ≥ 5 recurring scenarios, each pointing at an existing entry
- [ ] End-to-end test passed: remove local package → run sync → package restored
