# Cross-domain truth ownership and conflict arbitration

> **v2.0.0 — breaking change.** Before this version, the external-object workflow was "connect it
> and start citing it". From v2.0.0 the workflow is "**decide what role it plays before you cite
> it**". If you onboard external knowledge in the old way, your citations will be arbitrated
> against a rule you never agreed to. Read §1 before your next external connection.
>
> This document is method only. It names no product, no library id, no internal decision number,
> and no real project.

## 1. The problem this solves

A shared brain that lives inside one knowledge base is clean until something outside it becomes
a source of facts. Then two things are true at once:

- the external source is **not** under your governance — you cannot make it obey your rules;
- yet your agents will start answering from it, and readers cannot tell which sentence came
  from where.

The failure mode is not that the external source is wrong. It is that **the answer's authority is
undefined**. Two agents quote the same external fact, one treats it as settled, the other treats
it as a lead, and neither can show why.

So the question is not "should we connect it?" but "**when it disagrees with us, who wins?**".
That question has to be answered *before* the first citation, per source, not improvised at the
moment of conflict.

## 2. One brain, one source of truth

There is exactly **one** authoritative brain per account domain. Everything else that gets
connected is a **projection or an index into it**, never a second copy of the brain.

| You want to | You do | You do not |
| --- | --- | --- |
| expose an external corpus | build an index that points into it | copy its contents into the brain |
| reference another team's space | link the space id + entry id | paste a snapshot |
| consume a live data feed | record the source, the query shape, the freshness rule | freeze one reading as a fact |

Why this matters mechanically: a copy has no owner and no expiry. It drifts from its origin
silently, and nothing in the system will ever report the drift. An index always resolves back to
the live thing.

## 3. Three roles, assigned before the first citation

Every external object gets **one** role, written down at onboarding. The role decides how its
content may be used.

| Role | What it means | May it be cited as fact? | May it arbitrate a conflict? |
| --- | --- | --- | --- |
| **Authoritative source** | A specific domain is declared to belong to it | Yes, **inside its declared domain only** | Yes, at the position its domain sits in the order below |
| **Reference source** | Input material that may inform a decision | Only after it has been promoted into your own baseline | No, never |
| **Distribution mirror** | A read-only projection you publish outward | No | No |

### 3.1 Authoritative source — and the domain limit

"Authoritative" is always **scoped**. An external system can be authoritative about *its own
domain* and be a mere reference everywhere else. The declaration must name:

- the **domain** — the subject area over which it holds authority;
- the **scope limit** — what specifically may be claimed from it;
- the **out-of-scope list** — what it says nothing about.

A record claiming authority over "its own domain" without naming the domain is not a
declaration, it is a vague claim, and it will be arbitrated at the lowest tier.

### 3.2 Reference source — input, not conclusion

A reference source is the normal case for most external material. The discipline is:

- its content does **not** enter the brain as text;
- a claim drawn from it becomes a fact only when it **shocks an existing baseline** and is
  explicitly promoted as a new baseline item;
- until promoted, it is a **lead** — something to check, not something to answer from.

This is what keeps the brain from accumulating a second copy of the world under the guise of
"notes".

### 3.3 Distribution mirror — outward only

A mirror is for publishing, not for reading back. It never writes inward, and it never arbitrates.

## 4. The arbitration order

When two sources disagree, resolve in this order and stop at the first match:

| # | Source of the answer | Notes |
| --- | --- | --- |
| 1 | **The user's instruction, in this conversation** | Always wins; say so when it conflicts with a stored rule |
| 2 | **Your own fact baseline** | The brain's current decisions and terms |
| 3 | **A declared authoritative source**, within its declared domain | Only if it passed the onboarding protocol (§6) and the domain covers the question |
| 4 | **A reference source or a mirror** | Treated as a lead. Cite it as "unverified" and promote it if it matters |
| 5 | **An unregistered source** | Not cited at all. Register it first, then cite it |

Two properties of this order are load-bearing:

