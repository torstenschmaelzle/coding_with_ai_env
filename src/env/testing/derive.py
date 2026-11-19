"""Test plan (A16) derived deterministically from the approved model — no LLM decides *what* is tested.

One planned case per acceptance criterion: its Given/When/Then is the oracle, quoted verbatim, so the
expected value comes from the requirement and not from the code (oracle problem, testing lecture).
The TestAgent only fills in how to exercise the interface; it never sees the implementation.
"""

# implements: ENV-40

from dataclasses import dataclass

from env.artefacts.model import ProjectModel


@dataclass(frozen=True)
class PlannedCase:
    requirement: str  # REQ-…
    oracle_ref: str  # AC-…
    oracle_quote: str
    technique: str = "acceptance criterion"


def derive_test_plan(model: ProjectModel, scope: set[str] | None = None) -> dict[str, list[PlannedCase]]:
    """Requirement ID → planned cases. Requirements without acceptance criteria get none (shown as untested)."""
    plan: dict[str, list[PlannedCase]] = {}
    for rid, r in model.requirements.items():
        if scope is not None and rid not in scope:
            continue
        cases = [PlannedCase(rid, a.id, f"Given {a.given}, when {a.when}, then {a.then}") for a in r.acceptance]
        if cases:
            plan[rid] = cases
    return plan
