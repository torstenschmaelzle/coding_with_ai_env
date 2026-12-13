"""RequirementsAgent (P1): clarifying questions first, then a requirements draft (plan §2.1).

The LLM never writes patch syntax or IDs. It answers in a domain-shaped JSON (`RequirementsDraft`), and
`to_patch` turns that into a `ModelPatch` deterministically — robust with a small model, and every
reference the LLM got wrong is dropped and reported instead of corrupting the model.
"""

# implements: ENV-10, ENV-11, ENV-13

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from env.adapters.base import LanguageAdapter, PlatformConflict
from env.adapters.python import PythonAdapter
from env.artefacts.ops import ModelOp, ModelPatch
from env.llm.client import LLMClient, LLMResult

from .prompts import load_prompt

MAX_ROUNDS = 3  # question rounds, the pipeline's one rule (2026-12-11); "Skip all" ends them any time
# no cap on the questions of a round: the agent asks every open question it has (departure board 2026-12-11: a
# cap of 8 left the rest to later rounds, so a cap of rounds would cut off questions it already knew)
Flag = Literal["ambiguous", "untestable", "conflict", "adapted"]  # adapted: rewritten as its platform equivalent


class ClarifyingQuestion(BaseModel):
    question: str
    why: str = ""
    options: list[str] = []
    assumption_if_unanswered: str = ""


class ClarifyOutput(BaseModel):
    questions: list[ClarifyingQuestion] = []
    ready: bool = False


class Clarification(BaseModel):
    """A question as asked in the UI, with the developer's answer (None = take the assumption)."""

    question: str
    answer: str | None = None
    why: str = ""
    options: list[str] = []
    assumption_if_unanswered: str = ""


class DraftCriterion(BaseModel):
    given: str
    when: str
    then: str


class DraftRequirement(BaseModel):
    key: str
    name: str
    description: str = ""
    kind: Literal["functional", "non_functional"]
    priority: Literal["must", "should", "could"] = "must"
    nfr_category: Literal["performance", "security", "usability", "reliability", "constraint"] | None = None
    acceptance: list[DraftCriterion] = []
    flags: list[Flag] = []
    based_on_questions: list[int] = []


class DraftRule(BaseModel):
    key: str
    name: str
    condition: str
    requirement_keys: list[str] = []


class DraftTerm(BaseModel):
    term: str
    description: str = ""
    synonyms: list[str] = []


class RequirementsDraft(BaseModel):
    requirements: list[DraftRequirement]
    business_rules: list[DraftRule] = []
    glossary: list[DraftTerm] = []


@dataclass
class DraftResult:
    draft: RequirementsDraft
    patch: ModelPatch
    warnings: list[str] = field(default_factory=list)
    llm: LLMResult | None = None


def _answered(clarifications: list[Clarification]) -> str:
    if not clarifications:
        return "(none)"
    return "\n".join(f"{i}: {c.question} → {c.answer if c.answer else f'(no answer; assume: {c.assumption_if_unanswered})'}"
                     for i, c in enumerate(clarifications))


def platform_question(conflicts: list[PlatformConflict],
                      questions: list[ClarifyingQuestion]) -> ClarifyingQuestion | None:
    """The "I can only build X; I will do Y instead — OK?" question for what the description asks outside the
    platform, or None if there is no conflict or the LLM already asked about it."""
    if not conflicts:
        return None
    asked = " ".join(f"{q.question} {q.assumption_if_unanswered}" for q in questions).lower()
    if "can only build" in asked or any(c.found.lower() in asked for c in conflicts):
        return None
    wants = ", ".join(f"{c.asked} (\"{c.found}\")" for c in conflicts)
    instead = "; ".join(dict.fromkeys(c.instead for c in conflicts))
    return ClarifyingQuestion(
        question=f"I can only build Python apps (a FastAPI web app or a command-line program, tested with pytest). "
                 f"Your description asks for {wants}. I will build {instead} instead — OK?",
        why="Requirements must be buildable and testable here; otherwise the generated tests can never pass.",
        options=["OK, build the Python equivalent", "No, I need exactly what I described (out of scope here)"],
        assumption_if_unanswered=f"Build the Python equivalent: {instead}.")


