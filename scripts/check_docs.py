"""Consistency checks for the docs folder.

Checks:
1. Every relative Markdown link points to an existing file.
2. Every ADR file in docs/decisions/ is listed in the ADR index (docs/decisions/README.md).
3. Every ADR has a Status line.

Run: python scripts/check_docs.py   (exit code 1 on problems)
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SKIP_PREFIXES = ("http://", "https://", "mailto:", "#")


def check_links() -> list[str]:
    problems = []
    for md in ROOT.rglob("*.md"):
        if ".git" in md.parts or "node_modules" in md.parts or md.name == "0000-template.md":
            continue
        text = md.read_text(encoding="utf-8")
        # ignore links inside fenced code blocks
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        for target in LINK.findall(text):
            if target.startswith(SKIP_PREFIXES):
                continue
            path = target.split("#", 1)[0]
            if not path:
                continue
            if not (md.parent / path).exists():
                problems.append(f"{md.relative_to(ROOT)}: broken link -> {target}")
    return problems


def check_adrs() -> list[str]:
    problems = []
    decisions = DOCS / "decisions"
    index = (decisions / "README.md").read_text(encoding="utf-8")
    for adr in sorted(decisions.glob("[0-9][0-9][0-9][0-9]-*.md")):
        if adr.name.startswith("0000-"):
            continue
        if adr.name not in index:
            problems.append(f"ADR not listed in index: {adr.name}")
        if "**Status:**" not in adr.read_text(encoding="utf-8"):
            problems.append(f"ADR without status line: {adr.name}")
    return problems


def main() -> int:
    problems = check_links() + check_adrs()
    for p in problems:
        print(f"✗ {p}")
    if problems:
        print(f"\n{len(problems)} problem(s) found.")
        return 1
    print("✓ docs OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
