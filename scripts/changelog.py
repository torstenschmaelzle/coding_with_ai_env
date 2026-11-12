"""Generate docs/changelog.md from git history: who changed what, where, why, with which AI tool.

The changelog is derived from the commit convention in CONTRIBUTING.md, so it can never disagree with
the history. Commits from before the convention are listed as "legacy".

Usage:
    python scripts/changelog.py            # rewrite docs/changelog.md (history of the current branch)
    python scripts/changelog.py --check    # exit 1 if docs/changelog.md is out of date
"""

import argparse
import datetime as dt
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "changelog.md"
REPO_URL = "https://github.com/torstenschmaelzle/coding_with_ai_env"
HEADER = re.compile(r"^(?P<type>[a-z]+)\((?P<scope>[^)]+)\)!?: (?P<summary>.+)$")
TRAILER = re.compile(r"^(?P<key>[A-Za-z-]+): (?P<value>.+)$")
# %aN = author name after .mailmap, so one person never shows up under two spellings.
FORMAT = "%H%x1f%aN%x1f%ad%x1f%s%x1f%b%x1e"


@dataclass
class Commit:
    sha: str
    author: str
    date: str
    type: str
    scope: str
    summary: str
    why: str = ""
    refs: list[str] = field(default_factory=list)
    ai_tools: list[str] = field(default_factory=list)
    co_authors: list[str] = field(default_factory=list)


def _split(value: str) -> list[str]:
    return [] if value.strip() == "none" else [v.strip() for v in value.split(",") if v.strip()]


def parse_log(raw: str) -> list[Commit]:
    commits = []
    for record in raw.split("\x1e"):
        record = record.strip("\n")
        if not record.strip():
            continue
        sha, author, date, subject, body = (record.split("\x1f") + [""])[:5]
        m = HEADER.match(subject)
        if m and m["scope"] == "changelog":
            continue  # regenerating the changelog is bookkeeping, and could never list itself
        c = Commit(sha, author, date, *(m.group("type", "scope", "summary") if m else ("legacy", "", subject)))
        # Trailers only count in the last paragraph (as in git): a body line like
        # "tool: branch + PR" must stay part of the why.
        paragraphs = body.strip().split("\n\n")
        last = paragraphs[-1].splitlines() if paragraphs else []
        if last and all(TRAILER.match(l) for l in last):
            paragraphs.pop()
            for t in map(TRAILER.match, last):
                if t["key"] == "Refs":
                    c.refs = _split(t["value"])
                elif t["key"] == "AI-Tool":
                    c.ai_tools = _split(t["value"])
                elif t["key"] == "Co-Authored-By":
                    c.co_authors.append(t["value"].split(" <")[0])
        c.why = paragraphs[0].strip().replace("\n", " ") if paragraphs and paragraphs[0].strip() else ""
        commits.append(c)
    return commits


def _week(date: str) -> str:
    y, w, _ = dt.date.fromisoformat(date).isocalendar()
    return f"{y}-W{w:02d}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|") or "—"


def render(commits: list[Commit], repo_url: str = REPO_URL) -> str:
    out = [
        "# Changelog",
        "",
        "> **Generated** by `python scripts/changelog.py` from the git history — do not edit by hand.",
        "> Who = git author (+ co-authors) · What/where = `type(scope)` · Why = commit body ·",
        "> Refs = requirement / ADR / issue · AI tool = `AI-Tool:` trailer. Convention: [CONTRIBUTING.md](../CONTRIBUTING.md).",
        "",
        "## Statistics",
        "",
        "| Author | Commits |",
        "|---|---|",
    ]
    for author, n in Counter(c.author for c in commits).most_common():
        out.append(f"| {author} | {n} |")
    out += ["", "| AI tool (mode) | Commits |", "|---|---|"]
    tools = Counter(t for c in commits for t in c.ai_tools)
    for tool, n in tools.most_common():
        out.append(f"| {tool} | {n} |")
    undeclared = sum(1 for c in commits if not c.ai_tools)
    if undeclared:
        out.append(f"| no AI tool declared | {undeclared} |")

    weeks: dict[str, list[Commit]] = {}
    for c in sorted(commits, key=lambda c: c.date, reverse=True):
        weeks.setdefault(_week(c.date), []).append(c)
    for week, items in weeks.items():
        out += ["", f"## {week}", "", "| Date | Who | What (where) | Why | Refs | AI tool | Commit |",
                "|---|---|---|---|---|---|---|"]
        for c in items:
            who = ", ".join([c.author] + [a for a in c.co_authors if not a.startswith("Claude")])
            what = f"**{c.type}**({c.scope}) {c.summary}" if c.scope else f"*{c.type}* {c.summary}"
            out.append(
                f"| {c.date} | {_cell(who)} | {_cell(what)} | {_cell(c.why)} | {_cell(', '.join(c.refs))} "
                f"| {_cell(', '.join(c.ai_tools))} | [`{c.sha[:7]}`]({repo_url}/commit/{c.sha}) |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    raw = subprocess.run(["git", "log", "--no-merges", f"--format={FORMAT}", "--date=short"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    text = render(parse_log(raw))
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("✗ docs/changelog.md is out of date — run: python scripts/changelog.py")
            return 1
        print("✓ changelog up to date")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"✓ wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
