"""Phase graph. P1: clarify ⟲ questions gate → draft → P1 gate → commit. P2: generate the design view by
view → P2 gate (diagrams) → commit (plan §2, ADR 0008, ADR 0013).

Gates are LangGraph `interrupt`s: the run is checkpointed (SqliteSaver) and waits for the developer.
Nodes that interrupt do nothing else, because a resumed node is re-executed from its start. That includes
LLM failures: a work node that fails returns `llm_error`, and the pure `llm_error` node asks the developer
and sends the run back to the node that failed.
Agents never commit: a draft is validated, then applied to the working model as *draft* elements; the
developer approves them one review item at a time (ADR 0014) and the phase commit happens when all are.
"""

# implements: ENV-02, ENV-05, ENV-11, ENV-12

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from env.adapters.python import PythonAdapter
from env.agents.code import CodeAgent, CodeResult
from env.agents.design import VIEW_TITLES, VIEWS, DesignAgent, view_diagrams
from env.consistency.drift import detect_drift
from env.agents.requirements import (Clarification, RequirementsAgent, current_draft, form_to_revision,
                                     requirement_patch)
from env.agents.test import TestAgent, requirement_module, write_test_files
from env.artefacts.ops import ModelOp, ModelPatch, PatchError
from env.artefacts.store import ArtefactStore
from env.llm.transport import BudgetExhausted, LLMError
from env.deploy.render import DEPLOY_DIR, Entry, render_deploy, resolve_port
from env.deploy.verify import verify_deploy
from env.testing.derive import derive_test_plan
from env.testing.runner import TEST_DIR, req_status, run_tests

from .events import EventLog
from .review import complete, file_hash, in_conflict, p1_items, p2_items, p4_items, p5_items, project_files

ITEM_ACTIONS = ["approve_item", "edit_item", "change_item", "accept_conflict"]  # review decisions (ADR 0014)
MAX_PATCH_REPAIRS = 1  # automatic re-drafts when a draft does not validate (NFR-06)
CODE_DIR = "03-code"  # artefact catalogue A15


class EnvState(TypedDict, total=False):
    run_id: str
    name: str
    project_root: str
    description: str
    phase: str
    round: int
    clarifications: list[dict]
    questions: list[dict]
    draft: dict | None
    patch: dict | None
    preview: list[dict]
    warnings: list[str]
    feedback: str
    draft_problems: list[str]
    outcome: str  # approved | rejected
    commit: str
    design_views: list[dict]  # per view: title, summary, warnings, provenance, tokens
    design_problems: list[str]
    design_feedback: str
    design_commit: str
    code_summary: dict  # files, checks, drift, warnings, entry point
    code_feedback: str
    code_commit: str
    test_summary: dict  # per requirement: status and its tests; counts; runner output
    test_feedback: str
    test_commit: str
    deploy_summary: dict  # files, mode, checks, log
    deploy_commit: str
    llm_error: dict | None  # gate payload of a failed LLM step (+ "node" to go back to); None when fine
    review_action: dict | None  # the developer's last decision at a review gate, carried out by *_apply
    resolved: dict  # $handle -> ID of the last applied draft (P1: maps draft keys to REQ IDs)
    conflicts: dict  # P1: REQ -> [{other, kind, reason}] found by the conflict check, until resolved
    review_notes: dict  # item key -> what happened to it last ("changed: …", "kept both", …)
    design_generated: list[str]  # P2 views generated so far, in VIEWS order (one view, then its review)
    design_restart: bool  # "redesign everything": drop the P2 draft and start again from the first view
    design_next: str  # where design_apply goes: gate | design (next view) | commit
    file_approvals: dict  # P4/P5: path -> content hash the developer approved (an edit reopens the file)
    file_suspect: dict  # P4/P5: path -> why it must be looked at again (change upstream, ADR 0014)
    retry_node: str


@dataclass
class Deps:
    agent: RequirementsAgent
    events: Callable[[str], EventLog]
    design: DesignAgent | None = None  # None: the graph ends after P1
    code: CodeAgent | None = None  # None: the graph ends after P2
    tests: TestAgent | None = None  # None: the graph ends after P4
    deploy_mode: str | None = None  # auto | docker | local; None: the graph ends after P5


class StepFailed(Exception):
    """An LLM step failed; carries the error gate shown to the developer (ENV-05)."""

    def __init__(self, gate: dict):
        super().__init__(gate["message"])
        self.gate = gate


def _with_retry(state: EnvState, deps: Deps, what: str, fn, agent: str = "RequirementsAgent", phase: str = "P1"):
    """Run an LLM step; on failure log it and leave the node, so the run stops at the `llm_error` gate.
    The gate is not raised here: an `interrupt` inside a work node would, on resume, re-run the node and
    replay the earlier answer for the next failure — one silent extra retry (review 2026-11-19)."""
    try:
        return fn()
    except LLMError as e:
        reason = "budget_exhausted" if isinstance(e, BudgetExhausted) else "agent_error"
        deps.events(state["run_id"]).log(agent, phase, f"{what} failed: {e}", level="error")
        raise StepFailed({"gate": "error", "phase": phase, "reason": reason, "message": str(e), "step": what,
                          "options": ["retry"]}) from None


def _guarded(name: str, fn):
    """A work node whose LLM failure routes to the `llm_error` gate instead of crashing or interrupting."""
    def node(state: EnvState) -> EnvState:
        try:
            return {**fn(state), "llm_error": None}
        except StepFailed as f:
            return {"llm_error": {**f.gate, "node": name}}
    return node


def _or_error(route):
    """Wrap a router: a failed LLM step goes to the error gate first."""
    return lambda s: "llm_error" if s.get("llm_error") else route(s)


