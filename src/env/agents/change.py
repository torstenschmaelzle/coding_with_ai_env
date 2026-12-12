"""ChangeAnalyst (ADR 0030): where does a change the developer asks for in their own words START?

The developer can ask for a change in every phase without choosing what it is. This agent only decides the earliest
artefact that has to change (requirements, design, code, or a bug to reproduce) and, where it is one element, which.
What else the change affects is not its job: the impact analysis follows the trace links from that starting point,
deterministically (consistency.impact), and the existing agents make the change (RequirementsAgent change set,
DesignAgent change set, CodeAgent). It sees the requirements with their criteria, the diagrams and the files.
"""

# implements: ENV-60, ENV-61, ENV-62, ENV-12

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from env.artefacts.model import ProjectModel
from env.llm.client import LLMClient, LLMResult

from .prompts import load_prompt

CODE_LIMIT = 80_000  # characters of code shown in full; our apps are far below it (a bigger app: its files listed)


class ChangeAnalysis(BaseModel):
    level: Literal["requirements", "design", "code", "bug"]
    target: str | None = None
    seeds: list[str] = []  # the IDs the change starts at (REQ-…, CLS-…, OP-…): the impact analysis follows from them
    reason: str = ""


class ChangeAnalyst:
    name = "ChangeAnalyst"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def analyse(self, model: ProjectModel, request: str, phase: str, diagrams: list[tuple[str, str]],
                project_root: Path | str, deployed: bool, kind: str | None = None,
                tests: str = "") -> LLMResult[ChangeAnalysis]:
        """ONE call with the whole project in view: every requirement with its criteria and rules, the whole design
        as PlantUML, every code file in full and the last test results. It decides the kind and the starting IDs;
        the trace links decide what else is affected (ADR 0030, ADR 0035). `kind`: what the developer chose, if
        anything — a different answer is shown to them to confirm, never applied silently."""
        from env.agents.requirements import requirement_text
        from env.render import diagrams as all_diagrams, render
        code = Path(project_root) / "03-code"
        files, used, listed = [], 0, []
        for p in sorted(code.rglob("*")) if code.exists() else []:
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            rel = p.relative_to(code).as_posix()
            text = p.read_text(encoding="utf-8", errors="replace") if p.suffix in (".py", ".html", ".css", ".js") else ""
            if text and used + len(text) <= CODE_LIMIT:
                files.append(f"--- {rel} ---\n{text}")
                used += len(text)
            else:
                listed.append(rel)
        if listed:
            files.append("(also: " + ", ".join(listed) + ")")
        reqs = "\n".join(requirement_text(model, rid) for rid in model.requirements) or "(none yet)"
        rules = "\n".join(f"- {bid}: {b.name} — {b.condition}" for bid, b in model.rules.items()) or "(none)"
        # the developer's answers in P1 are agreed behaviour too (departure board 2026-12-12: CLR-011 said which
        # station name the API gets, and a bug against it was called a requirement change)
        clar = "\n".join(f"- {cid}: {c.question} — {c.answer or c.assumption_if_unanswered or '(open)'}"
                         for cid, c in model.clarifications.items()) or "(none)"
        design = "\n".join(render(k, model) for k, _, _ in all_diagrams(model)) if model.use_cases else "(no design yet)"
        return self.llm.call(self.name, load_prompt("change.analyse"), {
            "request": request, "phase": phase, "deployed": "deployed" if deployed else "not deployed yet",
            "kind": kind or "(the developer let the system decide)", "requirements": reqs, "rules": rules,
            "clarifications": clar,
            "design": design, "diagrams": "\n".join(f"- {k} — {t}" for k, t in diagrams) or "(no design yet)",
            "files": "\n\n".join(files) or "(no code yet)", "tests": tests or "(no test run yet)"},
            ChangeAnalysis, phase=phase)
