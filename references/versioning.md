# Public Version Boundaries and Release Workflow

This reference defines how a published skill version is bounded, how a new version is decided, and what must be recorded at each release. It is product-agnostic and contains no account-specific information.

## 1. Inside / outside boundary

The published skill and the private knowledge base it may help build are different things. Keep this boundary explicit.

| Dimension | Private knowledge base | Published skill |
| --- | --- | --- |
| Content | Real entry IDs, real decisions, real knowledge-base IDs, real paths, real device or account data | Templates, workflows, fictional examples (`EXAMPLE-NNN`, `2099xxxx`), neutral role names |
| Naming conventions | Account-specific terms and address forms | Generic roles: user, maintainer, executor, recorder |
| Models and credentials | May contain local model configuration in a private store | Zero credentials, zero keys, zero real configuration |
| Version semantics | Meta-document versions plus business entry IDs | Independent `vMAJOR.MINOR.PATCH`; does not map one-to-one to internal versions |
| Sync direction | Internal changes are learning input | Only general methodology changes may trigger a public version; private facts never leave |

**Hard rule**: publish methodology increments only. Internal decision IDs, real knowledge-base IDs, real paths, credentials, and account-specific conventions never appear in a public changelog.

## 2. Semantic version rules

| Type | Bump | Definition | Example |
| --- | --- | --- | --- |
| MAJOR | `v1.0.0` → `v2.0.0` | Incompatible change: directory layout, core workflow, or template format changes; users must migrate | Meta documents change from five to six; the update cycle changes from five stages to four |
| MINOR | `v1.0.0` → `v1.1.0` | Backward-compatible addition: new reference, script, template, or checklist item | Add a sync-learning reference or a versioning reference |
| PATCH | `v1.0.0` → `v1.0.1` | Backward-compatible correction: typo, wording, example, non-functional fix | Fix a README typo or a script hint message |

Decision order: first check compatibility (MAJOR), then check for new capability (MINOR), otherwise PATCH. Do not bump a version because a change "feels large".

## 3. Three required release artifacts

| Artifact | Content | Location | Pass criteria |
| --- | --- | --- | --- |
| CHANGELOG entry | Version, date, type, changes, impact, migration | `CHANGELOG.md` | One entry per release, reverse order, history preserved |
| Version anchor | Current version and release date, machine-readable | `version:` and `released:` in `SKILL.md` frontmatter | Matches the newest CHANGELOG entry |
| Platform release | Tag equal to the CHANGELOG version, archive attached | GitHub / Gitee release pages | Tag maps one-to-one to a CHANGELOG entry; archive name contains the version |

Single CHANGELOG entry template:

```markdown
## [vX.Y.Z] - YYYY-MM-DD
- Type: MAJOR | MINOR | PATCH
- Changes: one sentence describing what changed
- Impact: who or what is affected; write "none, backward compatible" if not applicable
- Migration: what users must do; write "none" if not applicable
```

## 4. Release schedule discipline

1. Target dates are expectations, not commitments. Do not publish before verification passes.
2. After publishing: change status from `Planned` to `Released`, replace the target date with the actual date, append artifact links, and insert the new CHANGELOG entry above the schedule.
3. The schedule is append-only. Historical version rows are never removed or rewritten.
4. A version with no real capability increment is not published. Version numbers do not rotate for their own sake.

## 5. Release checks (in addition to the sanitization checklist)

- [ ] CHANGELOG entry has all six fields: version, date, type, changes, impact, migration.
- [ ] `SKILL.md` frontmatter `version:` matches the newest CHANGELOG entry.
- [ ] The version bump is justified by the rules in section 2, not by preference.
- [ ] The schedule is updated and historical rows remain intact.
- [ ] Sanitization scan passes with zero hits: no real knowledge-base ID, account name, local path, credential, or internal decision ID.
- [ ] Tool syntax and functional checks pass, and the full update cycle is closed.