class RequirementsAgent:
    name = "RequirementsAgent"
    phase = "P1"

    def __init__(self, llm: LLMClient, adapter: LanguageAdapter | None = None):
        self.llm = llm
        self.adapter = adapter or PythonAdapter()  # the platform: what can be built at all (ADR 0003)

    def clarify(self, description: str, answered: list[Clarification], round: int) -> LLMResult[ClarifyOutput]:
        if round > MAX_ROUNDS:  # loop cap enforced in code (NFR-06)
            return LLMResult(ClarifyOutput(questions=[], ready=True), cached=False, repairs=0,
                             prompt_tokens=0, completion_tokens=0)
        result = self.llm.call(self.name, load_prompt("requirements.clarify"), {
            "description": description, "answered": _answered(answered), "round": round,
            "max_rounds": MAX_ROUNDS, "platform": self.adapter.platform}, ClarifyOutput, phase=self.phase)
        questions = list(result.value.questions)
        if round == 1:  # backstop: a request outside the platform is always asked first, whatever the LLM did
            missed = platform_question(self.adapter.platform_conflicts(description), questions)
            if missed:
                questions.insert(0, missed)
        result.value = ClarifyOutput(questions=questions,
                                     ready=result.value.ready and not questions)
        return result

    def draft(self, description: str, clarifications: list[Clarification], feedback: str = "",
              previous: dict | None = None) -> DraftResult:
        result = self.llm.call(self.name, load_prompt("requirements.draft"), {
            "description": description, "platform": self.adapter.platform,
            "answered": _answered(clarifications),
            "previous": json.dumps(previous, ensure_ascii=False, indent=1) if previous else "(none)",
            "feedback": feedback or "(none)",
        }, RequirementsDraft, phase=self.phase)
        patch, warnings = self.to_patch(result.value, clarifications, result.provenance)
        return DraftResult(result.value, patch, warnings, result)

    def revise_one(self, model, description: str, rid: str, feedback: str, allow_remove: bool = False):
        """Change ONE requirement as the developer asks; criteria that stay keep their AC- IDs. With `allow_remove`
        (reconcile) the agent may instead remove a requirement that says nothing another one does not already say:
        rewriting was its only option, and it left an empty shell nothing could test (tic-tac-toe run 2026-12-11)."""
        result = self.llm.call(self.name, load_prompt("requirements.revise"), {
            "description": description, "requirement": requirement_text(model, rid), "others": _others(model, rid),
            "feedback": feedback}, RevisedRequirement, phase=self.phase)
        why = result.value.remove.strip()
        if why and allow_remove:
            from env.artefacts.reconcile import removal_ops
            ops = removal_ops(model, "requirement", [rid], f"removed: {why}"[:200])
            return ModelPatch(agent=self.name, phase="P1", provenance=result.provenance, summary=f"{rid} removed",
                              ops=ops), [], result
        warnings = [f"{rid}: the agent proposed removing it ({why}) — kept, only reconciling may remove"] if why else []
        patch, more = requirement_patch(model, rid, result.value, f"developer asked: {feedback}"[:200],
                                        provenance=result.provenance, agent=self.name)
        return patch, warnings + more, result

    def check(self, model, rid: str) -> tuple[list[Conflict], LLMResult]:
        """Does `rid` contradict or duplicate another requirement? Unknown partners are ignored."""
        if len(model.requirements) < 2:
            return [], LLMResult(ConflictList(), cached=True, repairs=0, prompt_tokens=0, completion_tokens=0)
        result = self.llm.call(self.name, load_prompt("requirements.check"), {
            "requirement": requirement_text(model, rid), "others": _others(model, rid)}, ConflictList, phase=self.phase)
        found = []
        for raw in result.value.conflicts:
            try:
                c = Conflict(other=str(raw.get("with", "")), kind=raw.get("kind"), reason=str(raw.get("reason", "")))
            except ValueError:
                continue
            if c.other in model.requirements and c.other != rid:
                found.append(c)
        return found, result

    def to_patch(self, draft: RequirementsDraft, clarifications: list[Clarification],
                 provenance: str = "LIVE") -> tuple[ModelPatch, list[str]]:
        ops: list[ModelOp] = []
        warnings: list[str] = []
        used_q = sorted({i for r in draft.requirements for i in r.based_on_questions if 0 <= i < len(clarifications)})
        q_handle = {i: f"$q{i}" for i in used_q}
        for i in used_q:
            c = clarifications[i]
            ops.append(ModelOp(op="add", kind="clarification", id=q_handle[i], reason="asked in P1", fields={
                "name": c.question[:80], "question": c.question, "answer": c.answer, "options": c.options,
                "assumption_if_unanswered": c.assumption_if_unanswered or None}))

        r_handle = {r.key: f"$r{n}" for n, r in enumerate(draft.requirements)}
        for n, r in enumerate(draft.requirements):
            sources = []
            for i in r.based_on_questions:
                if i in q_handle:
                    sources.append(q_handle[i])
                else:
                    warnings.append(f"requirement {r.key} refers to unknown question {i}")
            ops.append(ModelOp(op="add", kind="requirement", id=r_handle[r.key], reason="derived from the description",
                               fields={"name": r.name, "description": r.description, "kind": r.kind,
                                       "priority": r.priority, "nfr_category": r.nfr_category, "flags": r.flags,
                                       "source_clarifications": sources,
                                       "acceptance": [{"id": f"$a{n}_{j}", **ac.model_dump()}
                                                      for j, ac in enumerate(r.acceptance)]}))

        for n, b in enumerate(draft.business_rules):
            ops.append(ModelOp(op="add", kind="business_rule", id=f"$b{n}", reason="rule stated in the requirements",
                               fields={"name": b.name, "condition": b.condition}))
            for key in b.requirement_keys:
                if key in r_handle:
                    ops.append(ModelOp(op="link", kind="trace", id=f"$b{n}", reason=f"rule comes from {key}",
                                       fields={"target": r_handle[key], "type": "derives"}))
                else:
                    warnings.append(f"business rule {b.key} refers to unknown requirement {key}")

        for n, g in enumerate(draft.glossary):
            ops.append(ModelOp(op="add", kind="glossary_term", id=f"$t{n}", reason="domain term",
                               fields={"name": g.term, "description": g.description, "synonyms": g.synonyms}))

        summary = (f"{len(draft.requirements)} requirement(s), {len(draft.business_rules)} business rule(s), "
                   f"{len(draft.glossary)} glossary term(s), {len(used_q)} clarification(s)")
        return ModelPatch(agent=self.name, phase=self.phase, ops=ops, summary=summary,
                          provenance=provenance), warnings


