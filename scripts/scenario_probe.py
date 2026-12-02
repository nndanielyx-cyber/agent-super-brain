#!/usr/bin/env python3
"""Single-point scenario probe: sense, decide, act — with a hard execution whitelist.

This is the reference implementation of the pattern in
`references/scenarios-and-execution-surface.md`. It is deliberately small and deliberately
generic: it reads machine state, compares it against the previous snapshot, and can trigger a
small set of reversible actions.

Design constraints — each one comes from the method, not from taste:

  * The sensing surface is READ-ONLY. It calls read-only system queries and never collects
    user content: no microphone data, no screen content, no camera frames. Availability of a
    display is recorded as a boolean, and any probe artefact is deleted immediately.
  * The decision layer does NOT act. A reading produces a report of change; the action layer
    decides what (if anything) to do, and only from the whitelist.
  * No thresholds are invented. State-type verdicts reuse the shared five-verdict exit-code
    contract; trend-type verdicts use the delta against the previous snapshot, which needs no
    absolute number.
  * The execution whitelist is small and every allowed action is reversible. Anything outside
    it is refused.
  * The zero-gate guard is in the code, not in a convention: a write target that matches the
    authoritative document set or the entry set is refused with exit code 2, before any write.
  * Acting and recording are separate responsibilities. `act` never writes; `snapshot` never
    acts.

Subcommands
    sense      take one reading (read-only), print as JSON
    snapshot   append the current reading to the local snapshot file (append-only)
    check      compare against the previous snapshot, print the delta and a verdict
    act        trigger whitelisted actions for detected changes (dry run by default)
    loop       sense -> snapshot -> check -> act

Exit codes (the shared five-verdict contract)
    0  consistent    nothing changed
    1  changed       at least one reading changed
    2  invalid       refused: bad usage, or the zero-gate guard tripped
    3  ahead         no comparable baseline yet (first reading)
    4  far behind    comparable baseline exists but is unusable
"""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys

# --- exit-code contract (shared vocabulary, not a local invention) -------------
EXIT_CONSISTENT = 0
EXIT_CHANGED = 1
EXIT_INVALID = 2
EXIT_AHEAD = 3
EXIT_FAR_BEHIND = 4

# --- sensing surface ----------------------------------------------------------
# Every entry is a read-only system query. Add sensors here; keep them read-only.
# Value: (command, extractor) or (command, extractor, label)
SENSORS = {
    "power_source": (["pmset", "-g", "batt"], "power"),
    "load_avg_1m": (["sysctl", "-n", "vm.loadavg"], "float"),
    "disk_used_pct": (["df", "-H", "/"], "disk"),
    "mem_free_pct": (["memory_pressure"], "memfree"),
    "thermal_warning": (["pmset", "-g", "therm"], "thermal"),
    "display_available": (["screencapture", "-x", "/tmp/.scenario_probe.png"], "display"),
}

# --- execution whitelist ------------------------------------------------------
# Reversibility is the admission criterion. If you cannot undo it, it does not belong here.
ACTIONS = {
    "notify": True,     # momentary, dismissible
    "snapshot": True,   # append-only, history retrievable
    "noop": True,       # no side effect at all
}

