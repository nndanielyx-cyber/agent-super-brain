#!/usr/bin/env python3
"""Structural self-check for a shared knowledge-base workspace."""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

TEXT_SUFFIXES = {".md", ".txt", ".py", ".json", ".yaml", ".yml", ".csv"}

CREDENTIAL_PATTERNS = [
    re.compile(
        r"(?i)(?:api[_-]?key|access[_-]?token|secret|password|passwd)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}"
    ),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    re.compile(
        r"(?i)(?:AKID|q-signature|signature)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}"
    ),
]

HARDCODED_PATH_PATTERNS = [
    re.compile(re.escape(chr(47) + "Users" + chr(47)), re.I),
    re.compile(r"[A-Za-z]:\\Users\\", re.I),
    re.compile(re.escape(chr(47) + "home" + chr(47)) + r"[A-Za-z0-9_\-]+", re.I),
]

ENTRY_NAME_RE = re.compile(r"^(?:ARCHIVED-)?\d{8}-\d{3}-")
META_FIELDS = ("条目ID：", "状态：", "业务域：", "材料类型：", "来源：", "日期依据：")


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def iter_text_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if any(part in {".git", ".workbuddy", "__pycache__"} for part in path.parts):
            continue
        yield path


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


class Report:
    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, ok, detail))

    @property
    def passed(self) -> int:
        return sum(1 for _, ok, _ in self.results if ok)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def ok(self) -> bool:
        return all(item[1] for item in self.results)

    def render(self) -> str:
        lines = []
        for name, ok, detail in self.results:
            mark = "PASS" if ok else "FAIL"
            lines.append(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
        lines.append(f"\n结果：{self.passed}/{self.total} 通过")
        return "\n".join(lines)


def check_meta_files(root: Path, report: Report) -> list[Path]:
    meta_files = sorted(root.glob("0[0-4]-*.md"))
    report.add(
        "S1 五份元规范存在",
        len(meta_files) == 5,
        f"发现 {len(meta_files)} 份",
    )
    return meta_files


def check_entry_names(root: Path, report: Report) -> None:
    entries_dir = root / "entries"
    if not entries_dir.exists():
        report.add("S2 条目命名规范", True, "未发现 entries 目录，跳过")
        return
    bad = [p.name for p in sorted(entries_dir.glob("*.md")) if not ENTRY_NAME_RE.match(p.name)]
    report.add("S2 条目命名规范", not bad, "不合规：" + ", ".join(bad) if bad else "全部合规")


def check_entry_metadata(root: Path, report: Report) -> None:
    entries_dir = root / "entries"
    if not entries_dir.exists():
        report.add("S3 元数据头齐全", True, "未发现 entries 目录，跳过")
        return
    bad = []
    for path in sorted(entries_dir.glob("*.md")):
        text = read_text(path)
        missing = [field for field in META_FIELDS if field not in text]
        if missing:
            bad.append(f"{path.name} 缺 {','.join(missing)}")
    report.add("S3 元数据头齐全", not bad, "; ".join(bad) if bad else "全部齐全")


def check_sensitive(root: Path, report: Report) -> None:
    hits = []
    for path in iter_text_files(root):
        text = read_text(path)
        for pattern in CREDENTIAL_PATTERNS:
            match = pattern.search(text)
            if match:
                hits.append(f"{path.relative_to(root)}: {match.group(0)[:24]}...")
                break
    report.add("S4 无明文凭据", not hits, "; ".join(hits[:8]) if hits else "零命中")


def check_hardcoded_paths(root: Path, report: Report) -> None:
    hits = []
    for path in iter_text_files(root):
        text = read_text(path)
        for pattern in HARDCODED_PATH_PATTERNS:
            match = pattern.search(text)
            if match:
                hits.append(f"{path.relative_to(root)}: {match.group(0)}")
                break
    report.add("S5 无硬编码设备路径", not hits, "; ".join(hits[:8]) if hits else "零命中")


def check_cross_refs(root: Path, report: Report, meta_files: list[Path]) -> None:
    existing = {p.name[:2] for p in meta_files}
    refs = set()
    for path in iter_text_files(root):
        text = read_text(path)
        refs.update(re.findall(r"(?:见|依据|来源)[：: ]?\s*0([0-4])\s*§", text))
    bad = sorted(number for number in refs if number not in existing)
    report.add("S6 交叉引用有效", not bad, "无效编号：" + ",".join(bad) if bad else "全部有效")


def check_version_anchor(root: Path, report: Report, meta_files: list[Path]) -> None:
    bad = []
    for path in meta_files:
        text = read_text(path)
        if "版本" not in text and not re.search(r"\bv\d+(?:\.\d+)+\b", text):
            bad.append(path.name)
    report.add("S7 版本锚点存在", not bad, ", ".join(bad) if bad else "全部存在")


def check_changelog(root: Path, report: Report) -> None:
    candidates = list(root.glob("04-*.md")) + [root / "CHANGELOG.md"]
    ok = False
    for path in candidates:
        if path.exists() and ("更新日志" in read_text(path) or "变更日志" in read_text(path)):
            ok = True
            break
    report.add("S8 更新日志存在", ok, "未发现更新日志" if not ok else "已发现")


def check_drift(root: Path, report: Report) -> None:
    """S9 — drift check: the skill's own documentation must match its own files.

    A tool grows before its docs do, and the mismatch is silent. Three concrete
    judgements:
      - every script under scripts/ must be mentioned in the documentation, and
        every script mentioned in the documentation must exist
      - the version anchor in SKILL.md must equal the newest CHANGELOG entry
      - any version literal in the documentation must equal that anchor
    """
    skill_dir = Path(__file__).resolve().parent.parent
    scripts_dir = skill_dir / "scripts"
    actual = {p.name for p in scripts_dir.glob("*.py")} if scripts_dir.is_dir() else set()

    mentioned: set[str] = set()
    for md in skill_dir.rglob("*.md"):
        mentioned |= set(re.findall(r"scripts/([\w_]+\.py)", read_text(md)))

    missing = sorted(actual - mentioned)
    ghost = sorted(mentioned - actual)
    detail = ""
    ok = True
    if missing:
        ok = False
        detail += f"scripts not mentioned in the docs: {', '.join(missing)}; "
    if ghost:
        ok = False
        detail += f"docs mention scripts that do not exist: {', '.join(ghost)}; "
    report.add("S9 脚本清单与文档一致", ok, detail or "一致")

    skill_md = skill_dir / "SKILL.md"
    changelog = skill_dir / "CHANGELOG.md"
    anchor = ""
    if skill_md.exists():
        m = re.search(r"^version:\s*(v[\d.]+)", read_text(skill_md), re.M)
        anchor = m.group(1) if m else ""
    newest = ""
    if changelog.exists():
        versions = re.findall(r"^## \[(v[\d.]+)\]", read_text(changelog), re.M)

        def semver(v: str) -> tuple[int, ...]:
            parts = [int(x) for x in v.lstrip("v").split(".")[:3]]
            while len(parts) < 3:
                parts.append(0)
            return tuple(parts)

        if versions:
            newest = max(versions, key=semver)
    report.add("S9 版本锚点与变更日志一致",
               bool(anchor) and bool(newest) and anchor == newest,
               f"SKILL.md={anchor or '缺失'} / CHANGELOG 最新={newest or '缺失'}")

    stale: list[str] = []
    if anchor:
        # 只认「声称是当前版本」的表述：历史版本举例不算漂移
        claim = re.compile(r"(?:当前|最新|current|latest)[^\n]{0,24}?(v\d+\.\d+(?:\.\d+)?)", re.I)
        for md in skill_dir.rglob("*.md"):
            if md.name == "CHANGELOG.md":
                continue
            for hit in claim.finditer(read_text(md)):
                if hit.group(1) != anchor:
                    stale.append(f"{md.relative_to(skill_dir)}: 声称 {hit.group(1)}")
    report.add("S9 当前版本声明与锚点一致", not stale,
               "; ".join(stale[:5]) if stale else "一致")


def run(root: Path, log_path: Path | None = None) -> int:
    report = Report()
    meta_files = check_meta_files(root, report)
    check_entry_names(root, report)
    check_entry_metadata(root, report)
    check_sensitive(root, report)
    check_hardcoded_paths(root, report)
    check_cross_refs(root, report, meta_files)
    check_version_anchor(root, report, meta_files)
    check_changelog(root, report)
    check_drift(root, report)

    output = f"[{now()}] 自检 {report.passed}/{report.total} 通过\n" + report.render() + "\n"
    print(output)
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(output)
    return 0 if report.ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="workspace root")
    parser.add_argument("--log", help="append report to this log file")
    args = parser.parse_args()
    root = Path(args.root).expanduser().resolve()
    log_path = Path(args.log).expanduser().resolve() if args.log else None
    return run(root, log_path)


if __name__ == "__main__":
    sys.exit(main())
