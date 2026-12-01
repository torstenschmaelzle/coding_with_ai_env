"""Generate the requirement -> implementation -> test table in docs/requirements/traceability.md.

We apply to our own repo the traceability our environment gives to generated projects:
  - code declares what it implements:   # implements: ENV-10, ENV-11   (anywhere in a .py file under src/)
  - tests declare what they verify:     @pytest.mark.req("ENV-11")     (on a test function under tests/)

It also generates docs/criteria-evidence.md: grading criterion (C1–C7) -> requirements -> where implemented ->
tests. The criterion -> requirement map is the hand-written table at the top of traceability.md.

Usage:
    python scripts/trace_report.py           # rewrite the trace table and the criteria evidence
    python scripts/trace_report.py --check   # exit 1 if either is stale, an ID is unknown or a criterion untested
    python scripts/trace_report.py --results pytest.xml   # print the evidence with the results of a test run
                                                          # (CI job summary); exit 1 if a criterion's test failed
"""

import argparse
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQS = Path("docs/requirements/environment-requirements.md")
TRACE = Path("docs/requirements/traceability.md")
BEGIN, END = "<!-- trace:begin -->", "<!-- trace:end -->"
DEF = re.compile(r"^\|\s*((?:ENV|NFR)-\d{2})\s*\|", re.M)
IMPL = re.compile(r"#\s*implements:\s*(.+)$", re.M)
MARK = re.compile(r"@pytest\.mark\.req\(([^)]*)\)\s*\n(?:\s*@.*\n)*\s*(?:async\s+)?def\s+(\w+)")
ID = re.compile(r"(?:ENV|NFR)-\d{2}")
EVIDENCE = Path("docs/criteria-evidence.md")
# | **C1** Phases beyond coding, connected | ENV-02, ENV-10–13 | demo evidence | repo / report evidence |
CRITERION = re.compile(r"^\|\s*\*\*(C\d)\*\*\s*([^|]*?)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|", re.M)
LINK = re.compile(r"\]\((?!https?:|#|/)([^)]+)\)")
ID_OR_RANGE = re.compile(r"(ENV|NFR)-(\d{2})(?:\s*[–-]\s*(\d{2}))?")


def collect(root: Path) -> dict:
    ids = DEF.findall((root / REQS).read_text(encoding="utf-8"))
    table: dict = {i: {"impl": [], "tests": []} for i in ids}
    unknown: set[str] = set()

    def add(req: str, kind: str, where: str) -> None:
        if req not in table:
            unknown.add(req)
        elif where not in table[req][kind]:
            table[req][kind].append(where)

    for py in sorted((root / "src").rglob("*.py")) if (root / "src").exists() else []:
        rel = py.relative_to(root).as_posix()
        for line in IMPL.findall(py.read_text(encoding="utf-8")):
            for req in ID.findall(line):
                add(req, "impl", rel)
    for py in sorted((root / "tests").rglob("*.py")) if (root / "tests").exists() else []:
        rel = py.relative_to(root).as_posix()
        for args, fn in MARK.findall(py.read_text(encoding="utf-8")):
            for req in ID.findall(args):
                add(req, "tests", f"{rel}::{fn}")
    if unknown:
        table["_unknown"] = sorted(unknown)
    return table


def render_table(table: dict) -> str:
    rows = ["| Requirement | Implemented in | Tested by | Status |", "|---|---|---|---|"]
    for req, t in table.items():
        if req.startswith("_"):
            continue
        impl = ", ".join(f"`{p}`" for p in t["impl"]) or "—"
        tests = ", ".join(f"`{p}`" for p in t["tests"]) or "—"
        status = "✅" if t["impl"] and t["tests"] else "🟨 untested" if t["impl"] else "🟨 test only" if t["tests"] else "⬜"
        rows.append(f"| {req} | {impl} | {tests} | {status} |")
    return "\n".join(rows)


def splice(doc: str, table: str) -> str:
    head, rest = doc.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _rebase(cell: str) -> str:
    """A relative link written in traceability.md, made to work from criteria-evidence.md."""
    def fix(m: re.Match) -> str:
        target = posixpath.normpath(posixpath.join(TRACE.parent.as_posix(), m.group(1)))
        return "](" + posixpath.relpath(target, EVIDENCE.parent.as_posix()) + ")"
    return LINK.sub(fix, cell)


def criteria(root: Path, table: dict) -> list[dict]:
    """The criterion -> requirement map of traceability.md; `ENV-10–13` means every defined ID in that range."""
    known = [k for k in table if not k.startswith("_")]
    out = []
    for cid, name, covered, demo, repo in CRITERION.findall((root / TRACE).read_text(encoding="utf-8")):
        reqs, unknown = [], []
        for prefix, a, b in ID_OR_RANGE.findall(covered):
            ids = [k for k in known if k.startswith(prefix) and int(a) <= int(k[-2:]) <= int(b or a)]
            if not b and not ids:
                unknown.append(f"{prefix}-{a}")
            reqs += [i for i in ids if i not in reqs]
        out.append({"id": cid, "name": name.strip(), "reqs": reqs, "unknown": unknown,
                    "demo": _rebase(demo.strip()), "repo": _rebase(repo.strip())})
    return out


