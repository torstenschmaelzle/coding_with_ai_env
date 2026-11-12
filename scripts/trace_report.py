"""Generate the requirement -> implementation -> test table in docs/requirements/traceability.md.

We apply to our own repo the traceability our environment gives to generated projects:
  - code declares what it implements:   # implements: ENV-10, ENV-11   (anywhere in a .py file under src/)
  - tests declare what they verify:     @pytest.mark.req("ENV-11")     (on a test function under tests/)

Usage:
    python scripts/trace_report.py           # rewrite the table between the trace markers
    python scripts/trace_report.py --check   # exit 1 if the table is stale or an ID is unknown
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQS = Path("docs/requirements/environment-requirements.md")
TRACE = Path("docs/requirements/traceability.md")
BEGIN, END = "<!-- trace:begin -->", "<!-- trace:end -->"
DEF = re.compile(r"^\|\s*((?:ENV|NFR)-\d{2})\s*\|", re.M)
IMPL = re.compile(r"#\s*implements:\s*(.+)$", re.M)
MARK = re.compile(r"@pytest\.mark\.req\(([^)]*)\)\s*\n(?:\s*@.*\n)*\s*(?:async\s+)?def\s+(\w+)")
ID = re.compile(r"(?:ENV|NFR)-\d{2}")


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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    table = collect(ROOT)
    if table.get("_unknown"):
        print("✗ unknown requirement IDs in code/tests: " + ", ".join(table["_unknown"]))
        return 1
    path = ROOT / TRACE
    doc = path.read_text(encoding="utf-8")
    new = splice(doc, render_table(table))
    if args.check:
        if new != doc:
            print("✗ traceability table is stale — run: python scripts/trace_report.py")
            return 1
        print("✓ traceability table up to date")
        return 0
    path.write_text(new, encoding="utf-8")
    print(f"✓ wrote {TRACE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
