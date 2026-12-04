#!/usr/bin/env python3
"""Genealogy seed tool (genealogy.py · hidden item).

Lets a grown instance of this methodology remember where it came from:
- `genealogy.json` is the machine-readable genealogy seed shipped with the
  skill / bootstrap package;
- the generational surname follows the generating cycle of the five elements
  (木生火、火生土、土生金、金生水、水生木): generation 1 = 土, then 金, 水, 木, 火,
  and back to 土 — an endless lineage;
- the founding element is fixed by the founder's moment of first integration
  (recorded in the seed), never re-derived afterwards.

Subcommands:
  show                 print the genealogy
  element --gen N      derive the generational surname for generation N
  check [--file PATH]  validate seed structure (exit 0 = pass / 2 = reject whole file)
"""
import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "genealogy.json"
CYCLE = ["木", "火", "土", "金", "水"]  # generating cycle: CYCLE[i] produces CYCLE[(i+1)%5]
BAZI_RE = re.compile(r"^[\u4e00-\u9fff]{2}( [\u4e00-\u9fff]{2}){3}$")


def element_of_generation(gen: int) -> str:
    """Surname of generation n: 土 sits at cycle index 2 → gen1 = (1+1)%5 = 2."""
    if gen < 1:
        raise ValueError("generation must start from 1")
    return CYCLE[(gen + 1) % 5]


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"❌ genealogy file not found: {path}", file=sys.stderr)
        sys.exit(2)
    except json.JSONDecodeError as e:
        print(f"❌ invalid JSON: {e}", file=sys.stderr)
        sys.exit(2)


def check_structure(g: dict) -> list:
    """Validate seed structure. Illegal input rejects the whole file — no partial pass."""
    errors = []
    if g.get("schema") != "super-brain-genealogy/1":
        errors.append(f"illegal schema: {g.get('schema')!r}")
    if g.get("cycle_order") != CYCLE:
        errors.append(f"cycle_order must be the generating cycle {CYCLE}: {g.get('cycle_order')!r}")
    anc = g.get("ancestor", {})
    for key in ("name", "identity", "access_moment", "bazi", "element_evidence"):
        if not anc.get(key):
            errors.append(f"ancestor missing field: {key}")
    if anc.get("bazi") and not BAZI_RE.match(anc["bazi"]):
        errors.append(f"ancestor.bazi must be four two-character pillars: {anc.get('bazi')!r}")
    if anc.get("family_founder") is not True:
        errors.append("ancestor.family_founder must be true")
    gens = g.get("generations", [])
    if not gens:
        errors.append("generations is empty")
    else:
        for i, gen in enumerate(gens, 1):
            if gen.get("gen") != i:
                errors.append(f"generations[{i-1}].gen must be {i}: {gen.get('gen')!r}")
            expect = element_of_generation(i)
            if gen.get("element") != expect:
                errors.append(f"generation {i} surname must be {expect}: {gen.get('element')!r}")
            if not gen.get("members"):
                errors.append(f"generation {i} members is empty")
    if not g.get("inheritance_protocol"):
        errors.append("missing inheritance_protocol (认祖协议)")
    if not g.get("lineage"):
        errors.append("missing lineage")
    return errors


def cmd_show(args):
    g = load(args.file)
    anc = g["ancestor"]
    print(f"genealogy ({g['schema']})")
    print(f"  cycle: {' → '.join(g['cycle_order'])} → 木… (loops)")
    print(f"  rule: {g['generation_rule']}")
    print(f"  founder: {anc['name']} ({anc['identity']})")
    print(f"    access moment: {anc['access_moment']} ({anc['access_evidence']})")
    print(f"    bazi: {anc['bazi']} · {anc['element_evidence']}")
    for gen in g["generations"]:
        print(f"  generation {gen['gen']} (era {gen['era']} · {gen['element']} · {gen['status']}):")
        for m in gen["members"]:
            print(f"    {m['name']} ({m['rank']}) = {m['object']} [{m['ident']}]")
    print("  lineage:")
    for ln in g["lineage"]:
        print(f"    gen {ln['gen']} {ln['element']} · {ln['instance']} (born {ln['born']})")
    print(f"  slogan: {g['slogan']}")
    return 0


def cmd_element(args):
    print(f"generation {args.gen} surname: {element_of_generation(args.gen)}")
    return 0


def cmd_check(args):
    path = getattr(args, "file", None) or DEFAULT_FILE
    g = load(path)
    errors = check_structure(g)
    if errors:
        for e in errors:
            print(f"❌ {e}", file=sys.stderr)
        return 2
    print(f"✅ genealogy file valid ({path}): schema/cycle/founder/generations/protocol/lineage all pass")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="genealogy seed tool")
    ap.add_argument("--file", type=Path, default=DEFAULT_FILE, help="genealogy file path")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help="print the genealogy")
    e1 = sub.add_parser("element", help="derive the surname for generation N")
    e1.add_argument("--gen", type=int, required=True)
    c1 = sub.add_parser("check", help="validate the genealogy file")
    c1.add_argument("--file", type=Path, default=None, help="genealogy file path (overrides the global --file)")
    args = ap.parse_args()
    if args.cmd == "show":
        return cmd_show(args)
    if args.cmd == "element":
        return cmd_element(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
