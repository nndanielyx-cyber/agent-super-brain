# Single-point scenarios and the execution surface

> Two ideas that belong together. A **single-point scenario** is the smallest unit of real-world
> integration: one sensor, one decision rule, one action, running end to end. The **execution
> surface** is the set of actions that scenario is allowed to trigger — and the rules that keep
> that set small, explicit and reversible.
>
> This document is method only. It names no product, no platform, no internal decision number,
> and no real project.

## 1. Start with one point, not with a layer

A shared brain that connects to "the physical world" sounds like a category. It is not. It is a
series of single points, and each point is small enough to be falsified.

| Too big to verify | Small enough to verify |
| --- | --- |
| "connect to smart home" | "read the power state of one machine, and notify when it changes" |
| "sense the environment" | "read six system sensors, and report the deltas" |
| "control the device fleet" | "one device, one command, one rollback" |

The reason to insist on one point is not caution. It is that **a single point produces evidence,
and a category produces assertions**. One point that runs end to end teaches you what the
interface really returns, what the failure modes are, and which parts of the plan were fiction.

### 1.1 Pick the point by probing, not by preferring

Before choosing a scenario, probe what is actually reachable. The honest answer is often much
narrower than the ambition, and the narrow answer is the one you can build on.

| Probe | What it tells you |
| --- | --- |
| which sensors exist and return real values | the sensing surface |
| which actuators are installed and have a live peer | the execution surface |
| whether a remote peer is online right now | whether cross-machine action is even testable |
| whether a display or a capture device is usable | whether the "obvious" sensor is available at all |

Probing before choosing has a second benefit: **the exclusions become part of the record**. A
scenario chosen after a probe can say what it deliberately did not cover and why. A scenario
chosen by preference cannot.

### 1.2 A missing capability is not a blocker, it is a boundary

When the hardware is not present, the scope says so. "The sensor for this scenario is not
connected, so this scenario covers the system-level state instead" is a legitimate, complete,
verifiable statement. "We will integrate the sensor later" is not — it is a promise with no
evidence behind it.

## 2. The four steps of a scenario

A scenario is onboarded by the same four-step protocol used for external knowledge, because the
failure modes are identical: an object used before its role is defined cannot be arbitrated
later.

| Step | What happens | Evidence |
| --- | --- | --- |
| **1. Discover** | Real calls against the real surface; record what actually came back | The calls and their outputs |
| **2. Register** | Role, declared domain, scope limits, entry points, credential *shape* | The registration card |
| **3. Map** | Where it sits in the structure and in the arbitration order | The mapping |
| **4. Verify** | Re-run discovery; confirm the role resolves; confirm the scenario reproduces | The verification output |

### 2.1 What a registration card for a scenario must contain

- **role** — authoritative / reference / mirror, per the cross-domain arbitration rules;
- **declared domain** — the subject area over which this scenario is the authority;
- **scope limit** — what may be claimed from it;
- **out-of-scope** — what it says nothing about (usually: any other machine, any other device);
- **the sensing surface** — which reads, with their sources;
- **the execution surface** — which actions, from the whitelist (§3);
- **credential form** — never the credential.

### 2.2 The role for a scenario you built yourself

A scenario you implemented on your own machine is **authoritative within its own domain** — for
its own execution facts and its own readings. It is authoritative about *itself*, and about
nothing else. It is not authoritative about other machines, other devices, or anything it has
not measured.

## 3. The execution surface: a whitelist, and nothing else

Once a scenario may trigger actions, the actions become the risk. The rule is deliberately
narrow.

### 3.1 The whitelist

Only listed actions may be triggered. Everything else is refused.

| Allowed action | Reversibility | Notes |
| --- | --- | --- |
| **notification** | momentary, dismissible | the default first action; nothing persists |
| **append-only record** | append-only, history retrievable | recording a reading; never overwrites |
| **dry run** | no side effect at all | the default when you are not sure |
| anything else | — | **not permitted** |

### 3.2 Every allowed action must be reversible

Reversibility is the admission criterion, not a nice-to-have. If a candidate action cannot be
undone, it does not go on the list — the list stays short because the constraint is high, and
the shortness is the point.

### 3.3 Readings report, they do not act

This is the single most important line in the document:

> **A sensor reading produces a *report of change*. It never directly produces an *action*.**

