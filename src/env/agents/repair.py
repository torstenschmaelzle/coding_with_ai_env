"""RepairAgent (ADR 0028, ADR 0035): diagnoses AND fixes failing tests in ONE call that sees every failure, the
whole code and the whole tests. It says who is wrong (the code, the test, or a test that goes beyond its criterion)
and returns the changed files whole; the orchestrator runs the tests again, keeps what helped and puts back what
hurt. Every change is still reviewed at the gate.
"""

# implements: ENV-41, ENV-42, ENV-60, NFR-06

import re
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
    predicts: list[str] = []  # spec D2: the tests the written files are said to make pass


class NewFile(BaseModel):
    path: str
    content: str
    why: str = ""
    predicts: list[str] = []  # spec D2: the tests this change will make pass — the system checks it at once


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
    """03-code/ and 04-tests/ except the conftest, however the path is spelled ("./03-code/…", "a/../b", or the
    CodeAgent's own `app/…` style, which means 03-code/app/…)."""
    import posixpath
    rel = posixpath.normpath(path.strip().lstrip("/"))
    if rel.startswith("app/"):
        rel = f"{CODE_DIR}/{rel}"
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


def failing_test_files(root: Path, groups: list[dict]) -> set[str] | None:
    """The test files (relative to the project) holding a failing test of `groups`; None — every file — when a
    group names no test (the app does not start, pytest ran nothing): then any test may be the clue."""
    files = [p for p in sorted((root / TEST_DIR).rglob("test_*.py")) if "__pycache__" not in p.parts] \
        if (root / TEST_DIR).exists() else []
    out: set[str] = set()
    for g in groups:
        tests = g.get("tests") or []
        if not tests:
            return None
        for t in tests:
            m = re.fullmatch(r"TST-(\d+)", t)
            name = f"def test_tst{m.group(1)}_" if m else f"def {t}("
            hit = [p for p in files if name in p.read_text(encoding="utf-8", errors="replace")]
            if not hit:
                return None  # a test we cannot place: show them all rather than hide its file
            out.update(p.relative_to(root).as_posix() for p in hit)
    return out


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
        count = sum(int(g.get("count") or len(g.get("tests") or []) or 1) for g in groups)
        r = self.llm.call(self.name, load_prompt("repair.oneshot"), {
            "count": count, "failures": failures_text(groups, limit=30_000), "requirements": requirements_text(model),
            "interfaces": interfaces(model, self.adapter),
            "files": self._files(Path(project_root), failing_test_files(Path(project_root), groups)),
            "history": history or "(none)", "playbook": playbook()}, OneShotRepair, phase=phase)
        return self._apply(model, Path(project_root), r, tools)

    @staticmethod
    def _files(root: Path, tests: set[str] | None = None) -> str:
        """Every app file and every test file in `tests` (None: all), whole, up to the size limit; the other test
        files by name only. Test-volume experiment 2026-12-11: 173 passing tests were 80 % of the call and took it
        past ten minutes; a passing test the fix breaks is caught by the re-run (the round is put back) and seen by
        the next round."""
        texts, names, hidden, used = [], [], [], 0
        for d in (CODE_DIR, TEST_DIR):
            for p in sorted((root / d).rglob("*")) if (root / d).exists() else []:
                if not p.is_file() or "__pycache__" in p.parts or p.suffix not in SHOWN:
                    continue
                rel = p.relative_to(root).as_posix()
                if d == TEST_DIR and tests is not None and rel not in tests and p.name != "conftest.py":
                    hidden.append(rel)
                    continue
                text = p.read_text(encoding="utf-8", errors="replace")
                if used + len(text) > ALL_FILES_LIMIT:
                    names.append(rel)
                    continue
                used += len(text)
                texts.append(f"--- {rel} ---\n{text}")
        if names:
            texts.append("(not shown, too large together: " + ", ".join(names) + ")")
        if hidden:  # first: after the last file it read as part of that file
            texts.insert(0, "(test files whose tests all pass, not shown — they must keep passing: "
                         + ", ".join(hidden) + ")")
        return "\n\n".join(texts) or "(none)"

    def follow_up(self, model: ProjectModel, project_root: Path | str, missed: list[dict], phase: str,
                  tools: "ToolContext", history: str = "") -> LLMResult[RepairReport]:
        """Spec D2: ONE more call inside the round for what the round's change missed (a predicted test that did not
        pass, a test it broke), with each one's evidence; its files go through the same checks as the round's."""
        text = "\n\n".join(f"{m['test']}: predicted to {m['predicted']}, it {m['actual']}\n{m.get('evidence') or ''}"
                            for m in missed)
        r = self.llm.call(self.name, load_prompt("repair.followup"), {
            "playbook": playbook(), "missed": text or "(none)", "files": self._files(Path(project_root)),
            "history": history or "(none)"}, OneShotRepair, phase=phase)
        return self._apply(model, Path(project_root), r, tools)

    def _apply(self, model: ProjectModel, root: Path, r, tools: "ToolContext") -> LLMResult[RepairReport]:
        """Write an answer's files through the checks: conftest is the environment's, designed traces stay, a
        class file is merged against its design (what goes beyond it is a design gap), paths are checked."""
        from env.tools.workspace import SetAsideArg, WriteArg, set_aside_test, write_file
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
        written = {c.file for c in changed}
        report = RepairReport(summary=summary, changed=changed, remaining=answer.remaining, design_gaps=gaps,
                              refusals=notes, predicts=sorted({p for f in answer.files
                                                               if f.path.strip().lstrip("/") in written
                                                               for p in f.predicts}))
        return replace(r, value=report)


def _lost_traces(path: Path, new: str) -> list[str]:
    """The design elements (`# trace: CLS-…/OP-…/ATT-…`) the current file has and the new content does not."""
    import re
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    have = lambda text: set(re.findall(r"# trace: ((?:CLS|OP|ATT)-\d+)", text))
    return sorted(have(old) - have(new))
