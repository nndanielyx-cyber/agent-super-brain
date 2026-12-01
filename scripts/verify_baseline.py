#!/usr/bin/env python3
"""Verify meta-document hashes and byte counts against a baseline table."""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path

HASH_RE = re.compile(r"\b[a-fA-F0-9]{64}\b")


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_baseline(path: Path) -> dict[str, tuple[str, int]]:
    rows: dict[str, tuple[str, int]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        hash_match = HASH_RE.search(cells[2])
        if not hash_match or not cells[3].isdigit():
            continue
        key = cells[1] if cells[1] else cells[0]
        rows[key] = (hash_match.group(0).lower(), int(cells[3]))
    return rows


def sha256_and_size(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def run(root: Path, meta_dir: Path, baseline: Path) -> int:
    if not baseline.exists():
        print(f"[{now()}] 基线校验失败：未找到 {baseline}")
        return 2
    expected = parse_baseline(baseline)
    if not expected:
        print(f"[{now()}] 基线校验失败：{baseline} 中没有可解析的指纹行")
        return 2

    problems = []
    checked = 0
    for path in sorted(meta_dir.glob("0[0-4]-*.md")):
        actual_hash, actual_size = sha256_and_size(path)
        row = expected.get(path.name) or expected.get(path.name[:2])
        if row is None:
            problems.append(f"{path.name}: 基线缺行")
            continue
        expected_hash, expected_size = row
        checked += 1
        if actual_hash != expected_hash or actual_size != expected_size:
            problems.append(
                f"{path.name}: 哈希/字节不一致（实际 {actual_hash[:12]}/{actual_size}，预期 {expected_hash[:12]}/{expected_size}）"
            )

    if checked == 0:
        problems.append("未发现可校验的元规范文件")

    if problems:
        print(f"[{now()}] 基线校验失败")
        for item in problems:
            print("  - " + item)
        return 1

    print(f"[{now()}] 基线校验通过：{checked}/{checked} 一致")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="workspace root")
    parser.add_argument("--meta-dir", help="directory containing 00-04 meta docs")
    parser.add_argument("--baseline", help="baseline table path")
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    meta_dir = Path(args.meta_dir).expanduser().resolve() if args.meta_dir else root
    baseline = Path(args.baseline).expanduser().resolve() if args.baseline else root / "BASELINE.md"
    return run(root, meta_dir, baseline)


if __name__ == "__main__":
    sys.exit(main())