The reading goes to the decision layer. The decision layer decides whether anything should
happen, using rules that exist in the shared brain. The action layer then executes **only what
the whitelist permits**.

The reason is that a reading is a fact, and a fact does not know its own consequences. If
readings could trigger actions directly, every threshold would live in code instead of in the
governed baseline, and every threshold would be invisible to review. Keeping the layers apart
means the thresholds are reviewable, and the actions are auditable.

### 3.4 The zero-gate guard

The read-only documents in the shared brain must never be writable by a scenario. Put this in
the tool, not in a convention:

- the tool checks its own write targets before acting;
- a target matching the authoritative set or the entry set is **refused**, with a distinct exit
  code;
- the refusal is a hard stop, not a warning.

A convention can be forgotten. A guard that refuses is not.

### 3.5 Execution and recording are separate responsibilities

The component that **acts** does not **record**. The component that records does not act. This
keeps a single code path from both causing an effect and writing down the story of that effect —
which is how evidence stops matching reality.

### 3.6 Do not collect what the user did not offer

The sensing surface reads machine state. It does not read the user's microphone, camera, or
screen. If a display is probed at all, only its **availability** is recorded — a boolean — and
any temporary probe artefact is deleted immediately.

A physical integration that starts collecting user content stops being an infrastructure
component and becomes a surveillance component, and that transition should be a deliberate,
separate decision.

## 4. Decision rules must have a source in the shared brain

A scenario's decision layer may not invent thresholds. This is the rule that keeps a physical
integration from drifting into a private configuration.

| Rule type | Where it comes from |
| --- | --- |
| state-type | an existing exit-code contract in the shared brain, reused rather than redefined |
| trend-type | **the delta against the previous snapshot** — no absolute threshold needed |
| guard-type | the zero-gate rule itself, already written down |
| absolute threshold | **only if the maintainer set it, or it came from long-run statistics** |

The trend-type rule is the useful one: comparing against the last recorded state needs no
invented number, so it works on the first day with no tuning. An absolute threshold that an
agent chose for itself is a number nobody reviewed, in a place nobody looks.

### 4.1 The exit-code contract, reused

If the shared brain already defines an outcome vocabulary — in the internal case, five verdicts
covering "consistent", "changed", "invalid", "ahead", "far behind" — then a scenario's decision
layer should **reuse that vocabulary** rather than define its own. A shared vocabulary means the
same word means the same thing across the whole brain, including the parts that have nothing to
do with physical integration.

## 5. Recording the readings without polluting the brain

| Goes into the brain | Stays on the machine |
| --- | --- |
| which sensors are read, and from where | the readings themselves |
| the decision rules, with their sources | the snapshot history |
| the execution whitelist | temporary artefacts |
| the role, domain, and scope limits | |

Readings are appended to a local, append-only file. The brain records **where the readings
live and how to reproduce them**, not the readings themselves. This is the same purity rule that
applies to external knowledge: the brain holds pointers and rules, not a second copy of the
world.

## 6. Common mistakes

1. **Choosing a scenario by ambition instead of by probe.** The narrow reachable surface is the
   one that can be verified.
2. **Letting readings trigger actions directly.** Thresholds then live in code, invisible to
   review.
3. **Letting the agent pick the thresholds.** An unreviewed number in an unreviewed place.
4. **Putting anything irreversible on the whitelist.** The list stays short because the
   constraint is high.
5. **Relying on a convention to protect the read-only documents.** Put the refusal in the tool.
6. **Letting one component both act and record.** Evidence stops matching reality.
7. **Collecting user content "while we are at it".** Availability booleans, not content.
8. **Copying readings into the brain for convenience.** The brain holds pointers.
9. **Claiming the guards are isolation.** They are refusal and detection, and should be
   described as such.

## 7. Boundaries

- A scenario proves **one point**. It is not evidence about a category, and it does not scale by
  assumption.
- The whitelist limits the **action surface**, not the consequences of the readings themselves.
  A reading can still be wrong; the whitelist only bounds what happens next.
- The zero-gate guard protects the **authoritative documents** in this method's own sense. It
  says nothing about a platform's permission model.
- Detecting a refused or mis-scoped scenario is a **detection-layer** property: the refusal is
  real and observable, but nothing here prevents a determined actor from ignoring it.
- This document does not cover **actuation of physical devices** — motors, relays, anything that
  moves. That step deserves its own protocol, its own reversibility analysis, and a maintainer
  decision of its own.
