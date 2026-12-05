"""ChangeAnalyst (ADR 0030): where does a change the developer asks for in their own words START?

The developer can ask for a change in every phase without choosing what it is. This agent only decides the earliest
artefact that has to change (requirements, design, code, or a bug to reproduce) and, where it is one element, which.
What else the change affects is not its job: the impact analysis follows the trace links from that starting point,
deterministically (consistency.impact), and the existing agents make the change (RequirementsAgent change set,
DesignAgent change set, CodeAgent). Read-only tools give it the whole project to look at.
"""

# implements: ENV-60, ENV-61, ENV-62, ENV-12

from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from env.artefacts.model import ProjectModel
from env.llm.client import LLMClient, LLMResult

from .prompts import load_prompt

if TYPE_CHECKING:
    from env.tools import ToolContext


class ChangeAnalysis(BaseModel):
    level: Literal["requirements", "design", "code", "bug"]
    target: str | None = None
    reason: str = ""


class ChangeAnalyst:
    name = "ChangeAnalyst"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def analyse(self, model: ProjectModel, request: str, phase: str, diagrams: list[tuple[str, str]],
                project_root: Path | str, deployed: bool, tools: "ToolContext | None" = None) -> LLMResult[ChangeAnalysis]:
        from env.agents.registry import toolbox
        box, rounds = toolbox(self.name, "analyse", tools)
        code = Path(project_root) / "03-code"
        files = sorted(p.relative_to(code).as_posix() for p in code.rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts) if code.exists() else []
        reqs = "\n".join(f"- {rid} {r.name}" for rid, r in model.requirements.items()) or "(none yet)"
        return self.llm.call(self.name, load_prompt("change.analyse"), {
            "request": request, "phase": phase, "deployed": "deployed" if deployed else "not deployed yet",
            "requirements": reqs, "diagrams": "\n".join(f"- {k} — {t}" for k, t in diagrams) or "(no design yet)",
            "files": "\n".join(files) or "(no code yet)"}, ChangeAnalysis, phase=phase, tools=box, max_rounds=rounds)