# ---------------------------------------------------------------- one requirement at a time (ADR 0014)
class RevisedCriterion(BaseModel):
    ref: str | None = None  # AC-… of a criterion that is kept
    given: str
    when: str
    then: str


class RevisedRequirement(BaseModel):
    name: str
    description: str = ""
    kind: Literal["functional", "non_functional"]
    priority: Literal["must", "should", "could"] = "must"
    nfr_category: Literal["performance", "security", "usability", "reliability", "constraint"] | None = None
    acceptance: list[RevisedCriterion] = []
    flags: list[Flag] = []
    remove: str = ""  # why this requirement says nothing of its own: it goes (reconcile only)


class Conflict(BaseModel):
    other: str  # REQ-… it conflicts with
    kind: Literal["contradiction", "duplicate"]
    reason: str


class ConflictList(BaseModel):
    conflicts: list[dict] = []


def requirement_text(model, rid: str) -> str:
    r = model.requirements[rid]
    lines = [f"{rid} [{r.kind}, {r.priority}] {r.name}" + (f": {r.description}" if r.description else "")]
    lines += [f"  {a.id}: given {a.given}; when {a.when}; then {a.then}" for a in r.acceptance]
    return "\n".join(lines)


def _others(model, rid: str) -> str:
    return "\n".join(requirement_text(model, o) for o in model.requirements if o != rid) or "(none)"


