"""Consistency checks for the docs.

Checks:
1. Every relative Markdown link points to an existing file.
2. Every ADR in docs/decisions/ is listed in the ADR index and has a Status line.
3. Every discussion log in docs/discussions/ is listed in its index.
4. Every ENV-xx / NFR-xx mentioned anywhere in the docs is defined in environment-requirements.md.
5. Every package under src/env/ has a section in docs/code-structure.md.

Run: python scripts/check_docs.py   (exit code 1 on problems)
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SKIP_PREFIXES = ("http://", "https://", "mailto:", "#")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "showcases"}
REQ_ID = re.compile(r"\b(?:ENV|NFR)-\d{2}\b")
REQ_DEF = re.compile(r"^\|\s*((?:ENV|NFR)-\d{2})\s*\|", re.M)


def _markdown(root: Path):
    for md in sorted(root.rglob("*.md")):
        if SKIP_DIRS.intersection(md.relative_to(root).parts) or md.name == "0000-template.md":
            continue
        yield md


def _strip_code(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def check_links(root: Path = ROOT) -> list[str]:
    problems = []
    for md in _markdown(root):
        for target in LINK.findall(_strip_code(md.read_text(encoding="utf-8"))):
            if target.startswith(SKIP_PREFIXES):
                continue
            path = target.split("#", 1)[0]
            if path and not (md.parent / path).exists():
                problems.append(f"{md.relative_to(root)}: broken link -> {target}")
    return problems


def check_adrs(root: Path = ROOT) -> list[str]:
    problems = []
    decisions = root / "docs" / "decisions"
    index = (decisions / "README.md").read_text(encoding="utf-8")
    for adr in sorted(decisions.glob("[0-9][0-9][0-9][0-9]-*.md")):
        if adr.name.startswith("0000-"):
            continue
        if adr.name not in index:
            problems.append(f"ADR not listed in index: {adr.name}")
        if "**Status:**" not in adr.read_text(encoding="utf-8"):
            problems.append(f"ADR without status line: {adr.name}")
    return problems


def check_discussion_index(root: Path = ROOT) -> list[str]:
    folder = root / "docs" / "discussions"
    index = (folder / "README.md").read_text(encoding="utf-8")
    return [f"discussion not listed in docs/discussions/README.md: {f.name}"
            for f in sorted(folder.glob("[0-9][0-9][0-9][0-9]-*.md")) if f.name not in index]


def check_ids_defined(root: Path = ROOT) -> list[str]:
    reqs = root / "docs" / "requirements" / "environment-requirements.md"
    defined = set(REQ_DEF.findall(reqs.read_text(encoding="utf-8")))
    problems = []
    for md in _markdown(root):
        if md == reqs:
            continue
        for rid in sorted(set(REQ_ID.findall(_strip_code(md.read_text(encoding="utf-8")))) - defined):
            problems.append(f"{md.relative_to(root).as_posix()}: {rid} is not defined in environment-requirements.md")
    return problems


def check_code_structure(root: Path = ROOT) -> list[str]:
    pkg_root = root / "src" / "env"
    if not pkg_root.exists():
        return []
    doc = (root / "docs" / "code-structure.md").read_text(encoding="utf-8")
    return [f"docs/code-structure.md has no section for {p.relative_to(root).as_posix()}"
            for p in sorted(pkg_root.iterdir())
            if p.is_dir() and not p.name.startswith(("_", "."))
            and f"`{p.relative_to(root).as_posix()}`" not in doc]


def main() -> int:
    problems = (check_links() + check_adrs() + check_discussion_index()
                + check_ids_defined() + check_code_structure())
    for p in problems:
        print(f"✗ {p}")
    if problems:
        print(f"\n{len(problems)} problem(s) found.")
        return 1
    print("✓ docs OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
