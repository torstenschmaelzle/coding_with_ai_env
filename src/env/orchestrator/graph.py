"""P1 subgraph: clarify ⟲ questions gate → draft → P1 gate → commit (plan §2, ADR 0008).

Gates are LangGraph `interrupt`s: the run is checkpointed (SqliteSaver) and waits for the developer.
Nodes that interrupt do nothing else, because a resumed node is re-executed from its start.
Agents never write: `draft` only previews the patch; `commit_p1` applies and commits it after approval.
"""

# implements: ENV-02, ENV-05, ENV-11, ENV-12

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from env.agents.requirements import Clarification, RequirementsAgent
from env.artefacts.ops import ModelPatch, PatchError
from env.artefacts.store import ArtefactStore
from env.llm.transport import BudgetExhausted, LLMError

from .events import EventLog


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
    outcome: str  # approved | rejected
    commit: str


@dataclass
class Deps:
    agent: RequirementsAgent
    events: Callable[[str], EventLog]


def _with_retry(state: EnvState, deps: Deps, what: str, fn):
    """Run an LLM step; on failure stop at an error gate (ENV-05) and retry when the developer says so."""
    while True:
        try:
            return fn()
        except LLMError as e:
            reason = "budget_exhausted" if isinstance(e, BudgetExhausted) else "agent_error"
            deps.events(state["run_id"]).log("RequirementsAgent", "P1", f"{what} failed: {e}", level="error")
            interrupt({"gate": "error", "phase": "P1", "reason": reason, "message": str(e), "step": what,
                       "options": ["retry"]})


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
        result = _with_retry(state, deps, "draft", lambda: agent.draft(
            state["description"], clar, feedback=state.get("feedback", ""), previous=state.get("draft")))
        store = ArtefactStore(state["project_root"])
        try:
            preview = store.preview(result.patch)
        except PatchError as e:
            log.log(agent.name, "P1", f"Draft could not be applied: {e}", level="error")
            raise
        new_ids = [i for i in preview.resolved.values() if i.startswith("REQ-")]
        log.log(agent.name, "P1", f"Draft ready: {result.patch.summary}", tokens=result.llm.prompt_tokens + result.llm.completion_tokens,
                cached=result.llm.cached)
        for w in result.warnings:
            log.log(agent.name, "P1", f"Dropped: {w}", level="warning")
        return {"draft": result.draft.model_dump(), "patch": result.patch.model_dump(),
                "preview": _rows(preview.model, new_ids), "warnings": result.warnings, "feedback": ""}

    def gate(state: EnvState) -> EnvState:
        patch = state["patch"]
        reply = interrupt({"gate": "P1", "phase": "P1", "summary": patch["summary"], "requirements": state["preview"],
                           "warnings": state.get("warnings", []), "provenance": patch["provenance"],
                           "options": ["approve", "revise", "reject"]})
        action = reply.get("action")
        if action == "revise":
            return {"feedback": (reply.get("feedback") or "").strip() or "Improve the draft."}
        return {"outcome": "approved" if action == "approve" else "rejected", "feedback": ""}

    def commit_p1(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        applied = store.apply(ModelPatch(**state["patch"]))
        ids = [i for i in applied.resolved.values()]
        sha = store.commit("P1", ids, message="requirements")
        deps.events(state["run_id"]).log("orchestrator", "P1", f"Requirements approved and committed ({sha[:7]})")
        return {"commit": sha, "phase": "P2"}

    def rejected(state: EnvState) -> EnvState:
        deps.events(state["run_id"]).log("orchestrator", "P1", "Draft rejected — nothing was written")
        return {}

    g = StateGraph(EnvState)
    for name, fn in [("clarify", clarify), ("ask", ask), ("draft", draft), ("gate", gate),
                     ("commit_p1", commit_p1), ("rejected", rejected)]:
        g.add_node(name, fn)
    g.add_edge(START, "clarify")
    g.add_conditional_edges("clarify", lambda s: "ask" if s.get("questions") else "draft", ["ask", "draft"])
    g.add_conditional_edges("ask", lambda s: "clarify" if s.get("questions") else "draft", ["clarify", "draft"])
    g.add_edge("draft", "gate")
    g.add_conditional_edges("gate", lambda s: {"approved": "commit_p1", "rejected": "rejected"}.get(s.get("outcome"), "draft"),
                            ["commit_p1", "rejected", "draft"])
    g.add_edge("commit_p1", END)
    g.add_edge("rejected", END)
    return g.compile(checkpointer=checkpointer)
