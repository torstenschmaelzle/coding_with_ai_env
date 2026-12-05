"""DesignCritic (P3, ADR 0020): reviews the approved design before code is generated.

It answers the brief's P3 self-review — missing elements, unclear responsibilities, uncovered requirements — plus
inconsistencies between views and misleading names. The critic only proposes: each finding the developer ticks is
applied as a design change set (ADR 0017) and reviewed again in P2. Code checks every ID the critic cites.
"""

# implements: ENV-22, ENV-23, NFR-01

from typing import Literal

from pydantic import BaseModel, Field

from env.artefacts.model import ProjectModel
from env.llm.client import LLMClient, LLMResult

from .design import VIEWS
from .prompts import load_prompt

KINDS = ("missing_element", "unclear_responsibility", "uncovered_requirement", "inconsistency", "naming")
MAX_FINDINGS = 8


class CritiqueFinding(BaseModel):
    kind: Literal["missing_element", "unclear_responsibility", "uncovered_requirement", "inconsistency", "naming"]
    view: str = ""
    elements: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    why: str
    suggestion: str = ""


class Critique(BaseModel):
    findings: list[CritiqueFinding] = Field(default_factory=list)


def _design_text(model: ProjectModel) -> str:
    from env.render import diagrams, render
    return "\n".join(render(k, model) for k, _, _ in diagrams(model)) or "(no design)"


class DesignCritic:
    name = "DesignCritic"
    phase = "P3"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def critique(self, model: ProjectModel, rule_findings: list[str], tools=None, applied: list[dict] | None = None,
                 touched: list[str] | None = None) -> tuple[list[CritiqueFinding], list[str], LLMResult]:
        """The critic's findings, cleaned by code: unknown IDs dropped (and reported), unknown views emptied,
        duplicates removed, at most MAX_FINDINGS. `tools` is an env.tools.ToolContext (ADR 0018)."""
        from env.agents.registry import toolbox
        from env.agents.requirements import requirement_text
        from env.consistency.impact import owners
        box, rounds = toolbox(self.name, "critique", tools)
        reqs = "\n".join(requirement_text(model, rid) for rid in model.requirements) or "(none)"
        r = self.llm.call(self.name, load_prompt("design.critique"), {
            "requirements": reqs, "design": _design_text(model),
            "rule_findings": "\n".join(f"- {f}" for f in rule_findings) or "(none)",
            "applied": "\n".join(f"- {f.get('kind')}: {f.get('why')} → {f.get('suggestion') or '(no suggestion)'} "
                                 f"(about {', '.join((f.get('elements') or []) + (f.get('requirements') or []))})"
                                 for f in applied or []) or "(none — this is the first round)",
            "touched": ", ".join(touched or []) or "(none)"},
            Critique, phase=self.phase, tools=box, max_rounds=rounds)
        own = owners(model)
        known, warnings, out, seen = set(own), [], [], set()

        def norm(i: str) -> str:  # PlantUML aliases write IDs as NOD_001: the critic may copy that spelling
            return i.replace("_", "-") if i not in known and i.replace("_", "-") in known else i

        def is_req(i: str) -> bool:  # a requirement or one of its acceptance criteria (AC-…)
            return i in model.requirements or own.get(i) in model.requirements

        for f in r.value.findings:
            f.elements, f.requirements = [norm(e) for e in f.elements], [norm(q) for q in f.requirements]
            bad = [e for e in f.elements if e not in known] + [q for q in f.requirements if not is_req(q)]
            if bad:
                warnings.append(f"{f.kind}: unknown ID(s) {', '.join(bad)} dropped")
            f.elements = [e for e in dict.fromkeys(f.elements) if e in known]
            f.requirements = [q for q in dict.fromkeys(f.requirements) if is_req(q)]
            f.view = f.view if f.view in VIEWS else ""
            sig = (f.kind, tuple(f.elements), tuple(f.requirements), f.why.strip().lower()[:80])
            if not f.why.strip() or sig in seen:
                continue
            seen.add(sig)
            out.append(f)
        if applied:  # a verifying round: only what the applied findings and their changes are about (enforced)
            scope = set(touched or []) | {i for f in applied for i in (f.get("elements") or []) + (f.get("requirements") or [])}
            beyond = [f for f in out if not (set(f.elements) | set(f.requirements)) & scope]
            if beyond:
                warnings.append(f"{len(beyond)} new finding(s) outside the applied changes left out: a verifying "
                                "round only checks what was applied")
            out = [f for f in out if f not in beyond]
        if len(out) > MAX_FINDINGS:
            warnings.append(f"{len(out) - MAX_FINDINGS} finding(s) beyond the first {MAX_FINDINGS} dropped")
        return out[:MAX_FINDINGS], warnings, r