def _dropped_criteria_ops(model, ops: list[ModelOp], reason: str) -> list[ModelOp]:
    """Updates of requirements that drop existing criteria: what referred to those criteria lets go of them."""
    from env.artefacts.reconcile import reference_cleanup
    gone: set[str] = set()
    for op in ops:
        if op.op == "update" and op.kind == "requirement" and op.id in model.requirements and "acceptance" in op.fields:
            kept = {a["id"] for a in op.fields["acceptance"]}
            gone |= {a.id for a in model.requirements[op.id].acceptance} - kept
    return reference_cleanup(model, ops, gone, reason) if gone else []


def requirement_patch(model, rid: str, rev: RevisedRequirement, reason: str, provenance: str = "EDITED",
                      agent: str = "developer", cleanup: bool = True) -> tuple[ModelPatch, list[str]]:
    """One `update` of a requirement: kept criteria keep their AC- IDs, new ones get handles, the rest go."""
    old = model.requirements[rid]
    existing = {a.id for a in old.acceptance}
    warnings, acceptance = [], []
    for j, a in enumerate(rev.acceptance):
        if a.ref and a.ref not in existing:
            warnings.append(f"{rid}: criterion {a.ref} does not exist, added as a new one")
        keep = a.ref if a.ref in existing else f"$ac_{rid.lower().replace('-', '_')}_{j}"  # unique per requirement:
        # a change set modifies several requirements in ONE patch (Kaffeekasse run 2026-12-04: $ac_1 defined twice)
        acceptance.append({"id": keep, "given": a.given, "when": a.when, "then": a.then})
    fields = {"name": rev.name, "description": rev.description, "kind": rev.kind, "priority": rev.priority,
              "nfr_category": rev.nfr_category, "flags": list(rev.flags), "acceptance": acceptance}
    ops = [ModelOp(op="update", kind="requirement", id=rid, fields=fields, reason=reason)]
    if cleanup:
        ops += _dropped_criteria_ops(model, ops, reason)
    return ModelPatch(agent=agent, phase="P1", provenance=provenance, summary=f"{rid} {rev.name}", ops=ops), warnings


def form_to_revision(model, rid: str, form: dict) -> RevisedRequirement:
    """The edit form of one requirement card → the same shape the agent returns."""
    old = model.requirements[rid]
    rows, i = [], 0
    while f"given_{i}" in form or f"ac_{i}" in form:
        given, when, then = (str(form.get(f"{k}_{i}", "")).strip() for k in ("given", "when", "then"))
        if given or when or then:
            rows.append(RevisedCriterion(ref=str(form.get(f"ac_{i}", "")) or None, given=given, when=when, then=then))
        i += 1
    return RevisedRequirement(
        name=str(form.get("name", old.name)).strip() or old.name, description=str(form.get("description", "")).strip(),
        kind=form.get("kind") or old.kind, priority=form.get("priority") or old.priority,
        nfr_category=old.nfr_category, acceptance=rows, flags=[f for f in old.flags if f != "conflict"])




def current_draft(draft: dict | None, resolved: dict, model) -> dict | None:
    """The last draft as the agent wrote it, with each requirement replaced by its current text in the model,
    so "revise everything" builds on the developer's edits instead of on the original answer."""
    if not draft:
        return None
    out = json.loads(json.dumps(draft))
    for n, r in enumerate(out.get("requirements", [])):
        rid = resolved.get(f"$r{n}")
        cur = model.requirements.get(rid) if rid else None
        if cur is None:
            continue
        r.update({"name": cur.name, "description": cur.description, "kind": cur.kind, "priority": cur.priority,
                  "flags": list(cur.flags),
                  "acceptance": [{"given": a.given, "when": a.when, "then": a.then} for a in cur.acceptance]})
    return out


# ---------------------------------------------------------------- change sets (ADR 0016)
class RevisedRule(BaseModel):
    name: str
    condition: str


class ChangeItem(BaseModel):
    action: Literal["modify", "add", "remove"]
    ref: str | None = None
    reason: str = ""
    requirement: RevisedRequirement | None = None
    rule: RevisedRule | None = None  # a business rule (BR-…) instead of a requirement: tic-tac-toe 2026-12-12,
    # BR-009 "no score" contradicted the score ticket and no agent could change it


