"""RepairAgent (ADR 0028): one agent that diagnoses AND fixes, with the whole app in reach and the tests in its hand.

Replaces, where it is configured, the split of FailureAnalyst (diagnoses from traceback snippets) and CodeAgent
(rewrites one class from a one-sentence instruction, without seeing the failing test). That split could not fix
tests the environment had written itself (live runs 2026-12-03): the fixer never saw the test, the analyst could
not read files or try a fix. Here one tool loop reads any file, writes code or tests, runs pytest, and repeats —
bounded by rounds, tokens and time (NFR-06), and every change is still reviewed at the gate.
"""

# implements: ENV-41, ENV-42, ENV-60, NFR-06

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

    def __init__(self, llm: LLMClient, adapter: PythonAdapter | None = None):
        self.llm, self.adapter = llm, adapter or PythonAdapter()

    def repair(self, model: ProjectModel, project_root: Path | str, groups: list[dict], phase: str,
               tools: "ToolContext", history: str = "", backend: str | None = None) -> LLMResult[RepairReport]:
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
