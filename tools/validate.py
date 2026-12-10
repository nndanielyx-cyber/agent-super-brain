#!/usr/bin/env python3
"""对外仓 CI 规矩校验：密钥 / 命名 / 重复 / 元数据。

- 密钥：全仓扫描脱敏红线（sk-、私钥块、api_key/secret/token 赋值）
- 命名：顶层约定文件与目录存在；无空格等非常规文件名
- 重复：全仓同内容文件（SHA-256 相同）检测
- 元数据：SKILL.md 版本锚点与 CHANGELOG 最新条目一致

零第三方依赖；退出码 0=全过，1=有违例。
"""
from __future__ import annotations

import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "OpenAI 风格密钥 sk-"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥块"),
    (re.compile(r"(?:api[_-]?key|secret|token)\s*[:=]\s*['\"][A-Za-z0-9/_\-]{16,}['\"]", re.I), "凭据赋值"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}|ghp_[A-Za-z0-9]{20,}"), "GitHub 令牌"),
]
TEXT_SUFFIXES = {".md", ".py", ".yml", ".yaml", ".json", ".sh", ".ps1", ".toml", ".cfg", ".txt", ".html", ".css", ".js"}
REQUIRED_TOP = ["README.md", "SKILL.md", "CHANGELOG.md", "LICENSE"]
REQUIRED_DIRS = ["hub", "scripts", "gates", "references", "docs", "ledger"]
VERSION_RE = re.compile(r"v\d+\.\d+\.\d+")


def iter_text_files(root: Path):
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if ".git" in p.parts or "assets" in p.parts:
            continue
        if p.suffix.lower() in TEXT_SUFFIXES:
            yield p


def check_secrets(root: Path) -> list[str]:
    hits: list[str] = []
    for p in iter_text_files(root):
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for pat, label in SECRET_PATTERNS:
                if pat.search(line):
                    hits.append(f"{p.relative_to(root)}:{lineno} {label}")
    return hits


def check_naming(root: Path) -> list[str]:
    problems = []
    for name in REQUIRED_TOP:
        if not (root / name).is_file():
            problems.append(f"缺少顶层文件 {name}")
    for d in REQUIRED_DIRS:
        if not (root / d).is_dir():
            problems.append(f"缺少约定目录 {d}/")
    for p in iter_text_files(root):
        if " " in p.name or "　" in p.name:
            problems.append(f"文件名含空格：{p.relative_to(root)}")
    return problems


def check_duplicates(root: Path) -> list[str]:
    # v3-development/verification 下为刻意保留的分轮证据快照，内容重复属正常业务，豁免
    by_hash: dict[str, list[Path]] = defaultdict(list)
    for p in iter_text_files(root):
        if "v3-development" in p.parts:
            continue
        data = p.read_bytes()
        if not data:
            continue
        by_hash[hashlib.sha256(data).hexdigest()].append(p)
    problems = []
    for h, paths in sorted(by_hash.items()):
        if len(paths) > 1:
            names = ", ".join(str(p.relative_to(root)) for p in paths)
            problems.append(f"同内容重复（{h[:12]}）：{names}")
    return problems


def check_metadata(root: Path) -> list[str]:
    problems = []
    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^version:\s*(v\d+\.\d+\.\d+)\s*$", skill, re.M)
    if not m:
        problems.append("SKILL.md 缺少 frontmatter version 锚点")
        skill_ver = None
    else:
        skill_ver = m.group(1)
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    m2 = re.search(r"^##\s*\[(v\d+\.\d+\.\d+)\]", changelog, re.M)
    if not m2:
        problems.append("CHANGELOG.md 缺少 ## [vX.Y.Z] 条目头")
        cl_ver = None
    else:
        cl_ver = m2.group(1)
    if skill_ver and cl_ver and skill_ver != cl_ver:
        problems.append(f"版本漂移：SKILL.md={skill_ver} vs CHANGELOG 最新={cl_ver}")
    return problems


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    checks = [
        ("密钥", check_secrets(root)),
        ("命名", check_naming(root)),
        ("重复", check_duplicates(root)),
        ("元数据", check_metadata(root)),
    ]
    failed = 0
    for label, problems in checks:
        if problems:
            failed += 1
            print(f"[FAIL] {label}")
            for item in problems:
                print(f"  - {item}")
        else:
            print(f"[PASS] {label}")
    total = sum(len(v) for _, v in checks)
    print(f"\n规矩校验：{'全过' if total == 0 else f'{total} 项违例'}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
