"""RepairAgent (ADR 0028): one agent that diagnoses AND fixes, with the whole app in reach and the tests in its hand.

Replaces, where it is configured, the split of FailureAnalyst (diagnoses from traceback snippets) and CodeAgent
(rewrites one class from a one-sentence instruction, without seeing the failing test). That split could not fix
tests the environment had written itself (live runs 2026-12-03): the fixer never saw the test, the analyst could
not read files or try a fix. Here one tool loop reads any file, writes code or tests, runs pytest, and repeats —
bounded by rounds, tokens and time (NFR-06), and every change is still reviewed at the gate.
"""

# implements: ENV-41, ENV-42, ENV-60, NFR-06

import os
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from env.adapters.python import PythonAdapter
from env.artefacts.model import ProjectModel
from env.llm.client import LLMClient, LLMResult

from .code import interfaces
from .prompts import load_prompt

if TYPE_CHECKING:
    from env.tools import ToolContext

CODE_DIR, TEST_DIR = "03-code", "04-tests"


class Changed(BaseModel):
    file: str
    why: str = ""


class Remaining(BaseModel):
    tests: list[str] = []
    kind: Literal["design_conflict", "spec_ambiguity", "wrong_regression_test", "unsolved"] = "unsolved"
    reason: str = ""
    elements: list[str] = []


class RepairReport(BaseModel):
    summary: str = ""
    changed: list[Changed] = []
    remaining: list[Remaining] = []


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
        block = f"--- {g['key']} ({tests})\n{(g.get('output') or g['failure'])[-2500:]}"
        if used + len(block) > limit:
            out.append(f"… {len(groups) - len(out)} more group(s): use run_tests to see them")
            break
        out.append(block)
        used += len(block)
    return "\n".join(out) or "(none)"


class RepairAgent:
    name = "RepairAgent"

    def __init__(self, llm: LLMClient, adapter: PythonAdapter | None = None, one_call: bool | None = None):
        self.llm, self.adapter = llm, adapter or PythonAdapter()
        # lean mode (default): ONE call that sees every file and returns the fixed files, no tool loop (ADR 0034)
        self.one_call = os.environ.get("ENV_LEAN", "1") == "1" if one_call is None else one_call

    def repair(self, model: ProjectModel, project_root: Path | str, groups: list[dict], phase: str,
               tools: "ToolContext", history: str = "", backend: str | None = None) -> LLMResult[RepairReport]:
        if self.one_call:
            return self.repair_once(model, project_root, groups, phase, tools, history)
        from env.agents.registry import tool_step, toolbox
        box, rounds = toolbox(self.name, "repair", tools, backend)
        step = tool_step(self.name, "repair")
        root = Path(project_root)
        files = sorted(p.relative_to(root).as_posix() for d in (CODE_DIR, TEST_DIR) if (root / d).exists()
                       for p in (root / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        count = sum(int(g.get("count") or len(g.get("tests") or []) or 1) for g in groups)
        return self.llm.call(self.name, load_prompt("repair.session"), {
            "count": count, "failures": failures_text(groups), "requirements": requirements_text(model),
            "interfaces": interfaces(model, self.adapter), "files": "\n".join(files) or "(none)",
            "history": history or "(none)"}, RepairReport, phase=phase, tools=box, max_rounds=rounds,
            token_budget=step.token_budget, timeout=step.timeout,
            usd_budget=step.usd_budget)

    def repair_once(self, model: ProjectModel, project_root: Path | str, groups: list[dict], phase: str,
                    tools: "ToolContext", history: str = "") -> LLMResult[RepairReport]:
        """ONE call: every failure, the whole code and the whole tests in view; it returns the changed files whole.
        They are written through the same checked `write_file` / `set_aside_test` the tool loop uses (paths inside
        03-code/ and 04-tests/, Python must parse, a test set aside needs its criterion). Room booking 2026-12-06: the
        tool loop spent its rounds reading files one by one and stopped at the round cap with nothing fixed."""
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
            "history": history or "(none)"}, OneShotRepair, phase=phase)
        answer, changed, notes = r.value, [], []
        for f in answer.files:
            rel = f.path.strip().lstrip("/")
            if rel.endswith("conftest.py"):
                notes.append(f"{rel}: the test setup is the environment's, not changed")
                continue
            lost = _lost_traces(root / rel, f.content) if rel.startswith(f"{CODE_DIR}/") else []
            if lost:  # a cut-off answer still parses (room booking 2026-12-06: the repository became a docstring)
                notes.append(f"{rel}: refused, it would remove designed {', '.join(lost)}")
                continue
            try:
                said = write_file(tools, WriteArg(path=rel, content=f.content))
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
        report = RepairReport(summary=summary, changed=changed, remaining=answer.remaining)
        return replace(r, value=report)


def _lost_traces(path: Path, new: str) -> list[str]:
    """The design elements (`# trace: CLS-…/OP-…/ATT-…`) the current file has and the new content does not."""
    import re
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    have = lambda text: set(re.findall(r"# trace: ((?:CLS|OP|ATT)-\d+)", text))
    return sorted(have(old) - have(new))