def read_results(path: Path) -> dict[str, str]:
    """JUnit XML of a pytest run -> {"tests/x/test_y.py::test_fn": passed | failed | skipped}; parametrised cases
    count as one test that fails if any case fails."""
    out: dict[str, str] = {}
    rank = {"passed": 0, "skipped": 1, "failed": 2}
    for case in ET.parse(path).getroot().iter("testcase"):
        key = case.get("classname", "").replace(".", "/") + ".py::" + case.get("name", "").split("[", 1)[0]
        tags = {child.tag for child in case}
        state = "failed" if tags & {"failure", "error"} else "skipped" if "skipped" in tags else "passed"
        if rank[state] >= rank[out.get(key, "passed")]:
            out[key] = state
    return out


def _status(reqs: list[str], table: dict) -> str:
    done = [r for r in reqs if table[r]["impl"] and table[r]["tests"]]
    return "✅" if reqs and len(done) == len(reqs) else "🟨" if done else "⬜"


def _gap(t: dict) -> str:
    if t["impl"] and t["tests"]:
        return ""
    return "untested" if t["impl"] else "test only, no `# implements:`" if t["tests"] else "neither implemented nor tested"


def render_evidence(crits: list[dict], table: dict, results: dict[str, str] | None = None) -> str:
    def run(tests: list[str]) -> str:
        got = [results.get(t, "not run") for t in tests]
        failed = got.count("failed")
        return f"{got.count('passed')}/{len(tests)} passed" + (f", **{failed} failed**" if failed else "")

    lines = ["# Criteria evidence (generated)", "",
             "> Generated by `python scripts/trace_report.py` from the criterion map in "
             "[`requirements/traceability.md`](requirements/traceability.md), the `# implements:` lines in `src/` and "
             "the `@pytest.mark.req` marks in `tests/`. Do not edit by hand; CI fails if it is stale. The test results "
             "of each CI run are in its job summary (*environment tests*).", "",
             "Status: ✅ every requirement of the criterion is implemented and tested · 🟨 some are · ⬜ none.", "",
             "| Criterion | Requirements | Implemented | Tested | Tests | Status |" + (" Last run |" if results else ""),
             "|---|---|---|---|---|---|" + ("---|" if results else "")]
    for c in crits:
        tests = sorted({t for r in c["reqs"] for t in table[r]["tests"]})
        impl = sum(1 for r in c["reqs"] if table[r]["impl"])
        tested = sum(1 for r in c["reqs"] if table[r]["tests"])
        lines.append(f"| [{c['id']}](#{c['id'].lower()}) {c['name']} | {len(c['reqs'])} | {impl} | {tested} | "
                     f"{len(tests)} | {_status(c['reqs'], table)} |" + (f" {run(tests)} |" if results else ""))
    for c in crits:
        gaps = [f"{r} ({_gap(table[r])})" for r in c["reqs"] if _gap(table[r])]
        lines += ["", f"## {c['id']}", "", f"**{c['name']}** · Demo: {c['demo']} · Repo / report: {c['repo']}", "",
                  f"Gaps: {', '.join(gaps)}" if gaps else "Gaps: none", "",
                  "| Requirement | Implemented in | Tests | Status |" + (" Last run |" if results else ""),
                  "|---|---|---|---|" + ("---|" if results else "")]
        for r in c["reqs"]:
            t = table[r]
            impl = ", ".join(f"`{p.removeprefix('src/env/')}`" for p in t["impl"]) or "—"
            lines.append(f"| {r} | {impl} | {len(t['tests'])} | {_status([r], table)} |"
                         + (f" {run(t['tests'])} |" if results else ""))
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--results", type=Path, help="JUnit XML of a pytest run: print the evidence with its results")
    args = ap.parse_args()
    table = collect(ROOT)
    if table.get("_unknown"):
        print("✗ unknown requirement IDs in code/tests: " + ", ".join(table["_unknown"]))
        return 1
    crits = criteria(ROOT, table)
    problems = [f"{c['id']} names unknown requirement(s) {', '.join(c['unknown'])}" for c in crits if c["unknown"]]
    problems += [f"{c['id']} has no test" for c in crits if not any(table[r]["tests"] for r in c["reqs"])]
    if not crits:
        problems.append(f"no criteria found in {TRACE}")
    if problems:
        print("✗ criteria map: " + "; ".join(problems))
        return 1
    if args.results:
        results = read_results(args.results)
        print(render_evidence(crits, table, results))
        failed = sorted({t for c in crits for r in c["reqs"] for t in table[r]["tests"] if results.get(t) == "failed"})
        return 1 if failed else 0
    path = ROOT / TRACE
    doc = path.read_text(encoding="utf-8")
    new = splice(doc, render_table(table))
    evidence = render_evidence(crits, table)
    old_evidence = (ROOT / EVIDENCE).read_text(encoding="utf-8") if (ROOT / EVIDENCE).exists() else ""
    if args.check:
        stale = [str(p) for p, a, b in ((TRACE, new, doc), (EVIDENCE, evidence, old_evidence)) if a != b]
        if stale:
            print(f"✗ stale: {', '.join(stale)} — run: python scripts/trace_report.py")
            return 1
        print("✓ traceability table and criteria evidence up to date")
        return 0
    path.write_text(new, encoding="utf-8")
    (ROOT / EVIDENCE).write_text(evidence, encoding="utf-8")
    print(f"✓ wrote {TRACE} and {EVIDENCE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