class ChangeSet(BaseModel):
    changes: list[ChangeItem] = []
    questions: list[ClarifyingQuestion] = []
    fundamental: bool = False
    reason: str = ""


def assess_change(agent: "RequirementsAgent", model, description: str, request: str,
                  answered: list[Clarification]) -> LLMResult[ChangeSet]:
    """The change set a requirement change needs: modified, new and removed requirements, open questions, and
    whether it is fundamental (ADR 0016). Nothing is applied here."""
    reqs = "\n".join(requirement_text(model, rid) for rid in model.requirements) or "(none)"
    rules = "\n".join(f"{bid} {b.name}: {b.condition}" for bid, b in model.rules.items()) or "(none)"
    return agent.llm.call(agent.name, load_prompt("requirements.assess"), {
        "description": description, "requirements": reqs, "rules": rules, "request": request,
        "answered": _answered(answered)}, ChangeSet, phase="P7")


def _rule_ops(model, c: ChangeItem, n: int, why: str, marks: dict[str, str], warnings: list[str]) -> list[ModelOp]:
    """A business rule in a change set: modified, added or removed like a requirement (marks drive the impact)."""
    from env.artefacts.reconcile import removal_ops
    if c.action in ("modify", "remove") and c.ref not in model.rules:
        warnings.append(f"{c.action} {c.ref!r}: no such business rule — ignored")
        return []
    if c.action == "remove":
        marks[c.ref] = "removed"
        return removal_ops(model, "business_rule", [c.ref], why)
    if c.rule is None:
        warnings.append(f"{c.action} {c.ref or ''}: no rule given — ignored")
        return []
    fields = {"name": c.rule.name, "condition": c.rule.condition}
    if c.action == "modify":
        marks[c.ref] = "changed"
        return [ModelOp(op="update", kind="business_rule", id=c.ref, fields=fields, reason=why)]
    marks[f"$rule{n}"] = "new"
    return [ModelOp(op="add", kind="business_rule", id=f"$rule{n}", reason=why, fields=fields)]


def change_set_patch(model, cs: ChangeSet, ticket: str) -> tuple[ModelPatch, dict[str, str], list[str]]:
    """One ModelPatch for the whole change set, the marks it leaves (handle or ID -> new / changed / removed),
    and warnings for references the agent got wrong. Removed requirements take their traces with them."""
    from env.artefacts.reconcile import removal_ops
    ops: list[ModelOp] = []
    marks: dict[str, str] = {}
    warnings: list[str] = []
    for n, c in enumerate(cs.changes):
        why = f"{ticket}: {c.reason}".strip(": ") or ticket
        if c.rule is not None or (c.ref or "").startswith("BR-"):
            ops += _rule_ops(model, c, n, why, marks, warnings)
            continue
        if c.action in ("modify", "remove") and c.ref not in model.requirements:
            warnings.append(f"{c.action} {c.ref!r}: no such requirement — ignored")
            continue
        if c.action == "remove":
            ops += removal_ops(model, "requirement", [c.ref], why)
            marks[c.ref] = "removed"
        elif c.requirement is None:
            warnings.append(f"{c.action} {c.ref or ''}: no requirement given — ignored")
        elif c.action == "modify":
            patch, w = requirement_patch(model, c.ref, c.requirement, why, agent="RequirementsAgent", cleanup=False)
            ops += patch.ops
            warnings += w
            marks[c.ref] = "changed"
        else:
            r = c.requirement
            ops.append(ModelOp(op="add", kind="requirement", id=f"$new{n}", reason=why, fields={
                "name": r.name, "description": r.description, "kind": r.kind, "priority": r.priority,
                "nfr_category": r.nfr_category, "flags": list(r.flags),
                "acceptance": [{"id": f"$newac{n}_{j}", "given": a.given, "when": a.when, "then": a.then}
                               for j, a in enumerate(r.acceptance)]}))
            marks[f"$new{n}"] = "new"
    ops += _dropped_criteria_ops(model, ops, ticket)  # once for the whole set: two updates may touch one test
    return ModelPatch(agent="RequirementsAgent", phase="P1", summary=f"{ticket}: change set", ops=ops,
                      provenance="LIVE"), marks, warnings
