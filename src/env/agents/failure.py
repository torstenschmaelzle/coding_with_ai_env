"""FailureAnalyst (ADR 0008, ADR 0015): why did the generated app fail, and what exactly must change?

Deterministic first: `locate` reads the traceback, maps every frame inside `03-code/` to the code symbol
around that line and, through its `# trace:` comment, to the design element — so the LLM is told precisely
which class and which requirement are involved instead of guessing. Then one call classifies the failure
(`CODE_BUG`, `TEST_BUG`, `SPEC_AMBIGUITY`, `DESIGN_CONFLICT`, `ENV_OR_DRIFT`) and names the file to fix — and
`also` the files that must change with it. It only proposes: the CodeAgent changes the code, the developer
approves.

Live run 2026-12-03 (expense tracker): the fix of `ExpenseService.add_expense` changed what it returns, but its
caller `ExpenseController.add` was never changed with it, so every round the fix broke the page and was undone.
The analyst is now shown where the application calls the operations the failure is about, and a fix that
changes what callers rely on names them in `also`; they are changed in the same round and kept or undone as one.
"""

# implements: ENV-42, ENV-51

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, field_validator

from env.adapters.python import PythonAdapter
from env.artefacts.model import ProjectModel
from env.llm.client import LLMClient, LLMResult

from .code import class_context
from .prompts import load_prompt

# a Python traceback frame, or a pytest one (`/abs/path.py:29: NotImplementedError` — what a failing test reports)
FRAME = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<fn>\S+)'
                   r'|^(?P<ppath>\S+\.py):(?P<pline>\d+): ', re.MULTILINE)
if TYPE_CHECKING:
    from env.tools import ToolContext

CODE_DIR, TESTS_DIR = "03-code", "04-tests"
FULL_CODE = 40_000  # characters: a project this small is shown whole (Kaffeekasse, Jass-Tisch: ~30 000)
# lean mode: up to ~30k tokens of code in ONE call beats a tool loop with a cheap model (room booking 2026-12-06,
# 85 000 characters: the analyst spent its 8 tool rounds on lookups twice and never decided)
LEAN_FULL_CODE = 120_000
TST = re.compile(r"\bTST-\d{3,}\b")


PLACEHOLDERS = {"placeholder", "todo", "tbd", "xxx", "...", "…", "n/a", "string", "<explanation>", "<fix>"}


class AlsoFix(BaseModel):
    file: str
    fix: str


class FailureAnalysis(BaseModel):
    classification: Literal["CODE_BUG", "TEST_BUG", "SPEC_AMBIGUITY", "DESIGN_CONFLICT", "ENV_OR_DRIFT"]
    explanation: str
    file: str = ""
    fix: str = ""
    also: list[AlsoFix] = []  # files that must change together with `file` (e.g. the callers of a changed method)

    @field_validator("explanation", "fix")
    @classmethod
    def _no_placeholder(cls, v: str) -> str:
        """An answer forced after the tool rounds ran out came back as "CODE_BUG: placeholder", and a round changed
        code on it (room booking 2026-12-06): a placeholder is no answer, so the call is retried as invalid."""
        if v.strip().strip(".").lower() in PLACEHOLDERS:
            raise ValueError(f"{v!r} is a placeholder, not an analysis")
        return v


def failing_tests(project_root: Path, output: str, limit: int = 6000) -> str:
    """The source of the failing test functions named in the pytest output ("04-tests/x.py::test_y"): the analyst
    must see how a test sets up its data (run 2026-12-05: a test replaced `datetime` by a stand-in class, and two
    rounds changed correct code in opposite directions)."""
    out, seen = [], set()
    for path, name in re.findall(r"(\S+\.py)::(test_\w+)", output):
        if (path, name) in seen:
            continue
        seen.add((path, name))
        f = project_root / path if (project_root / path).exists() else project_root / TESTS_DIR / Path(path).name
        if not f.exists():
            continue
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        start = next((i for i, l in enumerate(lines) if re.match(rf"\s*def {name}\(", l)), None)
        if start is None:
            continue
        while start > 0 and lines[start - 1].lstrip().startswith("@"):
            start -= 1
        end = next((j for j in range(start + 1, len(lines)) if re.match(r"(@|def |class )", lines[j])), len(lines))
        out.append(f"# {path}\n" + "\n".join(lines[start:end]).rstrip())
        if sum(map(len, out)) > limit:
            break
    return "\n\n".join(out)[:limit] or "(not found)"


