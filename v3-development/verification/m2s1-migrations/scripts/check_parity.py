#!/usr/bin/env python3
"""Prove migration DDL/function bodies match the reviewed GATE-002 baseline.

Compares normalized (comments/blank lines stripped) function definitions from
the reviewed functions.sql against migration 000003 (which must contain only
the three production functions). Exits 1 on any mismatch.
"""
import re
import sys

BASE = "/tmp/asb-github/v3-development/verification/m2-pg-gate-002/scripts/functions.sql"
MIG = "/tmp/asb-github/v3-development/verification/m2s1-migrations/migrations/000003_create_functions.up.sql"
SCHEMA_BASE = "/tmp/asb-github/v3-development/verification/m2-pg-gate-002/scripts/schema.sql"
SCHEMA_MIG = "/tmp/asb-github/v3-development/verification/m2s1-migrations/migrations/000002_create_tables.up.sql"
NAMES = ["write_task_event", "create_task_tx", "orphan_cleanup_decision"]
FORBIDDEN = "write_task_event_faulty"


def tables(path):
    text = open(path, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"CREATE TABLE m2\.(\w+) \((.*?)\n\);", text, re.S):
        out[m.group(1)] = "CREATE TABLE m2." + m.group(1) + " (" + m.group(2) + "\n);"
    return out


def blocks(path):
    text = open(path, encoding="utf-8").read()
    out = {}
    for part in re.split(r"(?=CREATE OR REPLACE FUNCTION\s)", text):
        m = re.match(r"CREATE OR REPLACE FUNCTION\s+m2\.(\w+)\s*\(", part)
        if m:
            out[m.group(1)] = part
    return out


def prosrc_bodies(path):
    """Raw $$...$$ bodies. Byte equality here means DB prosrc will be identical."""
    text = open(path, encoding="utf-8").read()
    out = {}
    for part in re.split(r"(?=CREATE OR REPLACE FUNCTION\s)", text):
        m = re.match(r"CREATE OR REPLACE FUNCTION\s+m2\.(\w+)\s*\(", part)
        if m:
            body = re.search(r"\$\$(.*?)\$\$", part, re.S)
            if body:
                out[m.group(1)] = body.group(1)
    return out


def norm(s):
    lines = []
    for line in s.splitlines():
        t = line.strip()
        if not t or t.startswith("--"):
            continue
        lines.append(t)
    return "\n".join(lines)


def main():
    ok = True
    bt, mt = tables(SCHEMA_BASE), tables(SCHEMA_MIG)
    print(f"baseline_tables={sorted(bt)}")
    print(f"migration_tables={sorted(mt)}")
    ok &= set(bt) == set(mt)
    for name in sorted(bt):
        b, m = norm(bt.get(name, "")), norm(mt.get(name, ""))
        same = b == m
        print(f"table {name}: baseline_lines={len(b.splitlines())} "
              f"migration_lines={len(m.splitlines())} normalized_identical={same}")
        ok &= same

    base, mig = blocks(BASE), blocks(MIG)
    braw, mraw = prosrc_bodies(BASE), prosrc_bodies(MIG)
    for name in NAMES:
        raw_same = bool(braw.get(name)) and braw.get(name) == mraw.get(name)
        print(f"prosrc_raw {name}: byte_identical={raw_same} "
              f"baseline_bytes={len(braw.get(name, '').encode())} "
              f"migration_bytes={len(mraw.get(name, '').encode())}")
        ok &= raw_same
    for name in NAMES:
        b, m = norm(base.get(name, "")), norm(mig.get(name, ""))
        same = bool(b) and b == m
        print(f"{name}: baseline_lines={len(b.splitlines())} migration_lines={len(m.splitlines())} "
              f"normalized_identical={same}")
        ok &= same
    extra = sorted(set(mig) - set(NAMES))
    print(f"migration_function_set={sorted(mig)} expected={NAMES} extra={extra}")
    # Only a real CREATE FUNCTION definition counts as deployment; a mention
    # in an exclusion comment must not produce a false positive.
    if FORBIDDEN in mig or extra:
        print("FAIL: test-only function present or unexpected function in production migration")
        ok = False
    print("PARITY=" + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
