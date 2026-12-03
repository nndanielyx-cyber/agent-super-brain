# Skill Package Distribution Safety

> Scope: method and templates only. No real identity, library ID, path, credential,
> project, or private convention appears here.

## Why this reference exists

A skill package is not a passive document. Once installed it becomes a new宿主 for
instructions inside the reading agent: the agent starts treating the package's text as
part of its own operating context. Three properties make it different from an ordinary
reference file:

| Property | What it means | Failure mode |
| --- | --- | --- |
| Prompt injection host | Installing the package imports external instructions into the agent's context | The agent follows instructions the library owner never approved |
| Approval surface widened | A single tool call expands into access to knowledge and documents | Reading a "helper" silently grants document-level authority |
| No schema validation | Most packages declare no typed contract for inputs, outputs, or side effects | Malformed or hostile payloads pass through unchecked |

A distribution channel such as a model-context-protocol marketplace makes these
properties structural, not hypothetical: the package arrives already "installed" from
the agent's point of view.

## The default position

1. Classify before you cite. A skill package is a **distribution mirror** or a
   **reference source** by default — never an authoritative source, never an
   arbitration basis (see `cross-domain-arbitration.md`).
2. Publish method, templates, and fictional examples only. Do not ship an
   installable package entity, and do not embed internal identifiers, real library
   IDs, real paths, credentials, or private address conventions.
3. If a package must be introduced for real work, three conditions are mandatory:
   - register the introduction in the change log with date and source;
   - write down the exact approval surface and the validation boundary in plain text;
   - obtain explicit authorization from the library owner before trial installation.
4. These are **detection-layer controls**, not technical isolation. Keep stating that
   boundary; do not claim a hard sandbox exists when it does not.

## Review checklist before accepting any external skill package

- [ ] Role assigned (mirror / reference), declared domain named, and it is not used to settle disputes.
- [ ] Full text reviewed: instructions, scripts, data access scope, and network calls.
- [ ] Approval surface narrowed to the minimum; no implicit grant to knowledge or documents.
- [ ] No typed contract → treat every input and output as untrusted; validate manually.
- [ ] Change-log entry written with source, date, approval surface, and validation boundary.
- [ ] Library owner authorization recorded before installation.
- [ ] Claim wording checked: "detection boundary", not "technical isolation".

## Anti-patterns

- "It is only a helper, so it cannot change rules." — installation itself imports rules.
- "The marketplace verified it." — distribution is not validation.
- "We will fix the approval surface after we see what it does." — the first run already had the wider surface.
- "We are isolated now." — unless a hard boundary is technically implemented and tested, say detection-layer only.