- **Tier 1 exists because a stored rule can be wrong.** If the brain can never yield to the user
  in the moment, the brain is a straitjacket, and people route around it.
- **Tier 5 exists because an unregistered source cannot be arbitrated.** Without a role and a
  domain, there is no basis on which to prefer it over anything — so it is not evidence.

### 4.1 Cross-domain conflicts

When an external source's declared domain **does not cover** the question, it drops from tier 3
to tier 4 for that question only. Authority is per-question, not per-source.

### 4.2 Same tier, still a conflict

Two sources at the same tier disagreeing is not resolved by the order. Resolve it by:

1. preferring the one whose **declared domain** covers the question;
2. if still tied, preferring the one with the **fresher timestamp** for that question;
3. if still tied, **do not pick** — surface the disagreement to the user and record it as an open
   item. A tie that cannot be broken is a fact about the world, not a reason to pick one.

## 5. Citing across domains

A cross-domain citation must carry three elements, or it is not a citation:

```
[source: <domain> / <entry or location> · <role>]
```

- **domain** — whose territory the claim sits in;
- **entry or location** — the specific thing, not the collection;
- **role** — authoritative / reference / mirror, per §3.

Omit the role and the reader cannot tell a settled fact from a lead. That is exactly the
ambiguity this document exists to remove.

## 6. Onboarding an external object: the four steps

An external object is onboarded by protocol, not by connecting it. Four steps, each with
evidence:

| Step | What happens | Evidence |
| --- | --- | --- |
| **1. Discover** | Establish, by a real call, that the source exists, is reachable, and returns real data | The actual call and what it returned |
| **2. Register** | Record role, domain, scope limit, entry point, credential *shape* | The registration card |
| **3. Map** | Attach it to the structure; state where it sits in the arbitration order | The mapping |
| **4. Verify** | Re-run discovery, confirm the role and tier resolve correctly | The verification output |

### 6.1 The step people skip

Step 2 is where the discipline lives: **register before you cite**. An external source that is
used once without a registration card has already caused the ambiguity this protocol is meant to
prevent — and nothing will report it later.

### 6.2 Credential discipline

Record the **form** of a credential, never its value: `connector-managed`, `token in <path>`,
`account-scoped grant`. A registration card that contains a live token is a security incident,
not a documentation detail.

### 6.3 Data purity

Registered external material is **not copied into the brain**. What goes in the brain is the
pointer, the query shape, the freshness rule, and the resolution. The readings stay where they
were produced.

## 7. Common mistakes

1. **Connecting first, arbitrating later.** The order is not a formality; it is what stops two
   agents from holding incompatible beliefs with no way to settle them.
2. **Calling every external source "authoritative".** Authority without a named domain is a
   vague claim, and vague claims lose at tier 3.
3. **Citing a reference source as fact.** If it was never promoted, it is a lead — say so.
4. **Copying external content into the brain for convenience.** That is how a projection turns
   into an unowned second copy.
5. **Letting a user's live instruction lose to a stored rule.** Tier 1 exists for exactly this.
6. **Picking a winner at tier 4 instead of recording the disagreement.** A tie you cannot break
   is information.
7. **Registering the source but never the domain.** The tier cannot be computed without it.
8. **Re-arbitrating on every question instead of once at onboarding.** The role is settled at
   onboarding; the order is applied per question.

## 8. Boundaries

- This document defines **how to arbitrate**, not what the truth is. It cannot make an external
  source more reliable than it is.
- Role assignment is a **maintainer decision**, made with the authority to make it. An agent
  that finds itself wanting to cite something unregistered should register it, not promote it.
- The order assumes a **single account domain**. If two genuinely independent domains must
  both be authoritative over the same question, the design needs a higher-level agreement
  between their maintainers — the order does not extend to that case by itself.
- Detection of a violated role is a **detection-layer** property, like everything else in this
  method: the rule is checkable, the enforcement is a convention plus tooling, not a platform
  guarantee.