def _drop_conflicts(conflicts: dict, rid: str) -> dict:
    """Forget every conflict that involves `rid` (it changed, or the developer accepted it)."""
    return {k: [c for c in cs if c.get("other") != rid] for k, cs in conflicts.items() if k != rid
            and any(c.get("other") != rid for c in cs)}


def _rows(model, ids: list[str]) -> list[dict]:
    rows = []
    for rid, r in model.requirements.items():
        if rid in ids:
            rows.append({"id": rid, "name": r.name, "description": r.description, "kind": r.kind,
                         "priority": r.priority, "flags": list(r.flags), "status": r.status,
                         "acceptance": [{"id": a.id, "given": a.given, "when": a.when, "then": a.then}
                                        for a in r.acceptance],
                         "sources": list(r.source_clarifications)})
    return rows


def build_p1_graph(deps: Deps, checkpointer):
    agent = deps.agent

    def clarify(state: EnvState) -> EnvState:
        rnd = state.get("round", 1)
        answered = [Clarification(**c) for c in state.get("clarifications", [])]
        deps.events(state["run_id"]).log(agent.name, "P1", f"Reading the description (question round {rnd})")
        result = _with_retry(state, deps, "clarify", lambda: agent.clarify(state["description"], answered, rnd))
        qs = [q.model_dump() for q in result.value.questions]
        msg = f"{len(qs)} clarifying question(s)" if qs else "No (more) questions — the description is clear enough"
        deps.events(state["run_id"]).log(agent.name, "P1", msg, tokens=result.prompt_tokens + result.completion_tokens,
                                         cached=result.cached)
        return {"questions": qs, "round": rnd + 1}

    def ask(state: EnvState) -> EnvState:
        reply = interrupt({"gate": "P1.questions", "phase": "P1", "questions": state["questions"],
                           "round": state.get("round", 2) - 1, "options": ["answer", "skip"]})
        answers = (reply.get("answers") or []) if reply.get("action") == "answer" else []
        new = []
        for i, q in enumerate(state["questions"]):
            a = answers[i] if i < len(answers) else None
            new.append({**{k: q.get(k) for k in ("question", "why", "options", "assumption_if_unanswered")},
                        "answer": (a or "").strip() or None})
        done = reply.get("action") == "skip"
        return {"clarifications": state.get("clarifications", []) + new, "questions": [] if done else state["questions"],
                "round": 99 if done else state.get("round", 2)}

    def draft(state: EnvState) -> EnvState:
        log = deps.events(state["run_id"])
        clar = [Clarification(**c) for c in state.get("clarifications", [])]
        log.log(agent.name, "P1", "Writing the requirements draft" + (" (revising after feedback)" if state.get("feedback") else ""))
        store = ArtefactStore(state["project_root"])
        feedback = state.get("feedback", "")
        # The developer must never approve a patch that cannot be committed: an invalid draft goes back to
        # the agent once with the exact problems (self-repair), then to an error gate — never to the P1 gate.
        for attempt in range(1 + MAX_PATCH_REPAIRS):
            previous = current_draft(state.get("draft"), state.get("resolved") or {}, store.load())
            result = _with_retry(state, deps, "draft", lambda: agent.draft(
                state["description"], clar, feedback=feedback, previous=previous))
            try:
                preview = store.preview(result.patch)
                problems = [f.message for f in preview.findings if f.severity == "error"]
            except PatchError as e:
                problems = [str(e)]
            if not problems:
                break
            log.log(agent.name, "P1", f"Draft is not consistent ({len(problems)} problem(s)): {problems[0]}",
                    level="warning")
            if attempt < MAX_PATCH_REPAIRS:
                feedback = ("Your previous draft could not be applied. Fix exactly these problems and keep "
                            "everything else unchanged:\n- " + "\n- ".join(problems[:10]))
                continue
            return {"patch": None, "draft_problems": problems}
        store.reset()  # a revised draft replaces the previous one instead of stacking on it
        applied = store.apply(result.patch)  # draft elements: reviewed and approved one by one (ADR 0014)
        log.log(agent.name, "P1", f"Draft ready: {result.patch.summary}", tokens=result.llm.prompt_tokens + result.llm.completion_tokens,
                cached=result.llm.cached)
        for w in result.warnings:
            log.log(agent.name, "P1", f"Dropped: {w}", level="warning")
        return {"draft": result.draft.model_dump(), "patch": result.patch.model_dump(), "draft_problems": [],
                "resolved": applied.resolved, "warnings": result.warnings, "feedback": "", "conflicts": {},
                "review_notes": {}}

    def draft_error(state: EnvState) -> EnvState:
        """Error gate for a draft that stayed invalid. Pure interrupt node: nothing is re-run on resume.
        The developer adds guidance (a cached LLM would answer an identical prompt identically) or rejects."""
        problems = state.get("draft_problems", [])
        reply = interrupt({"gate": "error", "phase": "P1", "reason": "invalid_patch", "step": "draft",
                           "message": "; ".join(problems[:5]), "problems": problems,
                           "options": ["revise", "reject"]})
        if reply.get("action") == "reject":
            return {"outcome": "rejected", "draft_problems": []}
        guidance = (reply.get("feedback") or "").strip()
        return {"feedback": "Your previous draft could not be applied:\n- " + "\n- ".join(problems[:10])
                            + (f"\nDeveloper guidance: {guidance}" if guidance else ""), "draft_problems": []}

    def gate(state: EnvState) -> EnvState:
        """P1 review gate: one item per requirement (+ rules, glossary). Pure interrupt node."""
        patch, model = state["patch"], ArtefactStore(state["project_root"]).load()
        conflicts = state.get("conflicts") or {}
        reply = interrupt({"gate": "P1", "phase": "P1", "summary": patch["summary"],
                           "requirements": _rows(model, list(model.requirements)),
                           "items": p1_items(model, conflicts, state.get("review_notes")),
                           "conflicts": {rid: in_conflict(conflicts, rid) for rid in model.requirements
                                         if in_conflict(conflicts, rid)},
                           "rules": [{"id": i, "name": b.name, "text": b.condition} for i, b in model.rules.items()],
                           "glossary": [{"id": i, "name": t.name, "text": t.description} for i, t in model.glossary.items()],
                           "warnings": state.get("warnings", []), "provenance": patch["provenance"],
                           "options": ["approve", "revise", "reject", *ITEM_ACTIONS]})
        action = reply.get("action")
        if action == "revise":
            return {"feedback": (reply.get("feedback") or "").strip() or "Improve the draft.", "outcome": "",
                    "review_action": None}
        if action == "reject":
            return {"outcome": "rejected", "feedback": "", "review_action": None}
        return {"review_action": reply, "outcome": "", "feedback": ""}

    def p1_apply(state: EnvState) -> EnvState:
        """Carry out one review decision on P1 items; the phase is approved once every item is."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        store = ArtefactStore(state["project_root"])
        conflicts, notes = dict(state.get("conflicts") or {}), dict(state.get("review_notes") or {})
        action, key = act.get("action"), act.get("item")
        items = {i["key"]: i for i in p1_items(store.load(), conflicts)}
        item = items.get(key)
        if action == "approve":  # everything still open, except what is in conflict
            for i in items.values():
                if i["status"] != "conflict":
                    store.set_status(i["ids"], "approved")
            log.log("developer", "P1", "Approved every remaining requirement")
        elif item is None:
            log.log("orchestrator", "P1", f"Unknown review item {key!r}", level="warning")
        elif action == "approve_item":
            if item["status"] == "conflict":
                log.log("orchestrator", "P1", f"{key} is in conflict — resolve it before approving", level="warning")
            else:
                store.set_status(item["ids"], "approved")
                log.log("developer", "P1", f"Approved {key} {item['title']}")
        elif action == "accept_conflict":
            for other in [c["other"] for c in in_conflict(conflicts, key)]:
                notes[other] = f"conflict with {key} accepted by the developer"
            conflicts = _drop_conflicts(conflicts, key)
            notes[key] = "conflict accepted by the developer"
            log.log("developer", "P1", f"Kept {key} although it conflicts")
        elif action in ("edit_item", "change_item") and item["kind"] == "requirement":
            model = store.load()
            if action == "edit_item":
                patch, warnings = requirement_patch(model, key, form_to_revision(model, key, act.get("fields") or {}),
                                                    "edited by the developer")
                how = "edited by the developer"
            else:
                feedback = (act.get("feedback") or "").strip() or "Improve this requirement."
                log.log(agent.name, "P1", f"Revising {key}: {feedback}")
                patch, warnings, res = _with_retry(state, deps, f"revise {key}", lambda: agent.revise_one(
                    model, state["description"], key, feedback))
                log.log(agent.name, "P1", f"{key} revised", tokens=res.prompt_tokens + res.completion_tokens,
                        cached=res.cached)
                how = f"changed as asked: {feedback}"
            for w in warnings:
                log.log(agent.name, "P1", w, level="warning")
            try:
                store.apply(patch)
            except PatchError as e:
                notes[key] = f"the change could not be applied: {e}"
                log.log("orchestrator", "P1", notes[key], level="error")
                return {"review_notes": notes, "review_action": None}
            store.set_status([key], "draft")  # changed → needs approval again
            notes[key] = how
            conflicts = _drop_conflicts(conflicts, key)
            try:  # advisory: a failing check never blocks the edit
                found, res = agent.check(store.load(), key)
                if found:
                    conflicts[key] = [c.model_dump() for c in found]
                    log.log(agent.name, "P1", f"{key} conflicts with " + ", ".join(c.other for c in found),
                            level="warning", tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached)
            except LLMError as e:
                log.log(agent.name, "P1", f"Conflict check for {key} failed: {e}", level="warning")
        else:
            log.log("orchestrator", "P1", f"Cannot {action} {key}", level="warning")
        done = complete(p1_items(store.load(), conflicts))
        return {"conflicts": conflicts, "review_notes": notes, "review_action": None,
                "outcome": "approved" if done else ""}

    def commit_p1(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        m = store.load()
        ids = [*m.requirements, *m.clarifications, *m.rules, *m.glossary]
        sha = store.commit("P1", ids, message="requirements")
        deps.events(state["run_id"]).log("orchestrator", "P1", f"Requirements approved and committed ({sha[:7]})")
        return {"commit": sha, "phase": "P2"}

    def llm_error(state: EnvState) -> EnvState:
        """Error gate for a failed LLM step. Pure interrupt node; "retry" re-runs the node that failed."""
        gate = dict(state["llm_error"])
        node = gate.pop("node")
        interrupt(gate)
        return {"llm_error": None, "retry_node": node}

    def rejected(state: EnvState) -> EnvState:
        # drop everything since the last approval: the model draft and any generated code, tests or deploy files
        ArtefactStore(state["project_root"]).reset(("model", CODE_DIR, TEST_DIR, DEPLOY_DIR))
        deps.events(state["run_id"]).log("orchestrator", state.get("phase", "P1"), "Draft rejected — nothing was written")
        return {"outcome": "rejected"}

    # ------------------------------------------------------------------ P2 design
    def design(state: EnvState) -> EnvState:
        """Generate the NEXT view on top of the approved ones, then stop for its review (ADR 0014): each diagram
        is reviewed before the next view is built from it. A view without diagrams (e.g. no state machines)
        is skipped. "Redesign everything" drops the P2 draft and starts again from the first view."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        generated, views = list(state.get("design_generated") or []), list(state.get("design_views") or [])
        if state.get("design_restart") or not generated:
            store.reset()  # back to the last commit (P1): no stacked drafts
            generated, views = [], []
        feedback = state.get("design_feedback", "")
        for view in [v for v in VIEWS if v not in generated]:
            title = VIEW_TITLES[view]
            log.log(deps.design.name, "P2", f"Designing: {title}" + (" (with your feedback)" if feedback else ""))
            extra = ""
            for attempt in range(1 + MAX_PATCH_REPAIRS):
                r = _with_retry(state, deps, f"design {view}", lambda: deps.design.generate(
                    view, store.load(), state["description"], "\n".join(x for x in (feedback, extra) if x)),
                    agent=deps.design.name, phase="P2")
                try:
                    problems = [f.message for f in store.preview(r.patch).findings if f.severity == "error"]
                except PatchError as e:
                    problems = [str(e)]
                if not problems:
                    break
                log.log(deps.design.name, "P2", f"{title} is not consistent: {problems[0]}", level="warning")
                extra = "Your previous answer could not be applied. Fix exactly these problems:\n- " + "\n- ".join(problems[:10])
            else:
                return {"design_generated": generated, "design_views": views, "design_restart": False,
                        "design_problems": [f"{title}: {p}" for p in problems]}
            before = {cid: c.status for cid, c in store.load().classes.items()}
            store.apply(r.patch)
            # the deployment view assigns classes to components: that is reviewed with the component diagram,
            # so it does not reopen an approved class diagram
            placed = [o.id for o in r.patch.ops if o.op == "update" and o.kind == "design_class"
                      and set(o.fields) <= {"component"} and before.get(o.id) == "approved"]
            if placed:
                store.set_status(placed, "approved")
            generated.append(view)
            for w in r.warnings:
                log.log(deps.design.name, "P2", f"{title}: {w}", level="warning")
            tokens = r.llm.prompt_tokens + r.llm.completion_tokens
            log.log(deps.design.name, "P2", r.patch.summary, tokens=tokens, cached=r.llm.cached)
            views.append({"view": view, "title": title, "summary": r.patch.summary, "warnings": r.warnings,
                          "provenance": r.patch.provenance, "tokens": tokens})
            if any(i["view"] == view for i in p2_items(store.load(), [view])):
                break  # something to review
        return {"design_generated": generated, "design_views": views, "design_problems": [], "phase": "P2",
                "design_restart": False}

    def design_error(state: EnvState) -> EnvState:
        problems = state.get("design_problems", [])
        reply = interrupt({"gate": "error", "phase": "P2", "reason": "invalid_patch", "step": "design",
                           "message": "; ".join(problems[:5]), "problems": problems, "options": ["revise", "reject"]})
        if reply.get("action") == "reject":
            return {"outcome": "rejected", "design_problems": []}
        return {"design_feedback": (reply.get("feedback") or "").strip(), "design_problems": []}

    def design_gate(state: EnvState) -> EnvState:
        """P2 review gate: one item per diagram of the views generated so far. Pure interrupt node."""
        model = ArtefactStore(state["project_root"]).load()
        generated = state.get("design_generated") or []
        reply = interrupt({"gate": "P2", "phase": "P2", "views": state.get("design_views", []),
                           "items": p2_items(model, generated, state.get("review_notes")),
                           "upcoming": [VIEW_TITLES[v] for v in VIEWS if v not in generated],
                           "options": ["approve", "revise", "reject", "approve_item", "edit_item", "change_item"]})
        action = reply.get("action")
        if action == "revise":
            return {"design_feedback": (reply.get("feedback") or "").strip() or "Improve the design.", "outcome": "",
                    "design_restart": True, "review_action": None, "review_notes": {}}
        if action == "reject":
            return {"outcome": "rejected", "review_action": None}
        return {"review_action": reply, "outcome": ""}

    def design_apply(state: EnvState) -> EnvState:
        """Carry out one review decision on a diagram; when every diagram so far is approved, build the next
        view, or commit P2 after the last one."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        store = ArtefactStore(state["project_root"])
        generated, notes = state.get("design_generated") or [], dict(state.get("review_notes") or {})
        action, key = act.get("action"), act.get("item")
        items = {i["key"]: i for i in p2_items(store.load(), generated)}
        item = items.get(key)
        if action == "approve":
            for i in items.values():
                store.set_status(i["ids"], "approved")
            log.log("developer", "P2", "Approved every diagram shown so far")
        elif item is None:
            log.log("orchestrator", "P2", f"Unknown diagram {key!r}", level="warning")
        elif action == "approve_item":
            store.set_status(item["ids"], "approved")
            log.log("developer", "P2", f"Approved {item['title']}")
        elif action in ("change_item", "edit_item"):
            if action == "edit_item":
                source = ((act.get("fields") or {}).get("source") or "").strip()
                request = ("The developer edited the PlantUML source of the diagram. Make the model match this "
                           "source exactly:\n" + source)
                how = "PlantUML source edited by the developer"
            else:
                request = (act.get("feedback") or "").strip() or "Improve this diagram."
                how = f"changed as asked: {request}"
            scope = set(item["ids"]) if item["view"] in ("sequences", "states") else None
            log.log(deps.design.name, "P2", f"Revising {item['title']}: {request[:120]}")
            r = _with_retry(state, deps, f"revise {item['title']}", lambda: deps.design.revise(
                item["view"], store.load(), state["description"], request, scope), agent=deps.design.name, phase="P2")
            for w in r.warnings:
                log.log(deps.design.name, "P2", f"{item['title']}: {w}", level="warning")
            try:
                applied = store.apply(r.patch)
            except PatchError as e:
                notes[key] = f"the change could not be applied: {e}"
                log.log("orchestrator", "P2", notes[key], level="error")
                return {"review_notes": notes, "review_action": None, "design_next": "gate"}
            store.set_status(item["ids"], "draft")  # the developer looks at it again
            notes[key] = how if applied.changes else "re-checked: nothing needed to change"
            log.log(deps.design.name, "P2", r.patch.summary, tokens=r.llm.prompt_tokens + r.llm.completion_tokens,
                    cached=r.llm.cached)
        else:
            log.log("orchestrator", "P2", f"Cannot {action} {key}", level="warning")
        model = store.load()
        done = complete(p2_items(model, generated))
        nxt = "gate" if not done else "design" if any(v not in generated for v in VIEWS) else "commit"
        return {"review_notes": notes, "review_action": None, "design_next": nxt,
                "outcome": "approved" if nxt == "commit" else ""}

    def commit_p2(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        m = store.load()
        ids = [eid for coll in ("actors", "use_cases", "concepts", "domain_assocs", "classes", "associations", "enums",
                                "state_machines", "sequences", "components", "nodes", "artifacts", "comm_paths")
               for eid in getattr(m, coll)]
        sha = store.commit("P2", ids, message="design")
        deps.events(state["run_id"]).log("orchestrator", "P2", f"Design approved and committed ({sha[:7]}): {len(ids)} element(s)")
        return {"design_commit": sha, "phase": "P3", "design_feedback": "", "review_notes": {}}

    # ------------------------------------------------------------------ P4 code
    def code(state: EnvState) -> EnvState:
        """Skeleton from the design + bodies per class + entry point, then compile/import/drift checks.
        Starts from the last approval: an uncommitted earlier attempt is discarded."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        store.reset(("model", CODE_DIR))
        model = store.load()
        feedback = state.get("code_feedback", "")
        log.log(deps.code.name, "P4", f"Generating the skeleton of {len(model.classes)} class(es) from the design"
                + (" (with your feedback)" if feedback else ""))

        def progress(msg, r):
            log.log(deps.code.name, "P4", msg, tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached)

        result = _with_retry(state, deps, "code", lambda: deps.code.generate(model, feedback, progress),
                             agent=deps.code.name, phase="P4")
        root = Path(state["project_root"]) / CODE_DIR
        for rel, content in result.files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(content, encoding="utf-8")
        for w in result.warnings:
            log.log(deps.code.name, "P4", w, level="warning")
        e = result.entry
        summary = {"warnings": result.warnings, "tokens": result.tokens,
                   "provenance": "REPLAY" if result.cached else "LIVE",
                   "entry": {"kind": e.kind, "run": e.run, "port": e.port, "health": e.health} if e else None}
        return {"phase": "P4", "code_summary": _code_checks(state, summary), "file_approvals": {},
                "file_suspect": {}, "review_notes": {}}

    def _code_checks(state: EnvState, summary: dict) -> dict:
        """Import check, drift and stubs of the code as it is now; drift per file for the review items."""
        log, model = deps.events(state["run_id"]), ArtefactStore(state["project_root"]).load()
        root, adapter = Path(state["project_root"]) / CODE_DIR, deps.code.adapter
        check, structure = adapter.check(root), adapter.extract_structure(root)
        drift = detect_drift(model, structure)
        stubs = [s.qualname for s in structure.symbols if s.kind == "method" and not s.implemented]
        files = {sym.qualname: sym.file for sym in structure.symbols}  # code side of a finding
        module = {eid: adapter.module_of(model, eid) for eid in [*model.enums, *model.classes]}
        for cid, c in model.classes.items():  # design side: members live in their class's module
            module.update({x.id: module[cid] for x in [*c.attributes, *c.operations]})
        per_file: dict[str, list[str]] = {}
        for f in drift:
            rel = files.get(f.code or "") or (f.code if (f.code or "").endswith(".py") else None) \
                or module.get(f.design_id or "")
            if rel:
                per_file.setdefault(rel, []).append(f.message)
        log.log("orchestrator", "P4", ("✓ every module imports" if check.ok else "✗ import check failed")
                + f" · drift against the design: {len(drift)} · stubs left: {len(stubs)}",
                level="info" if check.ok and not drift else "warning")
        return {**summary, "files": project_files(root), "check_ok": check.ok, "check_output": check.output[-2000:],
                "drift": [f.message for f in drift], "drift_by_file": per_file, "stubs": stubs}

    def code_gate(state: EnvState) -> EnvState:
        """P4 review gate: one item per file, in reading order. Pure interrupt node."""
        model, root = ArtefactStore(state["project_root"]).load(), Path(state["project_root"]) / CODE_DIR
        reply = interrupt({"gate": "P4", "phase": "P4", **state.get("code_summary", {}),
                           "items": p4_items(model, root, state.get("file_approvals") or {},
                                             state.get("review_notes"), state.get("file_suspect")),
                           "options": ["approve", "revise", "reject", "approve_item", "edit_item", "change_item"]})
        action = reply.get("action")
        if action == "revise":
            return {"code_feedback": (reply.get("feedback") or "").strip() or "Improve the code.", "outcome": "",
                    "review_action": None}
        if action == "reject":
            return {"outcome": "rejected", "review_action": None}
        return {"review_action": reply, "outcome": ""}

    def code_apply(state: EnvState) -> EnvState:
        """One review decision on a file. A change request regenerates only that class's bodies (signatures
        come from the design and stay) or only the entry point; an edit is saved as it is. Checks re-run."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        store = ArtefactStore(state["project_root"])
        model, root = store.load(), Path(state["project_root"]) / CODE_DIR
        approvals, notes = dict(state.get("file_approvals") or {}), dict(state.get("review_notes") or {})
        suspect = dict(state.get("file_suspect") or {})
        action, key = act.get("action"), act.get("item")
        items = {i["key"]: i for i in p4_items(model, root, approvals, notes, suspect)}
        item, summary = items.get(key), dict(state.get("code_summary") or {})
        if action == "approve":
            for rel in items:
                approvals[rel] = file_hash(root / rel)
                suspect.pop(rel, None)
            log.log("developer", "P4", "Approved every file")
        elif item is None:
            log.log("orchestrator", "P4", f"Unknown file {key!r}", level="warning")
        elif action == "approve_item":
            approvals[key] = file_hash(root / key)
            suspect.pop(key, None)
            log.log("developer", "P4", f"Approved {key}")
        elif action == "edit_item":
            (root / key).write_text((act.get("fields") or {}).get("content", "").replace("\r\n", "\n"), encoding="utf-8")
            notes[key] = "edited by the developer"
            log.log("developer", "P4", f"Edited {key}")
            summary = _code_checks(state, summary)
        elif action == "change_item":
            feedback = (act.get("feedback") or "").strip() or "Improve this file."
            log.log(deps.code.name, "P4", f"Changing {key}: {feedback}")
            if item["element"] in model.classes:
                skeleton = deps.code.adapter.scaffold(model)[key]
                source, warnings, r = _with_retry(state, deps, f"change {key}", lambda: deps.code.fill_class(
                    model, item["element"], skeleton, feedback), agent=deps.code.name, phase="P4")
                (root / key).write_text(source, encoding="utf-8")
            elif item["group"] == "Entry point" or key == "requirements.txt":
                out = CodeResult(files={})
                r = _with_retry(state, deps, f"change {key}", lambda: deps.code.entrypoint(model, out, feedback),
                                agent=deps.code.name, phase="P4")
                for rel, content in out.files.items():
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).write_text(content, encoding="utf-8")
                warnings, e = out.warnings, out.entry
                summary["entry"] = {"kind": e.kind, "run": e.run, "port": e.port, "health": e.health}
            else:
                log.log("orchestrator", "P4", f"{key} has nothing to generate — edit it instead", level="warning")
                return {"review_action": None}
            for w in warnings:
                log.log(deps.code.name, "P4", w, level="warning")
            log.log(deps.code.name, "P4", f"{key} regenerated", tokens=r.prompt_tokens + r.completion_tokens,
                    cached=r.cached)
            notes[key] = f"changed as asked: {feedback}"
            suspect.pop(key, None)
            summary = _code_checks(state, summary)
        else:
            log.log("orchestrator", "P4", f"Cannot {action} {key}", level="warning")
        done = complete(p4_items(model, root, approvals, notes, suspect))
        return {"file_approvals": approvals, "review_notes": notes, "file_suspect": suspect, "review_action": None,
                "code_summary": summary, "outcome": "approved" if done else ""}

    def commit_p4(state: EnvState) -> EnvState:
        sha = ArtefactStore(state["project_root"]).commit("P4", [], message="code")
        deps.events(state["run_id"]).log("orchestrator", "P4", f"Code approved and committed ({sha[:7]})")
        return {"code_commit": sha, "phase": "P5", "code_feedback": "", "review_notes": {}}

    def tests(state: EnvState) -> EnvState:
        """Plan from the acceptance criteria → TestAgent (interface only) → pytest → status per requirement."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        store.reset(("model", TEST_DIR))
        model = store.load()
        plan = derive_test_plan(model)
        feedback = state.get("test_feedback", "")
        log.log(deps.tests.name, "P5", f"Test plan: {sum(map(len, plan.values()))} case(s) from the acceptance "
                f"criteria of {len(plan)} requirement(s)" + (" (with your feedback)" if feedback else ""))

        def progress(msg, r):
            log.log(deps.tests.name, "P5", msg, tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached)

        build = _with_retry(state, deps, "tests", lambda: deps.tests.generate(model, plan, feedback, progress),
                            agent=deps.tests.name, phase="P5")
        for w in build.warnings:
            log.log(deps.tests.name, "P5", w, level="warning")
        applied = store.apply(build.patch)
        model = store.load()
        root = Path(state["project_root"])
        for rel, content in write_test_files(build, applied.resolved, model).items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(content, encoding="utf-8")
        summary = {"warnings": build.warnings, "tokens": build.tokens,
                   "provenance": "REPLAY" if build.cached else "LIVE"}
        return {"phase": "P5", "test_summary": _run_tests(state, summary), "file_approvals": {}, "file_suspect": {},
                "review_notes": {}}

    def _run_tests(state: EnvState, summary: dict) -> dict:
        """Run every generated test and map the results to requirements (TST → REQ)."""
        log, model, root = deps.events(state["run_id"]), ArtefactStore(state["project_root"]).load(), Path(state["project_root"])
        n = sum(1 for _ in model.tests)
        log.log("orchestrator", "P5", f"Running {n} test(s) with pytest (separate process, no secrets)")
        run = run_tests(root)
        status = req_status(model, run)
        by_tst = {c.tst: c for c in run.cases if c.tst}
        rows = []
        for rid, r in model.requirements.items():
            tests = [{"id": tid, "name": t.name, "oracle": t.oracle_quote,
                      "outcome": by_tst[tid].outcome if tid in by_tst else "not run",
                      "message": by_tst[tid].message if tid in by_tst else ""}
                     for tid, t in model.tests.items() if rid in t.verifies]
            rows.append({"id": rid, "name": r.name, "status": status[rid], "tests": tests,
                         "module": requirement_module(rid)})
        c = run.counts
        log.log("orchestrator", "P5", f"{c.get('passed', 0)} passed · {c.get('failed', 0)} failed · "
                f"{c.get('error', 0)} error(s) · requirements: " + ", ".join(
                    f"{k} {v}" for v, k in sorted({v: list(status.values()).count(v) for v in set(status.values())}.items())),
                level="info" if run.returncode == 0 else "warning")
        return {**summary, "rows": rows, "counts": c, "output": run.output[-4000:], "timed_out": run.timed_out,
                "tests": n}

    def test_gate(state: EnvState) -> EnvState:
        """P5 review gate: one item per requirement's test module. Pure interrupt node."""
        model, root = ArtefactStore(state["project_root"]).load(), Path(state["project_root"]) / TEST_DIR
        names = {requirement_module(rid): rid for rid in model.requirements}
        reply = interrupt({"gate": "P5", "phase": "P5", **state.get("test_summary", {}),
                           "items": p5_items(root, state.get("file_approvals") or {}, state.get("review_notes"),
                                             state.get("file_suspect"), names),
                           "options": ["approve", "revise", "reject", "approve_item", "edit_item", "change_item"]})
        action = reply.get("action")
        if action == "revise":
            return {"test_feedback": (reply.get("feedback") or "").strip() or "Improve the tests.", "outcome": "",
                    "review_action": None}
        if action == "reject":
            return {"outcome": "rejected", "review_action": None}
        return {"review_action": reply, "outcome": ""}

    def test_apply(state: EnvState) -> EnvState:
        """One review decision on a test module. A change request rewrites only that requirement's tests (new
        TST elements replace its old ones); an edit is saved as written. All tests run again after a change."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        store = ArtefactStore(state["project_root"])
        model, root = store.load(), Path(state["project_root"]) / TEST_DIR
        names = {requirement_module(rid): rid for rid in model.requirements}
        approvals, notes = dict(state.get("file_approvals") or {}), dict(state.get("review_notes") or {})
        suspect, summary = dict(state.get("file_suspect") or {}), dict(state.get("test_summary") or {})
        action, key = act.get("action"), act.get("item")
        items = {i["key"]: i for i in p5_items(root, approvals, notes, suspect, names)}
        item = items.get(key)
        if action == "approve":
            for rel in items:
                approvals[rel] = file_hash(root / rel)
                suspect.pop(rel, None)
            log.log("developer", "P5", "Approved every test module")
        elif item is None:
            log.log("orchestrator", "P5", f"Unknown test module {key!r}", level="warning")
        elif action == "approve_item":
            approvals[key] = file_hash(root / key)
            suspect.pop(key, None)
            log.log("developer", "P5", f"Approved {key}")
        elif action == "edit_item":
            (root / key).write_text((act.get("fields") or {}).get("content", "").replace("\r\n", "\n"), encoding="utf-8")
            notes[key] = "edited by the developer"
            summary = _run_tests(state, summary)
        elif action == "change_item" and item["requirement"]:
            rid, feedback = item["requirement"], (act.get("feedback") or "").strip() or "Improve these tests."
            plan = {k: v for k, v in derive_test_plan(model).items() if k == rid}
            log.log(deps.tests.name, "P5", f"Rewriting the tests of {rid}: {feedback}")
            build = _with_retry(state, deps, f"tests {rid}", lambda: deps.tests.generate(model, plan, feedback),
                                agent=deps.tests.name, phase="P5")
            old = [tid for tid, t in model.tests.items() if rid in t.verifies]
            build.patch.ops = [ModelOp(op="unlink", kind="trace", id=t.source, reason="tests rewritten",
                                       fields={"target": t.target, "type": t.type})
                               for t in model.traces if t.source in old] + \
                              [ModelOp(op="remove", kind="test_case", id=tid, reason="tests rewritten") for tid in old] + \
                              build.patch.ops
            for w in build.warnings:
                log.log(deps.tests.name, "P5", w, level="warning")
            applied = store.apply(build.patch)
            for rel, content in write_test_files(build, applied.resolved, store.load()).items():
                if rel.endswith(requirement_module(rid)):
                    (Path(state["project_root"]) / rel).write_text(content, encoding="utf-8")
            notes[key], summary["tokens"] = f"rewritten as asked: {feedback}", summary.get("tokens", 0) + build.tokens
            suspect.pop(key, None)
            summary = _run_tests(state, summary)
        else:
            log.log("orchestrator", "P5", f"Cannot {action} {key}", level="warning")
        done = complete(p5_items(root, approvals, notes, suspect, names))
        return {"file_approvals": approvals, "review_notes": notes, "file_suspect": suspect, "review_action": None,
                "test_summary": summary, "outcome": "approved" if done else ""}

    def commit_p5(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        sha = store.commit("P5", list(store.load().tests), message="tests")
        deps.events(state["run_id"]).log("orchestrator", "P5", f"Tests approved and committed ({sha[:7]})")
        return {"test_commit": sha, "phase": "P6", "test_feedback": "", "review_notes": {}}

    def deploy(state: EnvState) -> EnvState:
        """Deployment files from the deployment view (templates, no LLM), then: does it really run?"""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        store.reset((DEPLOY_DIR,))
        model, root = store.load(), Path(state["project_root"])
        entry = Entry.from_summary(state.get("code_summary", {}).get("entry"))
        entry = replace(entry, port=resolve_port(model, entry))  # files and smoke test use the same port
        files = render_deploy(model, entry)
        for rel, content in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(content, encoding="utf-8")
        log.log("orchestrator", "P6", f"Rendered {len(files)} deployment file(s) from the deployment view "
                f"({entry.kind}: `{entry.run}`) — verifying …")
        smoke = verify_deploy(root, entry, mode=deps.deploy_mode or "auto")
        for c in smoke.checks:
            log.log("orchestrator", "P6", f"{'✓' if c.ok else '✗'} {c.name} [{smoke.mode}] — {c.detail}",
                    level="info" if c.ok else "warning")
        return {"phase": "P6", "deploy_summary": {
            "files": {rel: content for rel, content in files.items()}, "mode": smoke.mode, "ok": smoke.ok,
            "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in smoke.checks],
            "log": smoke.log, "entry": {"kind": entry.kind, "run": entry.run, "port": entry.port,
                                        "health": entry.health}}}

    def deploy_gate(state: EnvState) -> EnvState:
        reply = interrupt({"gate": "P6", "phase": "P6", **state.get("deploy_summary", {}),
                           "options": ["approve", "retry", "reject"]})
        action = reply.get("action")
        return {"outcome": {"approve": "approved", "reject": "rejected"}.get(action, "")}

    def commit_p6(state: EnvState) -> EnvState:
        sha = ArtefactStore(state["project_root"]).commit("P6", [], message="deployment")
        deps.events(state["run_id"]).log("orchestrator", "P6", f"Deployment approved and committed ({sha[:7]}) — "
                                         "the project is complete; change requests go to P7")
        return {"deploy_commit": sha, "phase": "P7"}

    g = StateGraph(EnvState)
    guarded = ["clarify", "draft", "p1_apply"]  # work nodes that call an LLM: failures go to the llm_error gate
    nodes = [("clarify", clarify), ("ask", ask), ("draft", draft), ("draft_error", draft_error), ("gate", gate),
             ("p1_apply", p1_apply), ("commit_p1", commit_p1), ("rejected", rejected), ("llm_error", llm_error)]
    if deps.design:
        guarded += ["design", "design_apply"]
        nodes += [("design", design), ("design_error", design_error), ("design_gate", design_gate),
                  ("design_apply", design_apply), ("commit_p2", commit_p2)]
    if deps.code:
        guarded += ["code", "code_apply"]
    if deps.code and deps.tests:
        guarded += ["tests", "test_apply"]
    for name, fn in nodes:
        g.add_node(name, _guarded(name, fn) if name in guarded else fn)
    g.add_conditional_edges("llm_error", lambda s: s["retry_node"], guarded)
    g.add_edge(START, "clarify")
    g.add_conditional_edges("clarify", _or_error(lambda s: "ask" if s.get("questions") else "draft"),
                            ["ask", "draft", "llm_error"])
    g.add_conditional_edges("ask", lambda s: "clarify" if s.get("questions") else "draft", ["clarify", "draft"])
    g.add_conditional_edges("draft", _or_error(lambda s: "gate" if s.get("patch") else "draft_error"),
                            ["gate", "draft_error", "llm_error"])
    g.add_conditional_edges("draft_error", lambda s: "rejected" if s.get("outcome") == "rejected" else "draft",
                            ["rejected", "draft"])
    g.add_conditional_edges("gate", lambda s: "rejected" if s.get("outcome") == "rejected" else
                            "p1_apply" if s.get("review_action") else "draft", ["p1_apply", "rejected", "draft"])
    g.add_conditional_edges("p1_apply", _or_error(lambda s: "commit_p1" if s.get("outcome") == "approved" else "gate"),
                            ["commit_p1", "gate", "llm_error"])
    g.add_edge("rejected", END)
    if not deps.design:
        g.add_edge("commit_p1", END)
        return g.compile(checkpointer=checkpointer)
    g.add_edge("commit_p1", "design")
    g.add_conditional_edges("design", _or_error(lambda s: "design_error" if s.get("design_problems") else "design_gate"),
                            ["design_error", "design_gate", "llm_error"])
    g.add_conditional_edges("design_error", lambda s: "rejected" if s.get("outcome") == "rejected" else "design",
                            ["rejected", "design"])
    g.add_conditional_edges("design_gate", lambda s: "rejected" if s.get("outcome") == "rejected" else
                            "design_apply" if s.get("review_action") else "design", ["design_apply", "rejected", "design"])
    g.add_conditional_edges("design_apply", _or_error(lambda s: {"commit": "commit_p2", "design": "design"}.get(
        s.get("design_next"), "design_gate")), ["commit_p2", "design", "design_gate", "llm_error"])
    if not deps.code:
        g.add_edge("commit_p2", END)
        return g.compile(checkpointer=checkpointer)
    g.add_node("code", _guarded("code", code))
    g.add_node("code_gate", code_gate)
    g.add_node("code_apply", _guarded("code_apply", code_apply))
    g.add_node("commit_p4", commit_p4)
    g.add_edge("commit_p2", "code")
    g.add_conditional_edges("code", _or_error(lambda s: "code_gate"), ["code_gate", "llm_error"])
    g.add_conditional_edges("code_gate", lambda s: "rejected" if s.get("outcome") == "rejected" else
                            "code_apply" if s.get("review_action") else "code", ["code_apply", "rejected", "code"])
    g.add_conditional_edges("code_apply", _or_error(lambda s: "commit_p4" if s.get("outcome") == "approved" else
                                                    "code_gate"), ["commit_p4", "code_gate", "llm_error"])
    if not deps.tests:
        g.add_edge("commit_p4", END)
        return g.compile(checkpointer=checkpointer)
    g.add_node("tests", _guarded("tests", tests))
    g.add_node("test_gate", test_gate)
    g.add_node("test_apply", _guarded("test_apply", test_apply))
    g.add_node("commit_p5", commit_p5)
    g.add_edge("commit_p4", "tests")
    g.add_conditional_edges("tests", _or_error(lambda s: "test_gate"), ["test_gate", "llm_error"])
    g.add_conditional_edges("test_gate", lambda s: "rejected" if s.get("outcome") == "rejected" else
                            "test_apply" if s.get("review_action") else "tests", ["test_apply", "rejected", "tests"])
    g.add_conditional_edges("test_apply", _or_error(lambda s: "commit_p5" if s.get("outcome") == "approved" else
                                                    "test_gate"), ["commit_p5", "test_gate", "llm_error"])
    if not deps.deploy_mode:
        g.add_edge("commit_p5", END)
        return g.compile(checkpointer=checkpointer)
    g.add_node("deploy", deploy)
    g.add_node("deploy_gate", deploy_gate)
    g.add_node("commit_p6", commit_p6)
    g.add_edge("commit_p5", "deploy")
    g.add_edge("deploy", "deploy_gate")
    g.add_conditional_edges("deploy_gate", lambda s: {"approved": "commit_p6", "rejected": "rejected"}.get(
        s.get("outcome"), "deploy"), ["commit_p6", "rejected", "deploy"])
    g.add_edge("commit_p6", END)
    return g.compile(checkpointer=checkpointer)
