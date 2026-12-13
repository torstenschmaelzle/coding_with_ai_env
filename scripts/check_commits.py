"""Check that commit messages follow CONTRIBUTING.md (what / where / why / by which AI tool).

Format:
    type(scope): summary            <- what + where, max 72 chars
    <blank>
    Why this change is needed.      <- why (at least one line)
    <blank>
    Refs: ENV-22, ADR-0006, #14     <- which requirement / decision / issue (or "none")
    AI-Tool: Claude Code (agentic)  <- which AI tool + mode (or "none")

Who = the git author (+ Co-Authored-By trailers). Merge and revert commits are skipped.

Errors fail the check: the header form `type(scope): summary` with a known type and a scope (several scopes
comma-separated), a malformed Refs or AI-Tool value, and no record of the AI tool at all. The AI tool is recorded
by `AI-Tool:` or by a `Co-Authored-By:` trailer that names an AI model. Warnings are printed but do not fail
(relaxed on 2026-12-13, ADR 0038): a missing why line, a missing Refs trailer, a header over 72 chars.

Usage:
    python scripts/check_commits.py --range origin/main..HEAD   # CI, all commits of a PR
    python scripts/check_commits.py --file .git/COMMIT_EDITMSG  # local commit-msg hook
"""

import argparse
import re
import subprocess
import sys

TYPES = ("feat", "fix", "docs", "test", "refactor", "perf", "build", "ci", "chore", "design", "revert")
MODES = ("prompting", "completion", "agentic")
SCOPE = r"[a-z0-9][a-z0-9/._-]*"
HEADER = re.compile(rf"^(?P<type>[a-z]+)(?:\((?P<scope>{SCOPE}(?:, ?{SCOPE})*)\))?!?: (?P<summary>\S.*)$")
REF = re.compile(r"^(ENV-\d{2}|NFR-\d{2}|ADR-\d{4}|Q\d+[a-z]?|C[1-7]|P[1-7]|#\d+)$")
AI_TOOL = re.compile(r"^(?P<tool>[^()]+?) \((?P<mode>[a-z]+)\)$")
TRAILER = re.compile(r"^(?P<key>[A-Za-z-]+): (?P<value>.+)$")
# a Co-Authored-By trailer that names an AI model records the AI tool as well as an AI-Tool trailer does
AI_COAUTHOR = re.compile(r"claude|anthropic|openai|gpt|codex|copilot|gemini|cursor|deepseek", re.I)


def _lines(message: str) -> list[str]:
    lines = [l.rstrip() for l in message.splitlines() if not l.startswith("#")]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def validate_message(message: str) -> list[str]:
    """The errors of a commit message: what fails the check."""
    return check_message(message)[0]


def check_message(message: str) -> tuple[list[str], list[str]]:
    """(errors, warnings) of a commit message. Only errors fail the check."""
    lines = _lines(message)
    if not lines:
        return ["empty commit message"], []
    header = lines[0]
    if header.startswith(("Merge ", 'Revert "')):
        return [], []

    problems, warnings = [], []
    m = HEADER.match(header)
    if not m:
        problems.append(f"header must be 'type(scope): summary', got: {header!r}")
    else:
        if m["type"] not in TYPES:
            problems.append(f"unknown type {m['type']!r}; use one of {', '.join(TYPES)}")
        if not m["scope"]:
            problems.append("scope missing: say where the change is, e.g. feat(llm): ...")
    if len(header) > 72:
        warnings.append(f"header is {len(header)} chars, max 72")

    # Trailer block = last paragraph made only of "Key: value" lines.
    trailers: dict[str, str] = {}
    coauthors: list[str] = []
    body = lines[1:]
    split = len(body)
    while split > 0 and body[split - 1] and TRAILER.match(body[split - 1]):
        split -= 1
    for line in body[split:]:
        t = TRAILER.match(line)
        trailers.setdefault(t["key"], t["value"])
        if t["key"].lower() == "co-authored-by":
            coauthors.append(t["value"])
    why = [l for l in body[:split] if l.strip()]
    if not why:
        warnings.append("body missing: explain WHY the change is needed (one line is enough)")

    refs = trailers.get("Refs")
    if refs is None:
        warnings.append("trailer 'Refs:' missing (ENV-xx, NFR-xx, ADR-NNNN, Qn, Cn, Pn, #issue or 'none')")
    elif refs.strip() != "none":
        for token in (t.strip() for t in refs.split(",")):
            if not REF.match(token):
                problems.append(f"Refs: {token!r} is not ENV-xx, NFR-xx, ADR-NNNN, Qn, Cn, Pn or #issue")

    tools = trailers.get("AI-Tool")
    if tools is None:
        if not any(AI_COAUTHOR.search(c) for c in coauthors):
            problems.append("trailer 'AI-Tool:' missing, e.g. 'AI-Tool: Claude Code (agentic)' or 'AI-Tool: none' "
                            "(a Co-Authored-By trailer naming an AI model also counts)")
    elif tools.strip() != "none":
        for token in (t.strip() for t in tools.split(",")):
            t = AI_TOOL.match(token)
            if not t or t["mode"] not in MODES:
                problems.append(f"AI-Tool: {token!r} must be 'Tool (mode)', mode one of {', '.join(MODES)}")
    return problems, warnings


def _messages_in_range(rev_range: str) -> list[tuple[str, str]]:
    out = subprocess.run(["git", "log", "--format=%H%x1f%B%x1e", rev_range],
                         capture_output=True, text=True, check=True).stdout
    return [tuple(c.strip("\n").split("\x1f", 1)) for c in out.split("\x1e") if c.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--range", help="git revision range, e.g. origin/main..HEAD")
    g.add_argument("--file", help="file with one commit message (commit-msg hook)")
    args = ap.parse_args()

    if args.file:
        with open(args.file, encoding="utf-8") as f:
            commits = [("(new commit)", f.read())]
    else:
        commits = _messages_in_range(args.range)

    failed = warned = 0
    for sha, msg in commits:
        problems, warnings = check_message(msg)
        if problems or warnings:
            failed += bool(problems)
            warned += bool(warnings) and not problems
            label = sha if sha.startswith("(") else sha[:9]
            print(f"{'✗' if problems else '!'} {label} {msg.splitlines()[0] if msg.strip() else ''}")
            for p in problems:
                print(f"    - {p}")
            for w in warnings:
                print(f"    - warning: {w}")
    if failed:
        print(f"\n{failed} commit message(s) violate CONTRIBUTING.md §3.")
        return 1
    note = f" ({warned} with warnings)" if warned else ""
    print(f"✓ {len(commits)} commit message(s) OK{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
