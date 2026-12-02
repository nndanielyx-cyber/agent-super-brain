#!/usr/bin/env python3
"""Verifiable sync watermark for a shared knowledge base.

The methodology (references/sync-and-versioning.md section 5) says each agent
remembers how far it has read. Without a machine-checkable record, "I already
synced" stays a self-report. This script turns it into a fact:

  snapshot  extract the current anchors from the authoritative local mirror
  check     compare a watermark file against those anchors; verdict via exit code
  onboard   new device: submit the entry-guide fingerprint as proof of reading,
            and only then create a watermark
  advance   after learning, move the watermark forward (local file only)
  init      low-level reset: take the current snapshot as the watermark.
            This is NOT proof of reading - maintainer resets only
  verify    structural check plus "not ahead of the library" check

Exit codes (any gate can consume them directly):

  0  in sync, nothing to learn
  1  changes detected, incremental learning needed (normal case)
  2  watermark missing or structurally invalid
  3  watermark ahead of the library - forged, or the library rolled back.
     Treat as a security event, not a sync issue
  4  far behind: more than one minor version, or three or more decisions.
     Forced catch-up, not a routine delta
  5  onboarding proof rejected: no fingerprint, wrong format, or it does not
     match the current entry guide

Why onboarding needs a fingerprint: taking the current snapshot as the starting
watermark means "zero reads, already in sync". Requiring the SHA-256 prefix of
the entry guide closes that back door. It proves contact with the current
version, not comprehension - but that is enough to make the shortcut fail.

Boundaries:
  - read-only towards the shared library; never writes into it
  - watermark files live on the individual side (default ~/.workbuddy/brain-watermark)
  - fully offline
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

META_KEYS = ("00", "01", "02", "03", "04")
VERSION_RE = re.compile(r"v(\d+)\.(\d+)")
DECISION_RE = re.compile(r"^\|\s*(D-\d{3})\s*\|", re.M)
BATCH_RE = re.compile(r"B-\d{8}-\d{2}")
GUIDE_PROOF_RE = re.compile(r"[0-9a-f]{16}")

# Exit codes, one per verdict
RC_OK, RC_DRIFT, RC_BAD, RC_AHEAD, RC_FAR_BEHIND, RC_UNVERIFIED = 0, 1, 2, 3, 4, 5


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def meta_file(meta_dir: Path, key: str) -> Path | None:
    for path in sorted(meta_dir.glob(f"{key}-*.md")):
        return path
    return None


def parse_meta_version(meta_dir: Path, key: str) -> str | None:
    """Accept the common header shapes: `version: vX.Y`, `> 版本：vX.Y`, `| 版本 | vX.Y |`."""
    path = meta_file(meta_dir, key)
    if not path:
        return None
    head = read_text(path)[:2000]
    for pattern in (
        r"^>\s*版本[：:]\s*(v\d+\.\d+)",
        r"(?i)^\s*version\s*[:：]\s*(v\d+\.\d+)",
        r"\|\s*版本\s*\|\s*(v\d+\.\d+)",
    ):
        match = re.search(pattern, head, re.M)
        if match:
            return match.group(1)
    match = VERSION_RE.search(head)
    return f"v{match.group(1)}.{match.group(2)}" if match else None


def parse_decision(meta_dir: Path) -> str | None:
    path = meta_file(meta_dir, "02")
    if not path:
        return None
    ids = DECISION_RE.findall(read_text(path))
    return max(ids) if ids else None


def batch_key(batch_id: str) -> tuple[str, int]:
    """Compare batch ids by date and sequence, never by a string slice.

    Trap: the first 8 characters of `B-20300101-14` and `B-20300102-01` are
    `-2030010` (the prefix hyphen is included), so both look identical and only
    the sequence decides. A batch from a later day would then be read as the
    older one (01 < 14).
    """
    parts = batch_id.split("-")
    return (parts[1], int(parts[2]))


def parse_batch(meta_dir: Path) -> str | None:
    path = meta_file(meta_dir, "04")
    if not path:
        return None
    ids = BATCH_RE.findall(read_text(path))
    if not ids:
        return None
    return max(ids, key=batch_key)


def parse_skeleton(index: Path | None) -> dict[str, str]:
    """Map meta key -> version as projected in the component index table."""
    if not index or not index.exists():
        return {}
    out: dict[str, str] = {}
    for line in read_text(index).splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5:
            continue
        match = re.search(r"`(0[0-4])-[^`]*\.md`", "|".join(cells))
        if not match:
            continue
        version = re.findall(r"v\d+\.\d+", "|".join(cells))
        if version:
            out[match.group(1)] = version[-1]
    return out


class Library:
    def __init__(self, root: Path, meta_dir: Path, entries_dir: Path, index: Path | None):
        self.root = root
        self.meta_dir = meta_dir
        self.entries_dir = entries_dir
        self.index = index

    def snapshot(self) -> dict:
        return {
            "generated_at": now(),
            "anchors": {
                "meta_versions": {k: parse_meta_version(self.meta_dir, k) for k in META_KEYS},
                "decision": parse_decision(self.meta_dir),
                "batch": parse_batch(self.meta_dir),
                "skeleton": parse_skeleton(self.index),
            },
        }

    def guide_fingerprint(self) -> tuple[str | None, int | None]:
        path = meta_file(self.meta_dir, "00")
        if not path:
            return None, None
        body = path.read_bytes()
        return hashlib.sha256(body).hexdigest()[:16], len(body)


def load_watermark(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_watermark(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def version_tuple(value: str | None) -> tuple[int, int] | None:
    match = VERSION_RE.search(value or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def struct_errors(wm: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(wm, dict):
        return ["root node is not an object"]
    anchors = wm.get("anchors")
    if not isinstance(anchors, dict):
        return ["missing anchors object"]
    versions = anchors.get("meta_versions")
    if not isinstance(versions, dict) or not versions:
        errors.append("anchors.meta_versions missing or empty")
    else:
        for key in META_KEYS:
            if key not in versions:
                errors.append(f"anchors.meta_versions missing {key}")
            elif not VERSION_RE.search(str(versions[key] or "")):
                errors.append(f"anchors.meta_versions.{key} is not vX.Y: {versions[key]!r}")
    if not re.fullmatch(r"D-\d{3}", str(anchors.get("decision") or "")):
        errors.append(f"anchors.decision is not D-NNN: {anchors.get('decision')!r}")
    if not re.fullmatch(r"B-\d{8}-\d{2}", str(anchors.get("batch") or "")):
        errors.append(f"anchors.batch is not B-YYYYMMDD-NN: {anchors.get('batch')!r}")
    skeleton = anchors.get("skeleton")
    if not isinstance(skeleton, dict) or not skeleton:
        errors.append("anchors.skeleton missing or empty")
    return errors


def diff(wm: dict, snap: dict) -> list[tuple]:
    changes: list[tuple] = []
    old, new = wm.get("anchors", {}), snap["anchors"]

    for key in META_KEYS:
        before = old.get("meta_versions", {}).get(key)
        after = new["meta_versions"].get(key)
        if before and after and before != after:
            changes.append(("meta", key, before, after))

    before_d, after_d = old.get("decision"), new.get("decision")
    if before_d and after_d and before_d != after_d:
        try:
            gap = int(after_d.split("-")[1]) - int(before_d.split("-")[1])
        except ValueError:
            gap = 0
        changes.append(("decision", "02", before_d, after_d, gap))

    before_b, after_b = old.get("batch"), new.get("batch")
    if before_b and after_b and before_b != after_b:
        changes.append(("batch", "04", before_b, after_b))

    skeleton, versions = new.get("skeleton") or {}, new["meta_versions"]
    for key in META_KEYS:
        if skeleton.get(key) and versions.get(key) and skeleton[key] != versions[key]:
            changes.append(("projection", key, skeleton[key], versions[key]))

    return changes


def evaluate(wm: dict, snap: dict) -> tuple[int, list[str]]:
    lines: list[str] = []

    ahead = []
    for key in META_KEYS:
        before = wm["anchors"]["meta_versions"].get(key)
        after = snap["anchors"]["meta_versions"].get(key)
        if before and after and version_tuple(before) and version_tuple(after):
            if version_tuple(before) > version_tuple(after):  # type: ignore[operator]
                ahead.append(f"{key}: watermark {before} > library {after}")
    if ahead:
        lines.append("[AHEAD] watermark is newer than the library - forged, or rollback (security event):")
        lines += ["  - " + item for item in ahead]
        return RC_AHEAD, lines

    changes = diff(wm, snap)
    if not changes:
        lines.append("[OK] watermark aligned with the library, nothing to learn.")
        return RC_OK, lines

    far = []
    for change in changes:
        if change[0] == "meta":
            before, after = version_tuple(change[2]), version_tuple(change[3])
            if before and after and (after[0] > before[0] or after[1] - before[1] > 1):
                far.append(f"{change[1]} lags {change[2]} -> {change[3]}")
        elif change[0] == "decision" and len(change) > 4 and change[4] >= 3:
            far.append(f"decisions lag by {change[4]} ({change[2]} -> {change[3]})")

    lines.append(f"[CHANGED] {len(changes)} update(s); learn only the delta (layer C):")
    for change in changes:
        if change[0] in ("meta", "projection"):
            lines.append(f"  - {change[0]} {change[1]}: {change[2]} -> {change[3]}")
        elif change[0] == "decision":
            gap = f", {change[4]} new" if len(change) > 4 else ""
            lines.append(f"  - decision {change[2]} -> {change[3]}{gap} (read new rows in 02)")
        else:
            lines.append(f"  - batch {change[2]} -> {change[3]} (read new batch line in 04)")

    if far:
        lines.append("[FAR BEHIND] beyond threshold, forced catch-up (not a routine delta):")
        lines += ["  - " + item for item in far]
        return RC_FAR_BEHIND, lines

    lines.append("Next: run `watermark.py advance` after learning; locate fragments by ID, do not re-read the whole guide.")
    return RC_DRIFT, lines


def format_anchors(anchors: dict) -> str:
    versions = anchors.get("meta_versions", {})
    return " | ".join([
        " ".join(f"{k} {versions.get(k)}" for k in META_KEYS),
        f"decision {anchors.get('decision')}",
        f"batch {anchors.get('batch')}",
    ])


def cmd_snapshot(lib: Library, args) -> int:
    snap = lib.snapshot()
    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
        return RC_OK
    print("Current library anchors:")
    print("  " + format_anchors(snap["anchors"]))
    skeleton = snap["anchors"]["skeleton"]
    print("  projection: " + (" ".join(f"{k} {v}" for k, v in sorted(skeleton.items())) or "n/a"))
    missing = [k for k in META_KEYS if not snap["anchors"]["meta_versions"].get(k)]
    if missing:
        print(f"  warning: could not parse version for {','.join(missing)}")
    return RC_OK


def cmd_check(lib: Library, args) -> int:
    path = Path(args.watermark).expanduser()
    wm = load_watermark(path)
    if wm is None:
        print(f"[NO WATERMARK] {path} missing or unreadable -> run `onboard` (new device) or `init` (maintainer reset).")
        return RC_BAD
    errors = struct_errors(wm)
    if errors:
        print("[INVALID] watermark file is not well formed:")
        for error in errors:
            print("  - " + error)
        return RC_BAD
    snap = lib.snapshot()
    print("watermark: " + format_anchors(wm["anchors"]))
    print("library:   " + format_anchors(snap["anchors"]))
    code, lines = evaluate(wm, snap)
    for line in lines:
        print(line)
    return code


def write_watermark(lib: Library, args, extra: dict | None = None) -> dict:
    snap = lib.snapshot()
    path = Path(args.watermark).expanduser()
    old = load_watermark(path) or {}
    data = {
        "agent": old.get("agent") or args.agent,
        "updated_at": now(),
        "anchors": snap["anchors"],
    }
    if extra:
        data = {**extra, **data}
    save_watermark(path, data)
    print(f"watermark written -> {path}")
    print("  " + format_anchors(data["anchors"]))
    print("  (individual-side file; the shared library was not modified)")
    return data


def cmd_advance(lib: Library, args) -> int:
    path = Path(args.watermark).expanduser()
    old = load_watermark(path)
    if old is not None and struct_errors(old):
        print("[REFUSED] existing watermark is invalid; fix it before advancing.")
        return RC_BAD
    write_watermark(lib, args)
    return RC_OK


def cmd_onboard(lib: Library, args) -> int:
    path = Path(args.watermark).expanduser()
    if path.exists() and not args.force:
        print(f"[EXISTS] {path} already exists; pass --force to re-onboard.")
        return RC_BAD

    proof = (args.read_guide or "").strip().lower()
    if not GUIDE_PROOF_RE.fullmatch(proof):
        print("[REJECTED] --read-guide expects the first 16 hex chars of the entry guide SHA-256.")
        print("  value: shasum -a 256 <meta-dir>/00-*.md | cut -c1-16")
        return RC_UNVERIFIED

    current, size = lib.guide_fingerprint()
    if not current:
        print("[FAILED] entry guide not found; cannot verify onboarding proof.")
        return RC_BAD
    if proof != current:
        print("[REJECTED] proof does not match the current entry guide - wrong version read, or not read at all.")
        print(f"  current guide is {size} bytes; recompute the fingerprint and retry.")
        return RC_UNVERIFIED

    version = parse_meta_version(lib.meta_dir, "00")
    stamp = now()
    write_watermark(lib, args, extra={
        "onboarded_at": stamp,
        "guide": {"version": version, "sha16": current, "bytes": size},
    })
    print(f"[ONBOARDED] proof accepted: guide {version}, {size} bytes, fingerprint {current}")
    return RC_OK


def cmd_init(lib: Library, args) -> int:
    path = Path(args.watermark).expanduser()
    if path.exists() and not args.force:
        print(f"[EXISTS] {path} already exists; pass --force to reset.")
        return RC_BAD
    print("warning: `init` takes the current snapshot and is NOT proof of reading; new devices must use `onboard`.")
    return cmd_advance(lib, args)


def cmd_verify(lib: Library, args) -> int:
    path = Path(args.watermark).expanduser()
    wm = load_watermark(path)
    if wm is None:
        print(f"[FAILED] {path} missing or unreadable")
        return RC_BAD
    errors = struct_errors(wm)
    if errors:
        print("[FAILED] invalid structure:")
        for error in errors:
            print("  - " + error)
        return RC_BAD
    snap = lib.snapshot()
    ahead = []
    for key in META_KEYS:
        before = wm["anchors"]["meta_versions"].get(key)
        after = snap["anchors"]["meta_versions"].get(key)
        if before and after and version_tuple(before) and version_tuple(after):
            if version_tuple(before) > version_tuple(after):  # type: ignore[operator]
                ahead.append(f"{key}: {before} > {after}")
    if ahead:
        print("[FAILED] watermark ahead of the library (security event):")
        for item in ahead:
            print("  - " + item)
        return RC_AHEAD
    print("[PASSED] watermark is valid and not ahead of the library")
    print("  " + format_anchors(wm["anchors"]))
    return RC_OK


def build_parser() -> argparse.ArgumentParser:
    default_wm = Path.home() / ".workbuddy" / "brain-watermark" / "default.json"
    parser = argparse.ArgumentParser(description="Verifiable sync watermark (individual side, read-only towards the library)")
    parser.add_argument("--root", default=".", help="workspace root")
    parser.add_argument("--meta-dir", default=None, help="directory holding 00-*.md .. 04-*.md (default: root)")
    parser.add_argument("--entries-dir", default=None, help="directory holding business entries (default: root/entries)")
    parser.add_argument("--index", default=None, help="component index file for the projection anchor (default: entries/INDEX.md)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    snap = sub.add_parser("snapshot", help="print current library anchors")
    snap.add_argument("--json", action="store_true")
    snap.set_defaults(fn=cmd_snapshot)

    specs = (
        ("check", cmd_check, "compare watermark with the library"),
        ("onboard", cmd_onboard, "new device: verify reading proof, then create the watermark"),
        ("advance", cmd_advance, "advance the watermark after learning"),
        ("init", cmd_init, "low-level reset (not proof of reading)"),
        ("verify", cmd_verify, "validate structure and 'not ahead'"),
    )
    for name, handler, desc in specs:
        sub_parser = sub.add_parser(name, help=desc)
        sub_parser.add_argument("--watermark", default=str(default_wm), help=f"watermark file (default {default_wm})")
        if name in ("advance", "init", "onboard"):
            sub_parser.add_argument("--agent", default="default", help="agent identifier stored in the watermark")
        if name == "onboard":
            sub_parser.add_argument("--read-guide", required=True, help="first 16 hex chars of the entry guide SHA-256")
        if name in ("init", "onboard"):
            sub_parser.add_argument("--force", action="store_true", help="overwrite an existing watermark")
        sub_parser.set_defaults(fn=handler)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    meta_dir = Path(args.meta_dir).expanduser().resolve() if args.meta_dir else root
    entries_dir = Path(args.entries_dir).expanduser().resolve() if args.entries_dir else root / "entries"
    index = Path(args.index).expanduser().resolve() if args.index else entries_dir / "INDEX.md"
    if not meta_dir.is_dir():
        print(f"[FAILED] meta directory not found: {meta_dir}")
        return RC_BAD
    return args.fn(Library(root, meta_dir, entries_dir, index), args)


if __name__ == "__main__":
    sys.exit(main())