def callers(code_root: Path, names: set[str], files: list[str], limit: int = 15) -> list[str]:
    """Where the application calls the operations `names` (`.name(`), as `file:line: code` — what must change
    with a fix that changes what such an operation returns or raises. Definitions are not calls."""
    if not names:
        return []
    call = re.compile(r"\.(" + "|".join(sorted(map(re.escape, names))) + r")\(")
    out = []
    for rel in files:
        for i, line in enumerate((code_root / rel).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if call.search(line) and not line.lstrip().startswith("def "):
                out.append(f"{rel}:{i}: {line.strip()}")
    return out[:limit]


@dataclass
class Frame:
    file: str  # relative to 03-code
    line: int
    function: str
    symbol: str | None = None  # qualname of the code symbol around the line
    trace_id: str | None = None  # the design element that symbol realises


def locate(output: str, project_root: Path | str, adapter: PythonAdapter | None = None) -> list[Frame]:
    """Application frames of every traceback in `output` (innermost last), with symbol and design element."""
    root = (Path(project_root) / CODE_DIR).resolve()
    structure = (adapter or PythonAdapter()).extract_structure(root) if root.exists() else None
    frames = []
    for m in FRAME.finditer(output):
        path = Path(m["path"] or m["ppath"])
        try:
            rel = path.resolve().relative_to(root).as_posix() if path.is_absolute() else \
                path.as_posix().removeprefix(f"{CODE_DIR}/")  # pytest prints paths relative to the project
        except ValueError:
            continue  # a frame of the standard library, a package or a test file
        if not (root / rel).exists():
            continue
        line = int(m["line"] or m["pline"])
        sym = None
        if structure:
            around = [s for s in structure.symbols if s.file == rel and s.line <= line <= s.end_line]
            sym = min(around, key=lambda s: s.end_line - s.line, default=None)  # the innermost one
        owner = sym.trace_id if sym and sym.trace_id else None
        if sym and not owner and "." in sym.qualname:  # a method without its own trace: its class's
            cls = next((s for s in structure.symbols if s.qualname == sym.qualname.split(".")[0]), None)
            owner = cls.trace_id if cls else None
        fn = m["fn"] or (sym.qualname.split(".")[-1] if sym else "?")
        frames.append(Frame(rel, line, fn, sym.qualname if sym else None, owner))
    return frames


class FailureAnalyst:
    name = "FailureAnalyst"

    def __init__(self, llm: LLMClient, adapter: PythonAdapter | None = None):
        self.llm, self.adapter = llm, adapter or PythonAdapter()

    def analyse(self, model: ProjectModel, project_root: Path | str, failure: str, phase: str = "P6",
                output: str = "", tools: "ToolContext | None" = None,
                tried: str = "", verdicts: str = "") -> tuple[FailureAnalysis, list[Frame], LLMResult]:
        """With `tools`, the analyst may look further than the frames it is given (ADR 0018): other code, the
        element's history, the tests of a requirement, the full run output. A small project is shown whole, and the
        requirements the failing tests verify are shown with their acceptance criteria: they decide between test and
        code (live run 2026-12-04, Jass-Tisch: "I could not see jass_table.py", and four tests with seat 0 where
        REQ-002 says seats 1–4 were called a code bug, a test bug, a code bug, a design conflict, a code bug).
        `verdicts`: what earlier rounds decided about these failures."""
        from env.agents.registry import toolbox
        box, rounds = toolbox(self.name, "analyse", tools)
        root = Path(project_root) / CODE_DIR
        frames = locate(output or failure, project_root, self.adapter)
        files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.py")) if root.exists() else []
        code, design, seen = [], [], set()
        for f in frames[-3:]:
            lines = (root / f.file).read_text(encoding="utf-8", errors="replace").splitlines()
            lo, hi = max(0, f.line - 12), min(len(lines), f.line + 6)
            code.append(f"# {f.file} lines {lo + 1}-{hi}\n" + "\n".join(lines[lo:hi]))
            cid = self._class_of(model, f.trace_id)
            if cid and cid not in seen:
                seen.add(cid)
                design.append(class_context(model, cid))
        text = failure + "\n" + (output or "")
        named = {o.name for c in model.classes.values() for o in c.operations
                 if re.search(rf"\b{re.escape(o.name)}\(", text)} | {f.function for f in frames}
        # a test that fails on an assertion has no application frame: show the code of the operations it calls,
        # the most called first (live run 2026-12-03: "I could not read the code", three rounds in a row)
        structure = self.adapter.extract_structure(root) if root.exists() and len(code) < 3 else None
        if structure:
            calls = sorted(named, key=lambda n: -len(re.findall(rf"\.{re.escape(n)}\(", text)))
            shown = {(f.file, f.symbol) for f in frames}
            for n in calls:
                sym = next((x for x in structure.symbols if x.kind != "class" and x.qualname.endswith("." + n)
                            and (x.file, x.qualname) not in shown), None)
                if sym is None:
                    continue
                lines = (root / sym.file).read_text(encoding="utf-8", errors="replace").splitlines()
                code.append(f"# {sym.file} lines {sym.line}-{sym.end_line} ({sym.qualname}, called by the test)\n"
                            + "\n".join(lines[sym.line - 1:min(sym.end_line, sym.line + 39)]))
                shown.add((sym.file, sym.qualname))
                if len(code) >= 4:
                    break
        texts = {f: (root / f).read_text(encoding="utf-8", errors="replace") for f in files}
        involved = list(dict.fromkeys([*(f.file for f in frames), *(c.split(" lines ")[0].removeprefix("# ")
                                                                    for c in code)]))
        limit = LEAN_FULL_CODE if os.environ.get("ENV_LEAN", "1") == "1" else FULL_CODE
        whole = files if sum(map(len, texts.values())) <= limit else \
            [f for f in involved if f in texts and len(texts[f]) <= FULL_CODE // 2]
        if whole:  # whole files instead of snippets: the analyst sees how the pieces fit together
            code = [f"# {f} (whole file)\n{texts[f]}" for f in whole] + \
                [c for c in code if c.split(" lines ")[0].removeprefix("# ") not in whole]
        from env.agents.requirements import requirement_text
        rids = list(dict.fromkeys(r for tid in TST.findall(text) if tid in model.tests
                                  for r in model.tests[tid].verifies if r in model.requirements))
        # the fact that decides may sit in another requirement (seats 1–4 is REQ-002's, the failing tests are
        # REQ-008's): every requirement when they are few, the ones the failing tests verify first
        order = [*rids, *(r for r in model.requirements if r not in rids)]
        every = [requirement_text(model, r) for r in order]
        reqs = "\n\n".join(every if sum(map(len, every)) <= FULL_CODE // 4 else every[:max(4, len(rids))]) \
            or "(no requirement)"
        if whole == files and os.environ.get("ENV_LEAN", "1") == "1":
            box = None  # the whole project is in the prompt: one call, no tool loop (run 2026-12-05: 8 rounds, 115k tok)
        result = self.llm.call(self.name, load_prompt("failure.analyse"), {
            "tests": failing_tests(Path(project_root), text),
            "requirements": reqs, "verdicts": verdicts.strip() or "(none: this is the first analysis)",
            "failure": failure[-3000:], "code": "\n\n".join(code) or "(no application frame)",
            "callers": "\n".join(callers(root, named, files)) or "(none)",
            # its own section: prefixed to the failure it was cut off by `failure[-3000:]` (live run 2026-12-03)
            "tried": tried.strip() or "(nothing yet)",
            "frames": "\n".join(f"{f.file}:{f.line} in {f.function}" + (f" ({f.symbol}, {f.trace_id})" if f.symbol else "")
                                for f in frames) or "(none)",
            "design": "\n\n".join(design) or "(no traced design element)", "files": "\n".join(files) or "(none)"},
            FailureAnalysis, phase=phase, tools=box, max_rounds=rounds)
        analysis = result.value
        if analysis.file not in files:  # the LLM named a file that does not exist: take the innermost frame
            analysis.file = frames[-1].file if frames else ("app/main.py" if "app/main.py" in files else "")
        analysis.also = [a for a in analysis.also if a.file in files and a.file != analysis.file]
        return analysis, frames, result

    @staticmethod
    def _class_of(model: ProjectModel, eid: str | None) -> str | None:
        if not eid:
            return None
        if eid in model.classes:
            return eid
        return next((cid for cid, c in model.classes.items()
                     if any(x.id == eid for x in [*c.attributes, *c.operations])), None)