# --- zero-gate guard ----------------------------------------------------------
# Write targets that must never be reached from an execution surface.
FORBIDDEN_TARGET_PATTERNS = (
    re.compile(r"\b0[0-9]-[^\s/]+\.md$"),          # 00-04 authoritative documents
    re.compile(r"\b\d{8}-[^\s/]+\.md$"),            # dated entry documents
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT_DIR = os.path.join(BASE, "ledger", "scenarios")
SNAPSHOT_FILE = os.path.join(SNAPSHOT_DIR, "snapshots.jsonl")


def run(cmd, timeout=15):
    """Run a read-only query. Never raises; returns (rc, stdout)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip()
    except Exception:
        return 1, ""


def _extract(kind, out, cmd):
    """Pull one value out of a command's output. Returns None on any doubt."""
    if kind == "power":
        m = re.search(r"drawing from '([^']+)'", out)
        return m.group(1) if m else None
    if kind == "float":
        m = re.match(r"\{?\s*([0-9.]+)", out)
        return float(m.group(1)) if m else None
    if kind == "disk":
        for line in out.splitlines()[1:]:
            parts = line.split()
            # Filesystem Size Used Avail Capacity iused ifree %iused Mounted-on
            # Capacity is column 5 (index 4); the last column is the mount point.
            if len(parts) >= 5 and parts[4].endswith("%"):
                try:
                    return int(parts[4].rstrip("%"))
                except ValueError:
                    return None
        return None
    if kind == "memfree":
        m = re.search(r"free percentage.*?:\s*(\d+)", out, re.S)
        return int(m.group(1)) if m else None
    if kind == "thermal":
        if not out:
            return None
        warned = [l for l in out.splitlines()
                  if "warning level has been recorded" in l and "No " not in l]
        return bool(warned)
    if kind == "display":
        # Availability only. Never keep the image.
        path = cmd[-1]
        exists = os.path.exists(path)
        if exists:
            try:
                os.remove(path)
            except OSError:
                pass
        return exists
    return None


def sense():
    """Take one reading across the sensing surface. Read-only; failures degrade to None."""
    reading = {}
    for key, spec in SENSORS.items():
        cmd, kind = spec[0], spec[1]
        _, out = run(cmd)
        reading[key] = _extract(kind, out, cmd)
    return reading


def load_snapshots():
    if not os.path.exists(SNAPSHOT_FILE):
        return []
    rows = []
    with open(SNAPSHOT_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def append_snapshot(reading):
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    from datetime import datetime, timezone, timedelta
    ts = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    with open(SNAPSHOT_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": ts, **reading}, ensure_ascii=False) + "\n")
    return ts


def compare(reading):
    """Compare against the previous snapshot. Returns (verdict, deltas, note)."""
    rows = load_snapshots()
    if not rows:
        return EXIT_AHEAD, [], "no comparable baseline yet (first reading)"
    last = rows[-1]
    deltas = []
    for key in SENSORS:
        old, new = last.get(key), reading.get(key)
        if old is None or new is None:
            continue
        if old != new:
            deltas.append(f"{key}: {old} → {new}")
    if not deltas:
        return EXIT_CONSISTENT, [], "consistent with the previous snapshot"
    return EXIT_CHANGED, deltas, f"{len(deltas)} reading(s) changed"


def act(deltas, notify=False):
    """Trigger whitelisted actions for the detected changes.

    This function does not record anything — recording is a separate responsibility.
    """
    if not deltas:
        return EXIT_CONSISTENT, "nothing changed, nothing triggered"
    done = []
    for d in deltas:
        action = "notify"
        detail = f"state change: {d}"
        if action not in ACTIONS:
            continue
        if notify:
            script = (f'display notification "scenario probe: {detail}" '
                      f'with title "scenario"')
            rc, _ = run(["osascript", "-e", script])
            done.append(f"notify rc={rc}: {detail}")
        else:
            done.append(f"[dry run] notify: {detail}")
    return EXIT_CHANGED, "\n".join(done)


def guard_paths():
    """Zero-gate guard: refuse if a write target could reach the protected documents."""
    bad = []
    for pat in FORBIDDEN_TARGET_PATTERNS:
        if pat.search(SNAPSHOT_DIR):
            bad.append(pat.pattern)
    return bad


def main():
    ap = argparse.ArgumentParser(
        description="Single-point scenario probe (read-only sensing, whitelisted actions)")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("sense", help="take one reading (read-only)")
    sub.add_parser("snapshot", help="append the current reading (append-only)")

    p_check = sub.add_parser("check", help="compare against the previous snapshot")
    p_check.add_argument("--json", action="store_true")

    p_act = sub.add_parser("act", help="trigger whitelisted actions")
    p_act.add_argument("--notify", action="store_true",
                       help="actually send notifications (default: dry run)")

    p_loop = sub.add_parser("loop", help="sense -> snapshot -> check -> act")
    p_loop.add_argument("--notify", action="store_true")

    args = ap.parse_args()
    cmd = args.cmd or "sense"

    bad = guard_paths()
    if bad:
        print("zero-gate guard refused: " + ", ".join(bad), file=sys.stderr)
        return EXIT_INVALID

    if cmd == "sense":
        print(json.dumps(sense(), ensure_ascii=False, indent=2))
        return EXIT_CONSISTENT

    if cmd == "snapshot":
        ts = append_snapshot(sense())
        print(f"snapshot appended ts={ts} file={SNAPSHOT_FILE}")
        return EXIT_CONSISTENT

    if cmd == "check":
        reading = sense()
        verdict, deltas, note = compare(reading)
        if getattr(args, "json", False):
            print(json.dumps({"verdict": verdict, "deltas": deltas, "note": note,
                              "reading": reading}, ensure_ascii=False, indent=2))
        else:
            print(f"verdict {verdict} ({note})")
            for d in deltas:
                print("  -", d)
        return verdict

    if cmd == "act":
        _, deltas, _ = compare(sense())
        rc, out = act(deltas, notify=args.notify)
        print(out)
        return rc

    if cmd == "loop":
        reading = sense()
        verdict, deltas, note = compare(reading)
        print(f"[1/4 sense] {json.dumps(reading, ensure_ascii=False)}")
        print(f"[2/4 check] verdict {verdict} ({note})")
        for d in deltas:
            print("        -", d)
        ts = append_snapshot(reading)
        print(f"[3/4 snapshot] appended ts={ts}")
        rc, out = act(deltas, notify=args.notify)
        print(f"[4/4 act] rc={rc}")
        for line in out.splitlines():
            print("        ", line)
        return verdict

    ap.print_help()
    return EXIT_INVALID


if __name__ == "__main__":
    sys.exit(main())
