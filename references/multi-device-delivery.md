# Multi-device delivery: how another machine contributes to the shared brain

> A shared brain that only one machine can write to is a single brain with extra steps.
> This is the manual for a second machine (or a second agent on the same machine) to hand its
> work over to the shared ledger without ever racing another device for the same file.

## The shape of it

The shared store replaces whole files. It has no transactions and no compare-and-swap. So if
two devices edited the shared ledger directly, the last writer would silently win and the
loser's rows would be gone with no trace.

The chain therefore splits into four steps, and **no two devices ever write the same file**:

| Step | Who | Artifact | Race risk |
| --- | --- | --- | --- |
| 1. write a shard | each device | local `ledger-<device>-shard.md` | none (each writes its own) |
| 2. deliver | each device | one cloud entry per device | none (unique file names) |
| 3. merge | the maintainer | new rows in the shared ledger | none (single writer) |
| 4. receipt | the maintainer | receipt written back into the entry | none |

## What a contributing device does

### Step 1 — write the shard file

Create `ledger-<device>-shard.md` in your working directory. Header line:

```
# Shard · device <device-id> · role <role>
```

Then one table with 14 columns:

```
| line | timestamp | batch | dedup key | content fingerprint | action | target | task id | operator | state | result id | completed | rule version | note |
```

`action` is one of `read / create / append / replace`. `state` is one of
`dispatched / claimed / running / done / failed / void`.

### Step 2 — compute the two fingerprints per row

Both fingerprints are computed over the **row itself**, never over the whole file: a receipt
written back later changes the file, and a file-level hash would make the same delivery look
like a new one next time.

```bash
# dedup key — same computation on every device for the same piece of work
printf '%s' "replace|path/to/target.md|note text" | shasum -a 256 | cut -c1-16

# content fingerprint — hash of the full raw row, used to detect tampering in transit
printf '%s' '| W-001 | 2026-01-01 | B-20260101-01 | `xxxxxxxxxxxx` | `yyyyyyyyyyyy` | replace | target.md | TASK-... | op | done | 20260101-001 | 2026-01-01 | N-1 | note |' | shasum -a 256 | cut -c1-16
```

The **instance key** is `action | target | dedup key`. Note it is the *target* that identifies
the work, not the result id.

### Step 3 — build the delivery entry

```bash
python3 scripts/deliver_shard.py --shard ./ledger-<device>-shard.md --device <device-id> --out ./shards
```

This writes `shards/ledger-shard-<device>-<batch>.md` (unique name, includes a fingerprint
manifest) and `shards/deliveries.json` (the local delivery record).

### Step 4 — upload it to the shared delivery layer

Upload that one file to the shared knowledge base as its own entry, keeping the file name
unchanged. Then fill the returned `media_id` into `deliveries.json`.

### Step 5 — report back

Report three things: **device id**, **batch id**, **media id**. The maintainer folds it in.

## What the maintainer does

```bash
python3 scripts/merge_shards.py \
    --ledger ./shared-ledger.md \
    --manifest ./shards/deliveries.json \
    --apply --receipt --batch B-YYYYMMDD-NN
```

Without `--apply` it is a dry run. With `--receipt` it writes the receipt (batch, time, row
range) back into the delivery entry and updates the delivery record.

Then re-upload the updated delivery entry so the receipt reaches the shared layer too.

## The merger refuses to guess

| Situation | What happens |
| --- | --- |
| a row already exists with the same instance key and state | skipped as a duplicate (idempotent) |
| a row exists with the same instance key but a different state | reported as a conflict, **not merged** — a human decides |
| the fingerprint manifest disagrees with the pending rows | the entry is rejected (it was edited in transit) |
| a row is malformed | rejected with the reason, nothing is written |
| a batch contains conflicts or invalid rows | nothing is written at all |

## Naming

> **A note on column names**: the tables above use the Chinese column names and state values of one
> particular ledger convention, and the scripts match them. If your ledger uses different column
> names or states, adjust the `COLUMNS`, `LEGAL_ACTIONS` and `LEGAL_STATES` constants near the top of
> `scripts/merge_shards.py` and `scripts/deliver_shard.py` to match yours — everything else works the same.

| Object | Name |
| --- | --- |
| delivery entry | `ledger-shard-<device-id>-<batch>.md` |
| local shard | `ledger-<device-id>-shard.md` |
| shared ledger | one file, written only by the merger |

## If the chain breaks

The self-check verifies every link and names the broken one:

| Symptom | Meaning | Fix |
| --- | --- | --- |
| delivery record points at a missing entry | the entry was deleted | deliver again |
| a recorded fingerprint is absent from the entry | the entry was edited in transit | regenerate the entry, never hand-edit it |
| record says merged but the ledger has no such row | the receipt was not real | merge again |
| pending rows but no delivery record | it was never delivered | deliver it |
| media id empty | it only ever existed locally | upload and fill it in |

## Boundaries

- **Authoritative documents do not travel through shards.** Only the maintainer writes them
  directly; shards carry process records such as ledger rows.
- **Never hand-edit the shared ledger.** That bypasses idempotency, conflict detection and
  the audit trail in one move.
- **One delivery entry per device.** Merging deliveries back into one file reintroduces
  exactly the race the chain exists to remove.
