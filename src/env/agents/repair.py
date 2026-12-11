"""RepairAgent (ADR 0028, ADR 0035): diagnoses AND fixes failing tests in ONE call that sees every failure, the
whole code and the whole tests. It says who is wrong (the code, the test, or a test that goes beyond its criterion)
and returns the changed files whole; the orchestrator runs the tests again, keeps what helped and puts back what
hurt. Every change is still reviewed at the gate.
"""

# implements: ENV-41, ENV-42, ENV-60, NFR-06

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from env.adapters.python import PythonAdapter
from env.artefacts.model import ProjectModel
from env.llm.client import LLMClient, LLMResult

from .code import CodeAgent, interfaces, is_design_gap, merge_class_file
from .prompts import load_prompt, playbook

if TYPE_CHECKING:
    from env.tools import ToolContext

CODE_DIR, TEST_DIR = "03-code", "04-tests"


class Changed(BaseModel):
    file: str
    why: str = ""


class Remaining(BaseModel):
    tests: list[str] = []
    kind: Literal["design_conflict", "spec_ambiguity", "wrong_regression_test", "environment_fault",
                  "unsolved"] = "unsolved"
    reason: str = ""
    elements: list[str] = []
    file: str = ""  # environment_fault: the environment file the cause sits in (conftest, the merge, a guard)
    evidence: str = ""  # environment_fault: the failing line the agent saw, quoted from its input


class DesignGap(BaseModel):
    element: str  # the designed class (CLS-…) whose file the fix needed to change beyond its design
    problem: str


class RepairReport(BaseModel):
    summary: str = ""
    changed: list[Changed] = []
    remaining: list[Remaining] = []
    design_gaps: list[DesignGap] = []  # what the fix needed that the design does not allow: goes upstream
    refusals: list[str] = []  # what the system did not write, each with its reason: shown to the next round


class NewFile(BaseModel):
    path: str
    content: str
    why: str = ""


class AsideProposal(BaseModel):
    test: str
    criterion: str = ""
    reason: str = ""


class OneShotRepair(BaseModel):
    summary: str = ""
    files: list[NewFile] = []
    set_aside: list[AsideProposal] = []
    remaining: list[Remaining] = []


CITATION = 30  # characters of the agent's evidence that must appear in what it was shown


def _squash(text: str) -> str:
    return " ".join(text.split())


def agent_may_write(path: str) -> bool:
    rel = path.strip().lstrip("/")
    return rel.startswith((f"{CODE_DIR}/", f"{TEST_DIR}/")) and rel != f"{TEST_DIR}/conftest.py"


def environment_fault_accepted(r: Remaining, shown: str) -> bool:
    """Spec D3: "the environment is wrong" is believed only when the file it names is one the agent may not change
    and the evidence it cites is really in the failures it was shown; otherwise a cheap model could use it to escape
    any hard failure."""
    cited = _squash(r.evidence)
    return (r.kind == "environment_fault" and bool(r.file) and not agent_may_write(r.file)
            and len(cited) >= CITATION and cited in _squash(shown))


ALL_FILES_LIMIT = 160_000  # characters of code and tests shown whole in one repair call
SHOWN = (".py", ".html", ".css", ".js", ".txt", ".json")


def requirements_text(model: ProjectModel) -> str:
    rows = []
    for rid, r in model.requirements.items():
        rows.append(f"{rid} {r.name}" + (f": {r.description}" if r.description else ""))
        rows += [f"  {a.id} Given {a.given} when {a.when} then {a.then}" for a in r.acceptance]
    rows += [f"{bid} (rule) {b.name}: {b.condition}" for bid, b in model.rules.items()]
    return "\n".join(rows) or "(none)"


def failures_text(groups: list[dict], limit: int = 14_000) -> str:
    out, used = [], 0
    for g in groups:
        tests = ", ".join(g.get("tests") or []) or g["key"]
        shown = g.get("evidence") or (g.get("output") or g["failure"])[-2500:]  # the evidence pack keeps the head
        block = f"--- {g['key']} ({tests})\n{shown}"
        if used + len(block) > limit:
            out.append(f"… {len(groups) - len(out)} more group(s)")
            break
        out.append(block)
        used += len(block)
    return "\n".join(out) or "(none)"


