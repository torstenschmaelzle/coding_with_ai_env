"""FailureAnalyst (ADR 0008, ADR 0015): why did the generated app fail, and what exactly must change?

Deterministic first: `locate` reads the traceback, maps every frame inside `03-code/` to the code symbol
around that line and, through its `# trace:` comment, to the design element — so the LLM is told precisely
which class and which requirement are involved instead of guessing. Then one call classifies the failure
(`CODE_BUG`, `TEST_BUG`, `SPEC_AMBIGUITY`, `ENV_OR_DRIFT`) and names ONE file and the fix. It only proposes:
the CodeAgent changes the code, the developer approves.
"""

# implements: ENV-42, ENV-51

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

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

CODE_DIR = "03-code"


class FailureAnalysis(BaseModel):
    classification: Literal["CODE_BUG", "TEST_BUG", "SPEC_AMBIGUITY", "ENV_OR_DRIFT"]
    explanation: str
    file: str = ""
    fix: str = ""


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
                output: str = "", tools: "ToolContext | None" = None) -> tuple[FailureAnalysis, list[Frame], LLMResult]:
        """With `tools`, the analyst may look further than the frames it is given (ADR 0018): other code, the
        element's history, the tests of a requirement, the full run output."""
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
        result = self.llm.call(self.name, load_prompt("failure.analyse"), {
            "failure": failure[-3000:], "code": "\n\n".join(code) or "(no application frame)",
            "frames": "\n".join(f"{f.file}:{f.line} in {f.function}" + (f" ({f.symbol}, {f.trace_id})" if f.symbol else "")
                                for f in frames) or "(none)",
            "design": "\n\n".join(design) or "(no traced design element)", "files": "\n".join(files) or "(none)"},
            FailureAnalysis, phase=phase, tools=box, max_rounds=rounds)
        analysis = result.value
        if analysis.file not in files:  # the LLM named a file that does not exist: take the innermost frame
            analysis.file = frames[-1].file if frames else ("app/main.py" if "app/main.py" in files else "")
        return analysis, frames, result

    @staticmethod
    def _class_of(model: ProjectModel, eid: str | None) -> str | None:
        if not eid:
            return None
        if eid in model.classes:
            return eid
        return next((cid for cid, c in model.classes.items()
                     if any(x.id == eid for x in [*c.attributes, *c.operations])), None)
