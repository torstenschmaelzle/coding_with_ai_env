"""DesignCritic (P3, ADR 0020): reviews the approved design before code is generated.

It answers the brief's P3 self-review — missing elements, unclear responsibilities, uncovered requirements — plus
inconsistencies between views and misleading names. The critic only proposes: each finding the developer ticks is
applied as a design change set (ADR 0017) and reviewed again in P2. Code checks every ID the critic cites.
"""

# implements: ENV-22, ENV-23, NFR-01

from typing import Literal

from pydantic import BaseModel, Field, model_validator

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
    # does leaving it make the app wrong (behaviour, a requirement, two views the code cannot both follow)? False:
    # how the diagrams present things. Only these are applied; a round without one ends refinement (2026-12-11)
    affects_app: bool = True

    @model_validator(mode="after")
    def _code_facing_always_counts(self) -> "CritiqueFinding":
        """What the code is built from — an operation, an attribute, a signature, a route, an uncovered requirement —
        always affects the app, whatever the critic marked: departure board 2026-12-11, a broken signature was
        marked "diagram only" and left out of refinement."""
        text = f"{self.why} {self.suggestion}".lower()
        if self.kind == "uncovered_requirement" or any(e.startswith(("OP-", "ATT-")) for e in self.elements) or \
                any(w in text for w in ("signature", "parameter", "return type", "route", "endpoint")):
            self.affects_app = True
        return self


def finding_key(f: "CritiqueFinding | dict") -> str:
    """What a finding is about, independent of its wording: its kind and the IDs it cites (spec D8)."""
    d = f if isinstance(f, dict) else f.model_dump()
    kind = f"{d['kind']}/{d['rule']}" if d.get("rule") else d["kind"]  # a rule finding: its rule, not only "inconsistency"
    return f"{kind}:{','.join(sorted(set(d.get('elements') or []) | set(d.get('requirements') or [])))}"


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

    def critique(self, model: ProjectModel, rule_findings: list[str], scope: list[str] | None = None,
                 decided: set[str] = frozenset()) -> tuple[list[CritiqueFinding], list[str], LLMResult]:
        """ONE review (every view as PlantUML, every requirement), cleaned by code: unknown IDs dropped (and
        reported), unknown views emptied, duplicates removed, at most MAX_FINDINGS. `scope`: after a change, only
        these elements are reviewed — a finding that cites none of them is dropped (critics invent problems, and
        more so the more they are asked to look at)."""
        from env.agents.requirements import requirement_text
        from env.consistency.impact import owners
        reqs = "\n".join(requirement_text(model, rid) for rid in model.requirements) or "(none)"
        r = self.llm.call(self.name, load_prompt("design.critique"), {
            "requirements": reqs, "design": _design_text(model),
            "rule_findings": "\n".join(f"- {f}" for f in rule_findings) or "(none)",
            "scope": ("ONLY these elements changed — review them and what they directly touch, nothing else: "
                      + ", ".join(scope)) if scope else "the whole design (a new design)",
            "decided": "\n".join(f"- {k}" for k in sorted(decided)) or "(none)"},
            Critique, phase=self.phase)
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
            if finding_key(f) in decided:  # applied or dismissed by the developer in an earlier round (spec D8)
                warnings.append(f"already decided: {finding_key(f)}")
                continue
            out.append(f)
        if scope:
            inside = set(scope)
            beyond = [f for f in out if not (set(f.elements) | set(f.requirements)) & inside]
            if beyond:
                warnings.append(f"{len(beyond)} finding(s) about elements the change did not touch left out")
            out = [f for f in out if f not in beyond]
        if len(out) > MAX_FINDINGS:
            warnings.append(f"{len(out) - MAX_FINDINGS} finding(s) beyond the first {MAX_FINDINGS} dropped")
        return out[:MAX_FINDINGS], warnings, r