class RepairAgent:
    name = "RepairAgent"

    def __init__(self, llm: LLMClient, adapter: PythonAdapter | None = None):
        self.llm, self.adapter = llm, adapter or PythonAdapter()

    def repair(self, model: ProjectModel, project_root: Path | str, groups: list[dict], phase: str,
               tools: "ToolContext", history: str = "") -> LLMResult[RepairReport]:
        """ONE call: every failure, the whole code and the whole tests in view; it returns the changed files whole.
        They are written through the checked `write_file` / `set_aside_test` (paths inside 03-code/ and 04-tests/,
        Python must parse, a test set aside needs its criterion). Room booking 2026-12-06: a tool loop that read the
        files one by one stopped at its round cap with nothing fixed."""
        from env.tools.workspace import SetAsideArg, WriteArg, set_aside_test, write_file
        root = Path(project_root)
        texts, names, used = [], [], 0
        for d in (CODE_DIR, TEST_DIR):
            for p in sorted((root / d).rglob("*")) if (root / d).exists() else []:
                if not p.is_file() or "__pycache__" in p.parts or p.suffix not in SHOWN:
                    continue
                rel = p.relative_to(root).as_posix()
                text = p.read_text(encoding="utf-8", errors="replace")
                if used + len(text) > ALL_FILES_LIMIT:
                    names.append(rel)
                    continue
                used += len(text)
                texts.append(f"--- {rel} ---\n{text}")
        if names:
            texts.append("(not shown, too large together: " + ", ".join(names) + ")")
        count = sum(int(g.get("count") or len(g.get("tests") or []) or 1) for g in groups)
        r = self.llm.call(self.name, load_prompt("repair.oneshot"), {
            "count": count, "failures": failures_text(groups, limit=30_000), "requirements": requirements_text(model),
            "interfaces": interfaces(model, self.adapter), "files": "\n\n".join(texts) or "(none)",
            "history": history or "(none)", "playbook": playbook()}, OneShotRepair, phase=phase)
        answer, changed, notes, gaps = r.value, [], [], []
        owner = {f"{CODE_DIR}/{self.adapter.module_of(model, cid)}": cid for cid in model.classes}
        for f in answer.files:
            rel = f.path.strip().lstrip("/")
            content = f.content
            if rel.endswith("conftest.py"):
                notes.append(f"{rel}: the test setup is the environment's, not changed")
                continue
            lost = _lost_traces(root / rel, content) if rel.startswith(f"{CODE_DIR}/") else []
            if lost:  # a cut-off answer still parses (room booking 2026-12-06: the repository became a docstring)
                notes.append(f"{rel}: refused, it would remove designed {', '.join(lost)}")
                continue
            if rel in owner and (root / rel).is_file():
                # the same merge as the CodeAgent: names, signatures and traces stay as designed; what the fix
                # needed beyond the design is not written but goes upstream as a design gap (ADR 0035)
                content, problems = merge_class_file(self.adapter, model, owner[rel],
                                                     (root / rel).read_text(encoding="utf-8"), content, False,
                                                     CodeAgent(self.llm, self.adapter)._constructor)
                gaps += [DesignGap(element=owner[rel], problem=p) for p in problems if is_design_gap(p)]
                notes += [f"{rel}: {p}" for p in problems if not is_design_gap(p)]
            try:
                said = write_file(tools, WriteArg(path=rel, content=content))
            except ValueError as e:
                said = f"refused: {e}"
            if said.startswith("refused"):
                notes.append(f"{rel}: {said}")
            else:
                changed.append(Changed(file=rel, why=f.why))
        for a in answer.set_aside:
            said = set_aside_test(tools, SetAsideArg(test=a.test, criterion=a.criterion, reason=a.reason))
            if said.startswith("refused"):
                notes.append(f"set aside {a.test}: {said}")
        summary = answer.summary + (" — not applied: " + "; ".join(notes) if notes else "")
        report = RepairReport(summary=summary, changed=changed, remaining=answer.remaining, design_gaps=gaps,
                              refusals=notes)
        return replace(r, value=report)


def _lost_traces(path: Path, new: str) -> list[str]:
    """The design elements (`# trace: CLS-…/OP-…/ATT-…`) the current file has and the new content does not."""
    import re
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    have = lambda text: set(re.findall(r"# trace: ((?:CLS|OP|ATT)-\d+)", text))
    return sorted(have(old) - have(new))
