"""Phase graph. P1: clarify ⟲ questions gate → draft → P1 gate → commit. P2: generate the design view by
view → P2 gate (diagrams) → commit (plan §2, ADR 0008, ADR 0013).

Gates are LangGraph `interrupt`s: the run is checkpointed (SqliteSaver) and waits for the developer.
Nodes that interrupt do nothing else, because a resumed node is re-executed from its start. That includes
LLM failures: a work node that fails returns `llm_error`, and the pure `llm_error` node asks the developer
and sends the run back to the node that failed.
Agents never commit: a draft is validated, then applied to the working model as *draft* elements; the
developer approves them one review item at a time (ADR 0014) and the phase commit happens when all are.
"""

# implements: ENV-02, ENV-05, ENV-11, ENV-12, ENV-64

import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from env.adapters.python import GLUE_PATHS, PythonAdapter
from env.agents.code import CodeAgent, CodeResult
from env.agents.critic import DesignCritic
from env.agents.failure import FailureAnalyst, locate
from env.agents.design import (FIXED_IN, VIEW_TITLES, VIEWS, DesignAgent, assess_design_change,
                               check_against_requirements, view_diagrams)
from env.adapters.python import finish_code
from env.artefacts.validate import validate as validate_model
from env.consistency.drift import detect_drift
from env.consistency.impact import impact_closure
from env.consistency.rules import accepted_keys, check as consistency_check
from env.consistency.impact import owners as owners_of
from env.agents.requirements import (Clarification, RequirementsAgent, assess_change, change_set_patch,
                                     current_draft, form_to_revision, requirement_patch, requirement_text)
from env.agents.change import ChangeAnalyst
from env.agents.repair import RepairAgent
from env.agents.test import TestAgent, regression_file, requirement_module, write_test_files
from env.artefacts.ops import ModelOp, ModelPatch, PatchError
from env.artefacts.store import ArtefactStore
from env.llm import usage
from env.llm.transport import BudgetExhausted, LLMError
from env.deploy.render import DEPLOY_DIR, Entry, render_deploy, resolve_port
from env.deploy.verify import Check, verify_deploy
from env.tools import ToolContext
from env.testing.derive import project_test_plan
from env.testing.edit import add_imports, remove_test, replace_test_body, traced_tests
from env.testing.webapi import web_api
from env.testing.mutants import check_strength
from env.testing.runner import SET_ASIDE, TEST_DIR, req_status, run_tests, save_set_aside, set_aside

from .events import EventLog
from . import tickets
from .review import complete, file_hash, in_conflict, p1_items, p2_items, p4_items, p5_items, project_files

ITEM_ACTIONS = ["approve_item", "edit_item", "change_item", "accept_conflict"]  # review decisions (ADR 0014)
MAX_PATCH_REPAIRS = 1  # automatic re-drafts when a draft does not validate (NFR-06)
MAX_REPAIR_ROUNDS = 4  # P6: automatic repair rounds per series, then the developer decides (ADR 0026, NFR-06)
MAX_TEST_REPAIR_ROUNDS = 4  # P5: automatic repair rounds before the test gate (ADR 0026, NFR-06)
LEAN_REPAIR_ROUNDS = 2  # P5/P6 in lean mode
MAX_FIX_ROUNDS = 2  # P7: fix attempts for a reproduced bug before the developer decides (NFR-06)
MAX_P3_ROUNDS = 3  # P3: critique rounds; round 1 reviews the design, later rounds only verify what was applied
REGRESSION_DIR = "regression"  # inside 04-tests: tests that reproduced a bug, kept for good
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
    reconciled: dict  # P1: REQ -> {before, kinds, with, conflicts, left} the agent reconciled on its own (ADR 0027)
    review_notes: dict  # item key -> what happened to it last ("changed: …", "kept both", …)
    design_generated: list[str]  # P2 views generated so far, in VIEWS order (one view, then its review)
    design_restart: bool  # "redesign everything": drop the P2 draft and start again from the first view
    design_next: str  # where design_apply goes: gate | design (next view) | commit
    design_conflicts: dict  # P2: diagram key -> [{requirement, kind, reason}] (ADR 0016 §5)
    p2_autofixed: list  # P2: the finding keys the DesignAgent was already asked to fix on approve
    code_approvals: dict  # P4: path in 03-code -> content hash the developer approved (an edit reopens it)
    code_suspect: dict  # P4: path -> why it must be looked at again (a change upstream, ADR 0014)
    test_approvals: dict  # P5: test module -> approved content hash
    test_suspect: dict  # P5: test module -> why it must be looked at again
    back_to: str  # after a change to an earlier phase: the node the run goes back to (gate | design)
    repair_rounds: int  # P6: automatic repair rounds of the current series (a "repair again" starts a new one)
    repairs: list[dict]  # P6: what each repair round found and changed (ADR 0026: groups, changed, tickets)
    repair_before: list[int]  # P6: repair_score before the running repair round (None: no round to judge)
    deploy_next: str  # where deploy goes: deploy_repair (repair on its own) | deploy_gate (ADR 0026)
    shipped_bug: str | None  # the bug ticket "ship anyway" opened; commit_p6 names it on the tickets it leaves open
    test_next: str  # where tests / tests_repair go: tests_repair | test_gate (ADR 0026)
    test_repaired_code: dict  # P5: path in 03-code -> what a P5 repair changed; reviewed at the P5 gate
    ticket: str | None  # P7: the ticket being worked on (CR-…)
    p7_next: str  # where p7_apply goes: p7_gate | change_request | code_gate | bug_reproduce | deploy (after undo)
    design_reason: str  # the DesignAgent's reason for its last design change set (shown when it changes nothing)
    p7_notice: str  # why the last P7 action was refused (an undo that would drop later work), shown at the gate
    bug_next: str  # where the bug path goes: bug_fix | code_gate | p7_gate
    ticket_stage: str  # ADR 0016: "" | requirements (change set in P1) | design (marked, P2 onwards)
    ticket_answers: list[dict]  # answers to the change set's questions
    ticket_next: str  # where ticket_assess goes: ticket_ask | gate | p7_gate
    design_origin: dict | None  # a diagram change that became a requirement change: {key, view, request} (ADR 0017)
    ticket_seeds: list[str]  # IDs the approved change set touched: where the impact closure starts
    ticket_origin: str  # the gate a change set came from (p7_gate | design_gate): where a no-op goes back
    p3_findings: list[dict]  # P3 (ADR 0020): the current critique, each {key, source, kind, view, elements, …}
    p3_round: int  # P3 rounds so far (a round = one critique; applying findings starts the next)
    p3_applied: list[dict]  # the findings applied in the last round: the next round only verifies them
    p3_touched: list[str]  # element IDs the last applied round changed
    p3_done: bool  # the developer approved P3: later design changes (tickets, change requests) skip the critique
    p3_ticket: str | None  # the design ticket that applies ticked findings; closed when P2 approves it
    p3_notice: str  # shown at the P3 gate (e.g. nothing ticked)
    p3_next: str  # where critique / p3_gate / p3_apply go
    fix_rounds: int  # P7: fix attempts for the current bug
    retry_node: str


@dataclass
class Deps:
    agent: RequirementsAgent
    events: Callable[[str], EventLog]
    design: DesignAgent | None = None  # None: the graph ends after P1
    code: CodeAgent | None = None  # None: the graph ends after P2
    tests: TestAgent | None = None  # None: the graph ends after P4
    deploy_mode: str | None = None  # auto | docker | local; None: the graph ends after P5
    failure: FailureAnalyst | None = None  # P6 repair loop and P7 bug fixes (ADR 0015)
    repair: RepairAgent | None = None  # one agent that reads, changes and runs (ADR 0028); replaces the split above
    change: ChangeAnalyst | None = None  # where a change asked for in any phase starts (ADR 0030)
    critic: DesignCritic | None = None  # P3 design critique (ADR 0020); None: P2 goes straight to P4
    seeded_faults: int = 0  # test strength (W4 #3): faults seeded per passing requirement after each test run; 0 = off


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
        deps.events(state["run_id"]).log(agent, phase, f"{what} failed: {e}", level="error", kind="error")
        raise StepFailed({"gate": "error", "phase": phase, "reason": reason, "message": str(e), "step": what,
                          "options": ["retry"]}) from None


def _log_tools(log, agent: str, phase: str, r) -> None:
    """Which tools an agent step called and why its loop ended (ADR 0018): what the report measures."""
    if getattr(r, "rounds", 0):
        calls = ", ".join(r.tool_calls[:8]) + (" …" if len(r.tool_calls) > 8 else "")
        log.log(agent, phase, f"{len(r.tool_calls)} tool call(s) in {r.rounds} round(s), ended: {r.stop}"
                + (f" — {calls}" if calls else ""), kind="tool_calls", rounds=r.rounds, stop=r.stop,
                tool_calls=r.tool_calls, cached=r.cached)


def _guarded(name: str, fn):
    """A work node whose LLM failure routes to the `llm_error` gate instead of crashing or interrupting. Its LLM
    calls are booked to the run and the ticket being worked on (ADR 0021)."""
    def node(state: EnvState) -> EnvState:
        try:
            with usage.scope(state.get("run_id"), state.get("ticket")):
                return {**fn(state), "llm_error": None}
        except StepFailed as f:
            return {"llm_error": {**f.gate, "node": name}}
    return node


def _ticket_scoped(fn):
    def node(state: EnvState):
        with usage.scope(state.get("run_id"), state.get("ticket")):
            return fn(state)
    return node


def _or_error(route):
    """Wrap a router: a failed LLM step goes to the error gate first."""
    return lambda s: "llm_error" if s.get("llm_error") else route(s)


def _entry(e) -> dict:
    """The CodeAgent's entry point as the run state keeps it (P6 renders and checks from it)."""
    return {"kind": e.kind, "run": e.run, "port": e.port, "health": e.health,
            "smoke_input": list(getattr(e, "smoke_input", []) or [])}


def _drop_conflicts(conflicts: dict, rid: str) -> dict:
    """Forget every conflict that involves `rid` (it changed, or the developer accepted it)."""
    return {k: [c for c in cs if c.get("other") != rid] for k, cs in conflicts.items() if k != rid
            and any(c.get("other") != rid for c in cs)}


RECONCILE_ASK = ("Resolve these conflicts with the other requirements, keeping what this requirement must say:\n{lines}\n"
                 "For a duplicate, state the shared behaviour in ONE requirement only: drop it from this one when the "
                 "other covers it. For a contradiction, keep the side the developer's latest change asked for. Do not "
                 "add references to other requirements.")


def _req_fields(model, rid: str) -> dict:
    """A requirement as an `update` op takes it — what "undo" writes back, criteria with their own AC- IDs."""
    r = model.requirements[rid]
    return {"name": r.name, "description": r.description, "kind": r.kind, "priority": r.priority,
            "nfr_category": r.nfr_category, "flags": list(r.flags),
            "acceptance": [{"id": a.id, "given": a.given, "when": a.when, "then": a.then} for a in r.acceptance]}


def reconcile(state: dict, deps: "Deps", store: ArtefactStore, conflicts: dict, notes: dict,
              rids: list[str]) -> tuple[dict, dict, dict, set[str]]:
    """ADR 0027: after an AGENT's change, each requirement in `rids` that is in conflict is rewritten by the agent
    once, then checked again. What is still a contradiction stays blocking; a duplicate left is only a note. Never a
    loop: a second conflict goes to the developer. Returns conflicts, notes, reconciled (rid -> before, kinds,
    partners, left) and the changed IDs."""
    agent, log = deps.agent, deps.events(state["run_id"])
    reconciled, changed = dict(state.get("reconciled") or {}), set()
    for rid in rids:
        found = conflicts.get(rid) or []
        if not found or rid not in store.load().requirements:
            continue
        model = store.load()
        before = _req_fields(model, rid)
        ask = RECONCILE_ASK.format(lines="\n".join(f"- {c['kind']} with {c['other']}: {c['reason']}" for c in found))
        log.log(agent.name, "P1", f"Reconciling {rid}: " + ", ".join(f"{c['kind']} with {c['other']}" for c in found),
                kind="item_changed")
        try:
            patch, warnings, res = agent.revise_one(model, state["description"], rid, ask)
            applied = store.apply(patch)
        except (LLMError, PatchError) as e:  # the conflict stays with the developer, as before ADR 0027
            log.log(agent.name, "P1", f"Could not reconcile {rid}: {e}", level="warning")
            continue
        store.set_status([rid], "draft")
        changed |= _changed_ids(applied)
        conflicts = _drop_conflicts(conflicts, rid)
        try:
            left, _ = agent.check(store.load(), rid)
        except LLMError as e:
            left = []
            log.log(agent.name, "P1", f"Conflict check for {rid} failed: {e}", level="warning")
        blocking = [c.model_dump() for c in left if c.kind == "contradiction"]
        if blocking:
            conflicts[rid] = blocking
        kinds = sorted({c["kind"] for c in found})
        partners = sorted({c["other"] for c in found})
        reconciled[rid] = {"before": before, "kinds": kinds, "with": partners, "conflicts": found,
                           "left": bool(blocking)}
        note = f"Reconciled automatically ({', '.join(kinds)} with {', '.join(partners)}) — compare and approve, or undo"
        dup = [c.other for c in left if c.kind == "duplicate"]
        if dup:
            note += f"; still overlaps with {', '.join(dup)} (not blocking)"
        if blocking:
            note += "; a contradiction is left — decide it below"
        notes[rid] = note
        log.log(agent.name, "P1", f"{rid} reconciled" + (" — a contradiction is left" if blocking else ""),
                tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached, kind="conflict")
        for w in warnings:
            log.log(agent.name, "P1", w, level="warning")
    return conflicts, notes, reconciled, changed


def _changed_ids(applied) -> set[str]:
    return {c.id for c in applied.changes if c.kind != "trace"}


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


# ------------------------------------------------------------------ repair until green (ADR 0026)
def failure_groups(model, cases) -> list[dict]:
    """Failing generated tests, grouped per requirement's test module (a regression test on its own, a run that
    did not happen as one group): one FailureAnalyst call per group, so one round can fix several files. A skipped
    generated test counts too: it tests nothing, so it is fixed or removed with a reason like a failing one (live run
    2026-12-04: the TestAgent skipped 7 tests "table code not exposed", and P5 would have closed with them)."""
    groups: dict[str, dict] = {}
    for c in cases:
        if c.outcome not in ("failed", "error", "skipped"):
            continue
        t = model.tests.get(c.tst or "")
        if t is None:  # pytest could not collect or run: the module it names, if any
            m = re.search(r"test_req_(\d+)\.py", c.message)
            rid = f"REQ-{m.group(1)}" if m and f"REQ-{m.group(1)}" in model.requirements else None
            key, regression = f"{TEST_DIR}/{requirement_module(rid)}" if rid else f"{TEST_DIR} (no test ran)", False
        else:
            rid = next((r for r in t.verifies if r in model.requirements), None)
            regression = t.level == "regression"
            key = f"{TEST_DIR}/{REGRESSION_DIR} {c.tst}" if regression or not rid else f"{TEST_DIR}/{requirement_module(rid)}"
        g = groups.setdefault(key, {"key": key, "rid": rid, "regression": regression, "tests": [], "lines": []})
        g["tests"].append(c.tst or c.name)
        g["lines"].append(f"{c.tst or c.name} — {t.name if t else c.name} ({c.outcome}):\n{c.message[:1500]}")
    out = []
    for g in groups.values():
        head = (f"The generated tests of {g['rid']}" if g["rid"] else "Generated tests") + \
            f" ({g['key']}) fail: {len(g['tests'])} test(s)\n"
        body = "\n\n".join(g.pop("lines"))
        out.append({**g, "count": len(g["tests"]), "failure": head + body[-(2900 - len(head)):], "output": body[-6000:]})
    return out


def collection_error(group: dict) -> str | None:
    """The import/collection error of a test module, if that is why its tests fail: a test bug by definition — the
    tests never reached the app (live run 2026-12-02: `from app import app` was analysed as a glue bug)."""
    text = group.get("output") or group.get("failure") or ""
    if not re.search(r"collection failure|ERROR collecting|while importing test module", text):
        return None
    m = re.search(r"^.*(?:Error while importing test module|Error:).*$", text, re.M)
    return (m.group(0).strip() if m else "the test module could not be collected")[:300]


def _signature(groups: list[dict]) -> list[list]:
    """What is failing, coarse enough to survive rewritten tests (new TST IDs): failures per group."""
    return sorted([g["key"], g["count"]] for g in groups)


def failing(groups: list[dict]) -> int:
    return sum(g.get("count", 0) for g in groups or [])


def repair_score(groups: list[dict]) -> list[int]:
    """P6: [failed app checks, failing tests]. An app that runs beats one with fewer failing tests (live run
    2026-12-02: the round that fixed the crashing home page also broke 12 tests and was undone as "worse")."""
    app = sum(g.get("count", 0) for g in groups or [] if g.get("key") == "deployment")
    return [app, failing(groups) - app]


def deployment_failures(groups: list[dict]) -> list[dict]:
    """What a P6 repair round works on: the app itself (start, health, pages, use-case calls). Failing generated
    tests are P5's to repair; P6 only reports them."""
    return [g for g in groups or [] if g.get("key") == "deployment"]


def made_worse(after: list[int], before: "list[int] | int") -> bool:
    """Compared in order: first whether the app runs, then the failing tests. A plain number (a run checkpointed
    before this rule) is compared with all failures."""
    return sum(after) > before if isinstance(before, int) else tuple(after) > tuple(before)


REPAIR_SNAPSHOT = Path(".env-run") / "before-repair"


def save_before_repair(root: Path) -> None:
    """Code, tests and model as they are before a repair round, so a round that makes things worse can be undone."""
    snap = Path(root) / REPAIR_SNAPSHOT
    shutil.rmtree(snap, ignore_errors=True)
    for rel in (CODE_DIR, TEST_DIR):
        if (Path(root) / rel).exists():
            shutil.copytree(Path(root) / rel, snap / rel, ignore=shutil.ignore_patterns("__pycache__"))
    (snap / "model").mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(root) / "model" / "model.json", snap / "model" / "model.json")
    if (Path(root) / SET_ASIDE).exists():
        shutil.copy2(Path(root) / SET_ASIDE, snap / "set-aside.json")
    (snap / ROUND_OPEN).write_text("a repair round is changing the project", encoding="utf-8")


ROUND_OPEN = "ROUND-OPEN"  # in the snapshot while a round's changes are not judged yet


def close_round(root: Path) -> None:
    """The round's changes are judged (kept, partly put back or undone): nothing to roll back any more."""
    (Path(root) / REPAIR_SNAPSHOT / ROUND_OPEN).unlink(missing_ok=True)


def _assertion(message: str | None) -> str:
    """The line of a pytest failure that says what was wrong (`E   assert [] == [...]`), not where."""
    lines = [l.strip() for l in (message or "").splitlines() if l.strip()]
    e = [l for l in lines if l.startswith("E ")]
    return (e[0][1:].strip() if e else lines[-1] if lines else "")[:200]


def broken_by(root: Path, reverted: list[str], limit: int = 8) -> dict[str, list[str]]:
    """Which tests that pass now failed with each change salvage put back: the rejected files (kept in
    .env-run/rejected) are swapped in for one test run each. Live run 2026-12-03: the analyst proposed the same fix
    three times — it knew it had been undone, not which tests it broke, so it could not find a fix for both."""
    root, kept, out = Path(root), Path(root) / REPAIR_SNAPSHOT.parent / "rejected", {}
    now = {c.name: c for c in run_tests(root).cases}
    for unit in reverted:
        files = [f for f in unit.split(" + ") if (kept / f).is_file()]
        if not files or unit == "the rewritten tests":
            continue
        mine = {f: (root / f).read_bytes() if (root / f).is_file() else None for f in files}
        try:
            for f in files:
                (root / f).write_bytes((kept / f).read_bytes())
            cases = run_tests(root).cases
        finally:
            for f, data in mine.items():
                if data is None:
                    (root / f).unlink(missing_ok=True)
                else:
                    (root / f).write_bytes(data)
        out[unit] = [f"{c.tst or c.name}: {_assertion(c.message) or c.outcome}"
                     for c in cases if c.outcome in ("failed", "error")
                     and now.get(c.name) is not None and now[c.name].outcome == "passed"][:limit]
    return out


def rollback_interrupted(root: Path) -> bool:
    """A round that died before its changes were judged (the server stopped mid-round) left them on disk; the run
    continues from the checkpoint before that round, so the project goes back to the snapshot first. Live run
    2026-12-03: the next round took the half-done round's code as its "before", and the undo restored 41 failing
    tests instead of 14."""
    if not (Path(root) / REPAIR_SNAPSHOT / ROUND_OPEN).exists():
        return False
    undo_repair(root)
    close_round(root)
    return True


def undo_repair(root: Path) -> None:
    """Put back what `save_before_repair` kept (the model atomically: the UI may read it at the same moment)."""
    snap = Path(root) / REPAIR_SNAPSHOT
    for rel in (CODE_DIR, TEST_DIR):
        shutil.rmtree(Path(root) / rel, ignore_errors=True)
        if (snap / rel).exists():
            shutil.copytree(snap / rel, Path(root) / rel)
    tmp = Path(root) / "model" / "model.json.undo"
    shutil.copy2(snap / "model" / "model.json", tmp)
    tmp.replace(Path(root) / "model" / "model.json")
    (Path(root) / SET_ASIDE).unlink(missing_ok=True)  # the round's proposals go with its changes
    if (snap / "set-aside.json").exists():
        shutil.copy2(snap / "set-aside.json", Path(root) / SET_ASIDE)


def carry_methods(old: str, new: str) -> str:
    """`new` (a class skeleton) with the methods the same class had in `old` but `new` lacks — what a repair added to
    a data class (e.g. `__bool__`, a helper) survives a regeneration from the changed design (ADR 0028)."""
    import ast
    try:
        a, b = ast.parse(old), ast.parse(new)
    except SyntaxError:
        return new
    cls_new = next((n for n in b.body if isinstance(n, ast.ClassDef)), None)
    cls_old = next((n for n in a.body if isinstance(n, ast.ClassDef) and cls_new and n.name == cls_new.name), None)
    if cls_new is None or cls_old is None:
        return new
    fns = (ast.FunctionDef, ast.AsyncFunctionDef)
    have = {n.name for n in cls_new.body if isinstance(n, fns)}
    old_lines, extra = old.splitlines(), []
    for n in cls_old.body:
        if isinstance(n, fns) and n.name not in have:
            first = min([n.lineno, *(d.lineno for d in n.decorator_list)]) - 1
            extra += ["", *old_lines[first:n.end_lineno]]
    if not extra:
        return new
    lines = new.splitlines()
    return "\n".join(lines[:cls_new.end_lineno] + extra + lines[cls_new.end_lineno:]) + "\n"


TRACE_MARK = re.compile(r"""trace\(\s*["'](TST-\d+)["']""")


def test_ids_in_files(root: Path) -> dict[str, str]:
    """TST ID -> the test file (relative to the project) whose function carries its trace marker."""
    out, top = {}, Path(root) / TEST_DIR
    for p in sorted(top.rglob("*.py")) if top.exists() else []:
        for tid in TRACE_MARK.findall(p.read_text(encoding="utf-8", errors="replace")):
            out.setdefault(tid, p.relative_to(root).as_posix())
    return out


def changed_since_snapshot(root: Path) -> list[str]:
    """Files of 03-code and 04-tests that differ from the repair snapshot (changed, added or removed)."""
    root, snap, out = Path(root), Path(root) / REPAIR_SNAPSHOT, set()

    def files(base: Path, rel: str) -> dict[str, bytes]:
        top = base / rel
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in top.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts} if top.exists() else {}

    for rel in (CODE_DIR, TEST_DIR):
        old, new = files(snap, rel), files(root, rel)
        out |= {f for f in old.keys() | new.keys() if old.get(f) != new.get(f)}
    return sorted(out)


def restore_removed_tests(root: Path, before: dict[str, str], keep: set[str]) -> list[str]:
    """A test function the repair removed without setting it aside comes back: its whole file is restored from the
    snapshot (ADR 0028 — dropping a test is the developer's decision, never a side effect of a fix)."""
    now, snap = test_ids_in_files(root), Path(root) / REPAIR_SNAPSHOT
    gone = sorted(t for t in before if t not in now and t not in keep)
    for rel in sorted({before[t] for t in gone}):
        if (snap / rel).is_file():
            (Path(root) / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap / rel, Path(root) / rel)
    return gone


def salvage_repair(root: Path, score: Callable[[], list[int]],
                   together: list[list[str]] | None = None) -> tuple[list[int], list[str]]:
    """Keep the parts of a repair round that help (ADR 0026). Each code file the round changed, added or removed —
    and its tests together with the model, which hold the same TST elements — is put back on its own; the revert is
    kept only if `score` (failures, compared in order) goes down. Returns the final score and what was reverted.
    Live run 2026-12-02: every round fixed some tests and broke others, and undoing whole rounds kept neither.
    `together`: files one fix changed together (a method and its callers, live run 2026-12-03) — kept or put back
    as one unit, since half of such a change breaks what the other half fixes."""
    root, snap = Path(root), Path(root) / REPAIR_SNAPSHOT

    def files(base: Path, rel: str) -> dict[str, bytes]:
        top = base / rel
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in top.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts} if top.exists() else {}

    old, new = files(snap, CODE_DIR), files(root, CODE_DIR)
    units: list[list[str]] = []
    for f in sorted(old.keys() | new.keys()):
        if old.get(f) == new.get(f) or any(f in u for u in units):
            continue
        group = next((set(g) for g in together or [] if f in g), {f})
        units.append(sorted(x for x in group if old.get(x) != new.get(x)))
    tests_old = {**files(snap, TEST_DIR), "model/model.json": (snap / "model" / "model.json").read_bytes()}
    tests_new = {**files(root, TEST_DIR), "model/model.json": (root / "model" / "model.json").read_bytes()}
    if tests_old != tests_new and tests_old["model/model.json"] == tests_new["model/model.json"]:
        # targeted test fixes leave the model alone: each module is kept or put back on its own (live run
        # 2026-12-04: one bad rewrite took every other test fix of the round with it)
        units += [[f] for f in sorted(tests_old.keys() | tests_new.keys()) if tests_old.get(f) != tests_new.get(f)]
    elif tests_old != tests_new:
        units.append(sorted(tests_old.keys() | tests_new.keys()))
    reference = {**old, **tests_old}

    def put(state: dict[str, bytes], unit: list[str]) -> None:
        for f in unit:
            p = root / f
            if f in state:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_name(p.name + ".salvage")
                tmp.write_bytes(state[f])
                tmp.replace(p)  # atomic: the UI may read the model at the same moment
            else:
                p.unlink(missing_ok=True)

    best, reverted = list(score()), []
    for unit in units if units and any(best) else []:
        mine = {f: (root / f).read_bytes() for f in unit if (root / f).is_file()}
        # which part of the unit to put back: the whole unit, or only some of its files (a group of linked
        # fixes may hold one that helps — live run 2026-12-03: main.py's correct fix went back with the rest)
        tests_unit = any(f.startswith(f"{TEST_DIR}/") or f.startswith("model/") for f in unit)
        parts = [unit] if tests_unit else \
            [list(c) for n in range(1, len(unit) + 1) for c in combinations(unit, n)] if len(unit) <= 4 \
            else [unit, *([f] for f in unit)]  # tests and model hold the same TST elements: never split
        choice = None
        for part in parts:  # fewest files first: of equally good choices, the one keeping the most changes
            put(reference, part)
            now = list(score())
            put(mine, part)
            if tuple(now) < tuple(best):
                best, choice = now, part
        if choice:
            kept = root / REPAIR_SNAPSHOT.parent / "rejected"  # what was put back stays readable for diagnosis
            for f in choice:
                if f in mine:
                    (kept / f).parent.mkdir(parents=True, exist_ok=True)
                    (kept / f).write_bytes(mine[f])
            put(reference, choice)
            reverted.append("the rewritten tests" if any(f.startswith("model/") for f in choice)
                            else " + ".join(choice))
    return best, reverted


def _forget_reverted(state: dict, updates: dict, entry: dict, reverted: list[str]) -> dict:
    """A file salvage_repair put back is as it was before the round: not changed, not to be reviewed again."""
    updates = {k: dict(v) if isinstance(v, dict) else v for k, v in updates.items()}
    for path in [x for unit in reverted for x in unit.split(" + ")]:  # "a + b": a fix's files put back together
        if path == "the rewritten tests":
            entry["changed"] = [c for c in entry.get("changed", []) if not c.startswith(f"{TEST_DIR}/")]
            if "test_approvals" in updates:
                updates["test_approvals"] = dict(state.get("test_approvals") or {})
            continue
        if path.startswith(f"{TEST_DIR}/"):  # one test module a targeted fix changed
            module = path.removeprefix(f"{TEST_DIR}/")
            entry["changed"] = [c for c in entry.get("changed", []) if c != path]
            updates.get("review_notes", {}).pop(module, None)
            if "test_approvals" in updates and module in (state.get("test_approvals") or {}):
                updates["test_approvals"][module] = state["test_approvals"][module]
            continue
        rel = path.removeprefix(f"{CODE_DIR}/")
        entry["changed"] = [c for c in entry.get("changed", []) if c != path]
        updates.get("review_notes", {}).pop(path, None)
        updates.get("test_repaired_code", {}).pop(rel, None)
        if rel in (state.get("code_approvals") or {}) and "code_approvals" in updates:
            updates["code_approvals"][rel] = state["code_approvals"][rel]
    return updates


def plan_fixes(planned: list[tuple[dict, dict[str, str]]], put_back: set[str]) -> tuple[dict, list, int]:
    """Which fixes of a round run now. `planned`: (group record, code file -> its fix) per analysed group; `put_back`:
    the code files the last round's salvage put back. Normally every fix runs (merged per file). But where the last
    round put a file back, only one fix per such file runs — the group with the most failing tests first — and the
    others wait: fixes merged into one file are kept or undone together, and a wrong one took the right ones with
    it (live run 2026-12-03: load_log's correct fix went back with a wrong build_page change, round after round).
    Returns file -> fixes, the files that change together (one unit for salvage), and how many groups wait."""
    fixes: dict[str, list[str]] = {}
    together, busy, deferred = [], set(), 0
    for ge, texts in sorted(planned, key=lambda p: -len(p[0].get("tests") or [])):
        if put_back & set(texts) and busy & set(texts):
            ge["action"] = "next round: " + ge["action"] + " (one fix per file after a put-back)"
            deferred += 1
            continue
        busy |= set(texts)
        for f, text in texts.items():
            fixes.setdefault(f, []).append(text)
        if len(texts) > 1:
            together.append([f"{CODE_DIR}/{f}" for f in texts])
    return fixes, together, deferred


def glue_files(code_root: Path, designed: set[str]) -> dict[str, str]:
    """The entry point's files as they are (main.py, templates, static, requirements.txt): what a change of the
    entry point starts from, instead of writing them anew."""
    out = {}
    for f in sorted(Path(code_root).rglob("*")) if Path(code_root).exists() else []:
        rel = f.relative_to(code_root).as_posix()
        if f.is_file() and "__pycache__" not in f.parts and rel not in designed and (
                GLUE_PATHS.match(rel) or rel == "requirements.txt"):
            out[rel] = f.read_text(encoding="utf-8", errors="replace")
    return out


def gate_views(state: dict) -> list[dict]:
    """The generated views for the P2 gate. Their warnings come from the view's first generation; while a ticket is
    worked they are history, not the ticket's (live run 2026-12-03: CR-002 changed nothing, yet the gate said
    "2 reference(s) the agent got wrong were dropped" from the start of the run)."""
    views = state.get("design_views") or []
    return [{**v, "warnings": []} for v in views] if state.get("ticket") else views


def repair_stop(groups: list[dict], series: list[dict], cap: int) -> str | None:
    """Why the automatic repair stops here (NFR-06), or None to run another round. `series`: the rounds since the
    last start (a test run in P5, the first check or a "repair again" in P6)."""
    if not groups:
        return None
    last = series[-1] if series else None
    if last and last.get("stopped"):
        return last["stopped"]
    if len(series) >= cap:
        return f"{cap} automatic repair round(s) used — the cap (NFR-06)"
    given_up = {g["key"] for e in series for g in e["groups"] if g.get("needs_developer")}
    if all(g["key"] in given_up for g in groups):
        tickets_ = sorted({g["ticket"] for e in series for g in e["groups"] if g.get("ticket")})
        return "only failures the agents may not change are left — they need the developer" + (
            f" (ticket {', '.join(tickets_)})" if tickets_ else "")
    if last and _signature(groups) == last["before"] and not last.get("deferred"):  # fixes still waiting: go on
        return f"no progress: round {last['round']} left the same failures"
    return None


def lean_mode(deps: "Deps") -> bool:
    """Lean mode (default; ENV_LEAN=0 switches it off): the whole design in one call, a change to it in one call,
    consistency findings that inform instead of block, one fault-judged fix attempt per finding set, no
    automatic cascade and no LLM conflict check (run 2026-12-05: per-view calls and stacked repair loops spent
    2.6 M tokens in P2 and stopped on a finding the design did not have)."""
    return os.environ.get("ENV_LEAN", "1") == "1" and hasattr(deps.design, "design_all")


def build_p1_graph(deps: Deps, checkpointer):
    agent = deps.agent
    lean = lean_mode(deps)
    # lean mode: two automatic repair rounds, then the developer decides (a round costs minutes and dollars)
    test_repair_cap = LEAN_REPAIR_ROUNDS if lean else MAX_TEST_REPAIR_ROUNDS
    deploy_repair_cap = LEAN_REPAIR_ROUNDS if lean else MAX_REPAIR_ROUNDS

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
        log.log(agent.name, "P1", "Writing the requirements draft" + (" (revising after feedback)" if state.get("feedback") else ""), kind="phase_started")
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
                "review_notes": {}, "reconciled": {}}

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
                           "items": p1_items(model, conflicts, state.get("review_notes"), _marks(state)),
                           "ticket": _ticket_card(state),
                           "conflicts": {rid: in_conflict(conflicts, rid) for rid in model.requirements
                                         if in_conflict(conflicts, rid)},
                           "reconciled": {k: v for k, v in (state.get("reconciled") or {}).items()
                                          if k in model.requirements},
                           "rules": [{"id": i, "name": b.name, "text": b.condition} for i, b in model.rules.items()],
                           "glossary": [{"id": i, "name": t.name, "text": t.description} for i, t in model.glossary.items()],
                           "warnings": state.get("warnings", []), "provenance": patch["provenance"],
                           "options": ["approve", "revise", "reject", *ITEM_ACTIONS, "undo_reconcile",
                                       *(["change_earlier"] if deps.change and deps.design else [])]})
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
        reconciled = dict(state.get("reconciled") or {})
        action, key, propagated = act.get("action"), act.get("item"), {}
        items = {i["key"]: i for i in p1_items(store.load(), conflicts)}
        item = items.get(key)
        # A contradiction the agent decided on its own is approved one by one, never in bulk (ADR 0027).
        chosen = {k for k, v in reconciled.items() if "contradiction" in v.get("kinds", [])}
        if action == "approve":  # everything still open, except what is in conflict
            for i in items.values():
                if i["status"] != "conflict" and not (set(i["ids"]) & chosen and i["status"] != "approved"):
                    store.set_status(i["ids"], "approved")
            log.log("developer", "P1", "Approved every remaining requirement"
                    + (f" except the reconciled contradiction(s) {', '.join(sorted(chosen))}" if chosen else ""),
                    kind="item_approved")
        elif action == "undo_reconcile" and key in reconciled:
            rec = reconciled.pop(key)
            try:
                store.apply(ModelPatch(agent="developer", phase="P1", provenance="EDITED", summary=f"undo reconcile {key}",
                                       ops=[ModelOp(op="update", kind="requirement", id=key, fields=rec["before"],
                                                    reason="the developer undid the automatic reconcile")]))
            except PatchError as e:
                notes[key] = f"undo failed: {e}"
                log.log("orchestrator", "P1", notes[key], level="error")
            else:
                store.set_status([key], "draft")
                conflicts = _drop_conflicts(conflicts, key)
                conflicts[key] = rec["conflicts"]
                notes[key] = "automatic reconcile undone — decide the conflict"
                log.log("developer", "P1", f"Undid the automatic reconcile of {key}", kind="item_changed")
        elif item is None:
            log.log("orchestrator", "P1", f"Unknown review item {key!r}", level="warning")
        elif action == "approve_item":
            if item["status"] == "conflict":
                log.log("orchestrator", "P1", f"{key} is in conflict — resolve it before approving", level="warning")
            else:
                store.set_status(item["ids"], "approved")
                log.log("developer", "P1", f"Approved {key} {item['title']}", kind="item_approved")
        elif action == "accept_conflict":
            for other in [c["other"] for c in in_conflict(conflicts, key)]:
                notes[other] = f"conflict with {key} accepted by the developer"
                reconciled.pop(other, None)  # decided by the developer: no longer the agent's choice
            reconciled.pop(key, None)
            conflicts = _drop_conflicts(conflicts, key)
            notes[key] = "conflict accepted by the developer"
            log.log("developer", "P1", f"Kept {key} although it conflicts", kind="conflict")
        elif action in ("edit_item", "change_item") and item["kind"] == "requirement":
            model = store.load()
            if action == "edit_item":
                patch, warnings = requirement_patch(model, key, form_to_revision(model, key, act.get("fields") or {}),
                                                    "edited by the developer")
                how = "edited by the developer"
            else:
                feedback = (act.get("feedback") or "").strip() or "Improve this requirement."
                log.log(agent.name, "P1", f"Revising {key}: {feedback}", kind="item_changed")
                patch, warnings, res = _with_retry(state, deps, f"revise {key}", lambda: agent.revise_one(
                    model, state["description"], key, feedback))
                log.log(agent.name, "P1", f"{key} revised", tokens=res.prompt_tokens + res.completion_tokens,
                        cached=res.cached)
                how = f"changed as asked: {feedback}"
            for w in warnings:
                log.log(agent.name, "P1", w, level="warning")
            try:
                applied = store.apply(patch)
            except PatchError as e:
                notes[key] = f"the change could not be applied: {e}"
                log.log("orchestrator", "P1", notes[key], level="error")
                return {"review_notes": notes, "review_action": None}
            store.set_status([key], "draft")  # changed → needs approval again
            reconciled.pop(key, None)
            changed = _changed_ids(applied)
            notes[key] = how
            conflicts = _drop_conflicts(conflicts, key)
            try:  # advisory: a failing check never blocks the edit
                found, res = agent.check(store.load(), key)
                if found:
                    conflicts[key] = [c.model_dump() for c in found]
                    log.log(agent.name, "P1", f"{key} conflicts with " + ", ".join(c.other for c in found),
                            level="warning", tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached, kind="conflict")
            except LLMError as e:
                log.log(agent.name, "P1", f"Conflict check for {key} failed: {e}", level="warning")
            if action == "change_item" and conflicts.get(key):  # the agent's change: it reconciles, once (ADR 0027)
                conflicts, notes, reconciled, more = reconcile({**state, "reconciled": reconciled}, deps, store,
                                                               conflicts, notes, [key])
                changed |= more
            propagated = _propagate({**state, "review_notes": notes}, store, changed, f"{key} {how}"[:120], {key})
            notes = {**propagated.get("review_notes", notes), key: notes[key]}
        else:
            log.log("orchestrator", "P1", f"Cannot {action} {key}", level="warning")
        done = complete(p1_items(store.load(), conflicts))
        return {**propagated, "conflicts": conflicts, "review_notes": notes, "reconciled": reconciled,
                "review_action": None, "outcome": "approved" if done else ""}

    def commit_p1(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        m = store.load()
        ids = [*m.requirements, *m.clarifications, *m.rules, *m.glossary]
        sha = _commit(state, store, "P1", ids, "requirements")
        # the commit first, then the impact it causes: logged the other way round, a ticket's story read P2 → P1
        deps.events(state["run_id"]).log("orchestrator", "P1", f"Requirements approved and committed ({sha[:7]})", kind="phase_approved")
        extra = _ticket_impact(state, store) if state.get("ticket") and state.get("ticket_stage") == "requirements" else {}
        return {**extra, "commit": sha, "phase": "P2"}

    def _commit(state: EnvState, store: ArtefactStore, gate: str, ids: list[str], message: str,
                ticket: str | None = None) -> str:
        """Commit an approved phase together with the run's history so far (ADR 0015): the project folder —
        and so a showcase in `showcases/` — carries its own record of what happened, not only `.env-home/`.
        The ticket being worked on goes into the commit, so its change set can be undone later."""
        events = deps.events(state["run_id"]).path
        if events.exists():
            target = store.root / "history" / "events.jsonl"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(events, target)
        return store.commit(gate, ids, message=message, ticket=ticket or state.get("ticket"))

    # ------------------------------------------------------------------ change propagation (ADR 0014)
    def _item_of(model, generated: list[str], eid: str) -> str | None:
        """The review item (P1 requirement or P2 diagram) that shows element `eid`."""
        if eid in model.requirements:
            return eid
        for i in p2_items(model, generated):
            if eid in i["ids"]:
                return i["key"]
        return None

    def _propagate(state: EnvState, store: ArtefactStore, changed: set[str], cause: str,
                   exclude: set[str] = frozenset()) -> dict:
        """Mark what depends on `changed` as suspect, with the reason: approved model elements get the status
        `suspect`, code files and test modules a note in the state. One step only (see consistency.impact)."""
        root, model = Path(state["project_root"]), store.load()
        code_root = root / CODE_DIR
        structure = deps.code.adapter.extract_structure(code_root) if deps.code and code_root.exists() else None
        imp = impact_closure(model, set(changed), structure)  # transitive (ADR 0016)
        notes = dict(state.get("review_notes") or {})
        code_suspect, test_suspect = dict(state.get("code_suspect") or {}), dict(state.get("test_suspect") or {})
        if not imp:
            return {}
        generated, statuses = state.get("design_generated") or [], {}
        for coll in ("requirements", "actors", "use_cases", "concepts", "domain_assocs", "classes", "associations",
                     "enums", "state_machines", "sequences", "components", "nodes", "artifacts", "comm_paths", "tests"):
            statuses.update({eid: el.status for eid, el in getattr(model, coll).items()})
        marked = [eid for eid in imp.elements if eid not in exclude and statuses.get(eid) == "approved"
                  and not eid.startswith("TST-")]
        store.set_status(marked, "suspect")
        for eid in marked:
            key = _item_of(model, generated, eid)
            if key:
                notes[key] = f"suspect: {imp.elements[eid]} ({cause})"
        for rel, why in imp.code_files.items():
            code_suspect[rel] = f"suspect: {why} ({cause})"
        for rid, why in imp.test_modules.items():
            if (root / TEST_DIR / requirement_module(rid)).exists():
                test_suspect[requirement_module(rid)] = f"suspect: {why} ({cause})"
        # a test module that uses a changed class by name must be re-derived too — tests trace to requirements,
        # not to classes, so the graph alone does not reach them (ADR 0017: split GameService → TurnLoop)
        names = {c.name for eid, c in model.classes.items() if eid in changed}  # changed, not merely suspect
        tests_root = root / TEST_DIR
        for rel in [r for r in project_files(tests_root) if r.endswith(".py") and r != "conftest.py"] if names else []:
            text = (tests_root / rel).read_text(encoding="utf-8", errors="replace")
            hit = next((n for n in sorted(names) if re.search(rf"\b{re.escape(n)}\b", text)), None)
            if hit and rel not in test_suspect:
                test_suspect[rel] = f"suspect: uses {hit}, which changed ({cause})"
        if names and deps.code and code_root.exists():  # the same for glue code (the entry point) — no class owns it
            owned = {deps.code.adapter.module_of(model, eid) for eid in [*model.classes, *model.enums]}
            for rel in [r for r in project_files(code_root) if r.endswith(".py") and r not in owned
                        and not r.endswith("__init__.py")]:
                text = (code_root / rel).read_text(encoding="utf-8", errors="replace")
                hit = next((n for n in sorted(names) if re.search(rf"\b{re.escape(n)}\b", text)), None)
                if hit and rel not in code_suspect:
                    code_suspect[rel] = f"suspect: uses {hit}, which changed ({cause})"
        cid = state.get("ticket")
        if cid:  # what the ticket being worked on touched (ADR 0016)
            tickets.add_marks(store, cid, {**{e: "suspect" for e in marked},
                                           **{f"{CODE_DIR}/{r}": "suspect" for r in code_suspect},
                                           **{f"{TEST_DIR}/{requirement_module(r)}": "suspect" for r in imp.test_modules},
                                           **{f"{TEST_DIR}/{r}": "suspect" for r in test_suspect}})
        deps.events(state["run_id"]).log("orchestrator", state.get("phase", ""), f"Impact of {cause}: "
                                         f"{len(marked)} approved element(s), {len(imp.code_files)} file(s), "
                                         f"{len(imp.test_modules)} test module(s) to re-check; {imp.untouched} unchanged",
                                         kind="impact")  # normal work of a change, not a warning
        return {"review_notes": notes, "code_suspect": code_suspect, "test_suspect": test_suspect}

    def _earlier(state: EnvState, with_design: bool) -> list[dict]:
        """What a later gate can send a change request to: every requirement, and (after P2) every diagram."""
        model = ArtefactStore(state["project_root"]).load()
        out = [{"key": rid, "title": f"{rid} {r.name}", "phase": "P1"} for rid, r in model.requirements.items()]
        if with_design:
            out += [{"key": i["key"], "title": i["title"], "phase": "P2"}
                    for i in p2_items(model, state.get("design_generated") or [])]
        return out

    def _findings(model, generated: list[str]) -> list:
        """The consistency pass over the views generated so far, minus what the developer accepted (ADR 0017).
        Lean mode draws one main sequence, so "a use case / class / actor appears in no sequence" is the design, not
        a gap."""
        found = consistency_check(model, generated, accepted_keys(model))
        return [f for f in found if f.rule not in ("COV-UC", "COV-SEQ", "L5")] if lean else found

    def _blocking(model, generated: list[str]) -> list:
        """The findings that block approving the design: all of them, or none in lean mode (they inform)."""
        return [] if lean else _findings(model, generated)

    def _apply_full(state: EnvState, store: ArtefactStore, r, revise: bool) -> tuple[list, list[str]]:
        """Apply a one-call design view by view (each view sees the IDs the earlier ones got). On a patch error
        the model goes back to how it was and the error is returned."""
        log, before, results = deps.events(state["run_id"]), store.model_path.read_text(encoding="utf-8"), []
        for view in VIEWS:
            vr = deps.design.build_view(view, r.value, store.load(), r, revise)
            try:  # only the design as a whole must be consistent, not each step on the way (run 2026-12-05)
                applied = store.apply(vr.patch, strict=False)
            except PatchError as e:
                store.write_model(before)
                return [], [f"{VIEW_TITLES[view]}: {e}"]
            results.append((view, vr, applied))
        errors = [f.message for f in validate_model(store.load()) if f.severity == "error"]
        if errors:
            store.write_model(before)
            return [], errors[:8]
        for view, vr, _ in results:
            for w in vr.warnings:
                log.log(deps.design.name, "P2", f"{VIEW_TITLES[view]}: {w}", level="warning")
        return results, []

    def _design_in_one_call(state: EnvState, store: ArtefactStore, feedback: str) -> EnvState:
        """Lean mode: the first design in ONE call, every view at once; reviewed in one gate."""
        log = deps.events(state["run_id"])
        log.log(deps.design.name, "P2", "Designing the whole design in one call"
                + (" (with your feedback)" if feedback else ""), kind="phase_started")
        extra, problems = "", []
        for _ in range(1 + MAX_PATCH_REPAIRS):
            r = _with_retry(state, deps, "design", lambda: deps.design.design_all(
                store.load(), state["description"], "\n".join(x for x in (feedback, extra) if x)),
                agent=deps.design.name, phase="P2")
            results, problems = _apply_full(state, store, r, revise=False)
            if not problems:
                break
            log.log(deps.design.name, "P2", f"The design is not consistent: {problems[0]}", level="warning")
            extra = "Your previous answer could not be applied. Fix exactly these problems:\n- " + "\n- ".join(problems)
        else:
            return {"design_generated": [], "design_views": [], "design_restart": False, "design_problems": problems}
        tokens = r.prompt_tokens + r.completion_tokens
        views = [{"view": v, "title": VIEW_TITLES[v], "summary": vr.patch.summary, "warnings": vr.warnings,
                  "provenance": vr.patch.provenance, "tokens": tokens if i == 0 else 0}
                 for i, (v, vr, _) in enumerate(results)]
        log.log(deps.design.name, "P2", "Whole design: " + "; ".join(vr.patch.summary for _, vr, _ in results),
                tokens=tokens, cached=r.cached)
        return {"design_generated": list(VIEWS), "design_views": views, "design_problems": [], "phase": "P2",
                "design_restart": False}

    class _Changes:
        def __init__(self, changes: list):
            self.changes = changes

    def _statuses(model) -> dict[str, str]:
        return {eid: el.status for coll in ("actors", "use_cases", "concepts", "classes", "enums", "sequences",
                                            "state_machines", "components", "nodes", "artifacts")
                for eid, el in (getattr(model, coll, None) or {}).items() if hasattr(el, "status")}

    def _revise_design(state: EnvState, store: ArtefactStore, request: str, label: str):
        """Lean mode: a change to the design in ONE call over the whole design (IDs kept by name). The changed
        diagrams need review again. The agent's verdicts on listed findings are acted on (`_act_on_verdicts`)."""
        log, generated = deps.events(state["run_id"]), state.get("design_generated") or []
        approved_before = {eid for eid, st in _statuses(store.load()).items() if st == "approved"}
        log.log(deps.design.name, "P2", f"Updating the design: {request[:140]}", kind="item_changed")
        extra = ""
        for _ in range(1 + MAX_PATCH_REPAIRS):
            r = _with_retry(state, deps, "update the design", lambda: deps.design.design_all(
                store.load(), state["description"], request + extra), agent=deps.design.name, phase="P2")
            results, problems = _apply_full(state, store, r, revise=True)
            if not problems:
                break
            log.log(deps.design.name, "P2", f"The changed design is not consistent: {problems[0]}", level="warning")
            extra = ("\n\nYour previous answer could not be applied. Fix exactly these problems:\n- "
                     + "\n- ".join(problems))
        if problems:
            log.log("orchestrator", "P2", f"the change could not be applied: {problems[0]}", level="error")
            return None
        # only what changed in substance is reviewed again and reaches the code; reworded prose stays in the model
        changes = [c for _, _, applied in results for c in applied.changes if c.substantive]
        real = {c.id for c in changes}
        reworded = {c.id for _, _, applied in results for c in applied.changes if not c.substantive} - real
        if reworded & approved_before:  # an approval stands when only the wording changed
            store.set_status(sorted(reworded & approved_before), "approved")
        for view, _, applied in results:
            if any(c.substantive for c in applied.changes):
                ids = [x for i in _view_items(store, generated, view, applied) for x in i["ids"]]
                store.set_status(ids + [c.id for c in applied.changes if c.op == "add" and c.kind != "trace"], "draft")
        changed = [vr.patch.summary for _, vr, applied in results if any(c.substantive for c in applied.changes)]
        log.log(deps.design.name, "P2", f"{label}: " + ("; ".join(changed) or "nothing needed to change"),
                tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached)
        _act_on_verdicts(state, store, r.value.verdicts)
        return _Changes(changes)

    def _act_on_verdicts(state: EnvState, store: ArtefactStore, verdicts: list) -> None:
        """Whose fault a finding is decides where it goes: the design was fixed; a wrong or contradictory
        requirement becomes a requirement ticket for the developer (the DesignAgent never edits requirements);
        a wrong check is recorded as an accepted deviation with the agent's reason, visible in the review."""
        log = deps.events(state["run_id"])
        known = {f.key for f in consistency_check(store.load(), state.get("design_generated") or [])}
        for v in verdicts:
            # the finding's key, so a disputed finding stays accepted (rules.accepted_keys) until its elements change
            key = v.finding.strip("[] ") if v.finding.strip("[] ") in known else \
                next((k for k in known if k in v.finding), v.finding.strip("[] ")[:200])
            if v.fault == "requirement":
                cid = tickets.open_ticket(store, "requirement", f"{v.finding}\nThe DesignAgent: {v.reason}",
                                          source="design_agent")
                log.log(deps.design.name, "P2", f"{cid}: the requirement, not the design, is at fault — {v.reason[:200]}",
                        kind="ticket_opened")
            elif v.fault == "check":
                store.apply(ModelPatch(agent=deps.design.name, phase="P2", summary="finding disputed", ops=[ModelOp(
                    op="add", kind="accepted_deviation", id="$dev", reason=v.reason, fields={
                        "name": v.finding[:80], "finding": key, "refs": [], "description":
                        f"disputed by the DesignAgent: {v.reason}"})]))
                log.log(deps.design.name, "P2", f"Finding disputed: {v.finding[:120]} — {v.reason[:200]}",
                        level="warning", kind="conflict")

    def _marks(state: EnvState) -> dict:
        return tickets.active_marks(ArtefactStore(state["project_root"]), state.get("ticket"))

    def _ticket_card(state: EnvState) -> dict | None:
        """The ticket being worked on, for the banner above every review list (ADR 0016)."""
        t = ArtefactStore(state["project_root"]).load().changes.get(state.get("ticket") or "")
        if t is None or t.state not in tickets.OPEN_STATES:
            return None
        return {"id": t.id, "text": t.text, "fundamental": t.fundamental, "impact_summary": t.impact_summary,
                "marked": len(t.marks)}

    def _snapshot(state: EnvState, key: str) -> Path:
        """The model as it was before the last change to diagram `key` — what "revert" restores."""
        return Path(state["project_root"]) / ".env-run" / "before" / (key.replace(":", "_") + ".json")

    def _save_snapshot(state: EnvState, key: str, before: str) -> None:
        snap = _snapshot(state, key)
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(before, encoding="utf-8")
        snap.with_suffix(".state.json").write_text(json.dumps({  # what "revert" restores besides the model
            "ticket": state.get("ticket"), "ticket_stage": state.get("ticket_stage"),
            "code_suspect": state.get("code_suspect") or {}, "test_suspect": state.get("test_suspect") or {}}),
            encoding="utf-8")

    def _route_change(state: EnvState, request: str, origin: str) -> EnvState:
        """A change in the developer's own words, from any gate (ADR 0030). The ChangeAnalyst decides where it starts;
        the existing paths make it and the impact analysis finds what else it touches: a requirement change set
        (RequirementsAgent, reviewed in P1), a design change on one diagram or over the whole design (DesignAgent),
        a code change on one file (reviewed in P4), or a bug that is reproduced first. Every such change is a ticket,
        so it is recorded, closes with the deployment that contains it, and can be undone."""
        log, store, root = deps.events(state["run_id"]), ArtefactStore(state["project_root"]), Path(state["project_root"])
        model, phase = store.load(), state.get("phase") or "P1"
        diagrams = [(i["key"], i["title"]) for i in p2_items(model, state.get("design_generated") or [])]
        deployed = bool(state.get("deploy_commit"))
        log.log("developer", phase, f"Asked for a change: {request}", kind="change_request")
        res = _with_retry(state, deps, "analyse the change", lambda: deps.change.analyse(
            model, request, phase, diagrams, root, deployed, tools=ToolContext(root)),
            agent=deps.change.name, phase=phase)
        _log_tools(log, deps.change.name, phase, res)
        a = res.value
        level, target = a.level, (a.target or "").strip() or None
        if level == "bug" and not deployed:  # nothing deployed yet: a wrong behaviour is a code change
            level = "code"
        if level == "code" and not (deps.code and (root / CODE_DIR).exists()):
            level = "design" if diagrams else "requirements"
        if level == "design" and not (deps.design and diagrams):
            level = "requirements"
        if level == "design" and target not in {k for k, _ in diagrams} and not deps.deploy_mode:
            level = "requirements"  # a change over the whole design needs the design ticket path (full graph)
        log.log(deps.change.name, phase, f"The change starts at the {level}" + (f" ({target})" if target else "")
                + f": {a.reason}", tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached,
                kind="change_request")
        if level == "requirements":
            cid = tickets.open_ticket(store, "requirement", request, None, source="developer")
            return {"review_action": None, "ticket": cid, "ticket_answers": [], "ticket_origin": origin,
                    "back_to": "ticket_assess"}
        if level == "design":
            if target in {k for k, _ in diagrams}:  # one diagram: the change request on it, as before
                cid = tickets.open_ticket(store, "design", request, target, source="developer")
                tickets.set_state(store, cid, "fixing", f"change request on {target}")
                return {**change_request({**state, "ticket": cid, "review_action": {
                    "action": "change_earlier", "fields": {"target": target}, "feedback": request, "origin": origin}}),
                        "ticket": cid}
            cid = tickets.open_ticket(store, "design", request, None, source="developer")
            return {"review_action": None, "ticket": cid, "back_to": "design_ticket"}
        if level == "bug":
            cid = tickets.open_ticket(store, "bug", request, target, source="developer")
            return {"review_action": None, "ticket": cid, "back_to": "bug_reproduce"}
        cid = tickets.open_ticket(store, "code", request, target, source="developer")
        done = _work_code_ticket(state, store, cid, store.load().changes[cid], phase)
        if done is None:
            return {"review_action": None, "back_to": origin}
        return {**done, "back_to": "code_gate"}

    def _work_code_ticket(state: EnvState, store: ArtefactStore, cid: str, t, phase: str) -> EnvState | None:
        """A code ticket: change its file with the ticket as the request; the developer reviews it in P4. A ticket
        without a file changes the entry point (the glue the design does not model). None: nothing to change."""
        log, model, root = deps.events(state["run_id"]), store.load(), Path(state["project_root"]) / CODE_DIR
        rel = t.target or ""
        owner = {deps.code.adapter.module_of(model, eid): eid for eid in [*model.enums, *model.classes]}
        cid_cls = owner.get(rel)
        if cid_cls in model.classes and model.classes[cid_cls].operations:
            source, warnings, r = _with_retry(state, deps, f"change {rel}", lambda: deps.code.change_class(
                model, cid_cls, (root / rel).read_text(encoding="utf-8") if (root / rel).exists()
                else deps.code.adapter.scaffold(model)[rel], t.text), agent=deps.code.name, phase=phase)
            (root / rel).write_text(source, encoding="utf-8")
            changed = [rel]
        elif not rel or (root / rel).exists() or rel.startswith("app/"):
            out = CodeResult(files={})
            _with_retry(state, deps, f"change {rel or 'the entry point'}", lambda: deps.code.entrypoint(
                model, out, t.text, current=glue_files(root, set(deps.code.adapter.scaffold(model)))),
                agent=deps.code.name, phase=phase)
            for path, content in out.files.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(content, encoding="utf-8")
            changed = sorted(out.files) or [rel]
        else:
            log.log("orchestrator", phase, f"{cid}: no file {rel!r} to change", level="warning")
            return None
        tickets.set_state(store, cid, "fixing", f"{', '.join(changed)} changed with the ticket as the request")
        notes = dict(state.get("review_notes") or {})
        for f in changed:
            notes[f] = f"changed for {cid}: {t.text[:80]}"
        log.log(deps.code.name, phase, f"Working on {cid}: {', '.join(changed)} changed — review in P4",
                kind="ticket_status")
        approvals = {k: v for k, v in (state.get("code_approvals") or {}).items() if k not in changed}
        return {"review_action": None, "ticket": cid, "phase": "P4", "review_notes": notes,
                "code_approvals": approvals, "code_summary": _code_checks(state, dict(state.get("code_summary") or {}))}

    def change_request(state: EnvState) -> EnvState:
        """A change to an EARLIER phase, asked for from a later gate (ADR 0014, P7 path): change that one
        requirement or diagram, mark what depends on it suspect, and go back to the earliest phase that now
        needs review. Everything else keeps its approval."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        store = ArtefactStore(state["project_root"])
        fields = act.get("fields") or {}
        target, request = fields.get("target") or act.get("item"), (act.get("feedback") or "").strip()
        model, notes = store.load(), dict(state.get("review_notes") or {})
        origin = act.get("origin", "gate")
        if request and not target and deps.change is not None:  # "ask for a change": the system decides (ADR 0030)
            return _route_change(state, request, origin)
        if not request or not target:
            log.log("orchestrator", state.get("phase", ""), "A change request needs a target and a description",
                    level="warning")
            return {"review_action": None, "back_to": origin}
        log.log("developer", state.get("phase", ""), f"Change request for {target}: {request}", kind="change_request")
        if target in model.requirements:
            patch, warnings, res = _with_retry(state, deps, f"change {target}", lambda: agent.revise_one(
                model, state["description"], target, request))
            exclude, back, phase = {target}, "gate", "P1"
        else:
            item = next((i for i in p2_items(model, state.get("design_generated") or []) if i["key"] == target), None)
            if item is None or not deps.design:
                log.log("orchestrator", state.get("phase", ""), f"Unknown target {target!r}", level="warning")
                return {"review_action": None, "back_to": origin}
            scope = set(item["ids"]) if item["view"] in ("sequences", "states") else None
            r = _with_retry(state, deps, f"change {item['title']}", lambda: deps.design.revise(
                item["view"], model, state["description"], request, scope), agent=deps.design.name, phase="P2")
            patch, warnings, res = r.patch, r.warnings, r.llm
            exclude, back, phase = set(item["ids"]), "design", "P2"
        for w in warnings:
            log.log("orchestrator", phase, w, level="warning")
        before = store.model_path.read_text(encoding="utf-8")
        try:
            applied = store.apply(patch)
        except PatchError as e:
            log.log("orchestrator", phase, f"The change could not be applied: {e}", level="error")
            return {"review_action": None, "back_to": origin}
        store.set_status(sorted(exclude), "draft")
        notes[target] = f"change request: {request}"
        design_upd: dict = {}
        if target not in model.requirements and applied.changes:  # a diagram: requirements check + change set
            _save_snapshot(state, target, before)
            conflicts = dict(state.get("design_conflicts") or {})
            try:
                found, _ = check_against_requirements(deps.design, store.load(), item["view"], request, scope)
                if found:
                    conflicts[target] = found
            except LLMError as e:
                log.log(deps.design.name, "P2", f"Requirement check of {target} failed: {e}", level="warning")
            design_upd = {"design_conflicts": conflicts}
            if target not in conflicts:
                design_upd.update(_design_change_set({**state, "review_notes": notes, "design_conflicts": conflicts},
                                                     store, item["view"], request, applied.changes, item["title"]))
        log.log("orchestrator", phase, f"{target} changed ({len(applied.changes)} change(s)); going back to {phase}",
                tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached, kind="item_changed")
        if design_upd.get("ticket"):  # the change set re-checked every view: only code and tests can still be suspect
            notes = design_upd.pop("review_notes", notes)
            exclude = {x for i in p2_items(store.load(), state.get("design_generated") or []) for x in i["ids"]}
        upd = _propagate({**state, **design_upd, "review_notes": notes, "phase": phase}, store, _changed_ids(applied),
                         f"change request on {target}", exclude)
        upd.setdefault("review_notes", notes)
        if target in model.requirements:  # like an edit in P1: is it still compatible with the others?
            conflicts = _drop_conflicts(dict(state.get("conflicts") or {}), target)
            try:
                found, _ = agent.check(store.load(), target)
                if found:
                    conflicts[target] = [c.model_dump() for c in found]
            except LLMError as e:
                log.log(agent.name, "P1", f"Conflict check for {target} failed: {e}", level="warning")
            conflicts, rnotes, reconciled, _ = reconcile(state, deps, store, conflicts, upd["review_notes"], [target])
            upd.update(conflicts=conflicts, review_notes=rnotes, reconciled=reconciled)
        return {"review_notes": notes, **design_upd, **upd, "review_action": None, "back_to": back, "phase": phase,
                "outcome": ""}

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
        feedback, upd = state.get("design_feedback", ""), {}
        cid = state.get("ticket")
        if cid and state.get("ticket_stage") == "design" and store.load().changes[cid].fundamental:
            upd = _rebuild_views({**state, "design_generated": generated}, store)  # ADR 0016: redesign, IDs survive
            for view, applied in _repair({**state, **upd, "design_generated": generated}, store, cid):
                tickets.add_marks(store, cid, {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                                               for c in applied.changes if c.kind != "trace"})
            upd["ticket_stage"] = "review"
        suspects = [i for i in p2_items(store.load(), generated, {**(state.get("review_notes") or {}),
                                                                   **(upd.get("review_notes") or {})})
                    if i["status"] == "suspect"]
        if lean and suspects:  # one call re-checks every suspect diagram against what changed
            whys = sorted({(i.get("note") or "something it depends on changed").removeprefix("suspect: ")
                           for i in suspects})
            done = _revise_design({**state, **upd, "design_generated": generated}, store,
                                  "Something these diagrams depend on changed: " + "; ".join(whys) + ". Diagrams: "
                                  + ", ".join(i["title"] for i in suspects) + ". Change them only where they no "
                                  "longer fit; if they still fit, leave them as they are.", "re-check")
            notes = dict(upd.get("review_notes") or state.get("review_notes") or {})
            for i in suspects:
                store.set_status(i["ids"], "draft")  # the developer confirms it
                notes[i["key"]] = "re-checked: " + ("updated" if done and done.changes else "still fits")
            upd["review_notes"] = notes
            if done and done.changes:
                upd.update(_propagate({**state, **upd}, store, {c.id for c in done.changes if c.kind != "trace"},
                                      "re-check of the suspect diagrams", {x for i in suspects for x in i["ids"]}))
            suspects = []
        for i in suspects:  # ADR 0014: each suspect diagram is re-checked by the agent, as a delta
            why = (i.get("note") or "something it depends on changed").removeprefix("suspect: ")
            log.log(deps.design.name, "P2", f"Re-checking {i['title']}: {why}")
            scope = set(i["ids"]) if i["view"] in ("sequences", "states") else None
            r = _with_retry(state, deps, f"re-check {i['title']}", lambda: deps.design.revise(
                i["view"], store.load(), state["description"], f"Something this view depends on changed: {why}. "
                "Change it only where it no longer fits; if it still fits, return it unchanged.", scope),
                agent=deps.design.name, phase="P2")
            try:
                applied = store.apply(r.patch)
            except PatchError as e:
                log.log("orchestrator", "P2", f"{i['title']}: the update could not be applied: {e}", level="error")
                continue
            store.set_status(i["ids"], "draft")  # the developer confirms it
            notes = dict(upd.get("review_notes") or state.get("review_notes") or {})
            notes[i["key"]] = f"re-checked after {why}: " + ("updated" if applied.changes else "still fits")
            upd["review_notes"] = notes
            if applied.changes:  # only a real change travels further
                upd.update(_propagate({**state, **upd}, store, _changed_ids(applied), f"update of {i['title']}",
                                      set(i["ids"])))
            log.log(deps.design.name, "P2", r.patch.summary, tokens=r.llm.prompt_tokens + r.llm.completion_tokens,
                    cached=r.llm.cached)
        origin = state.get("design_origin")
        if cid and origin and state.get("ticket_stage") == "design":
            # the diagram change that went beyond the requirements now has its requirement: trace the change to it,
            # then keep the rest of the design consistent with it (ADR 0017)
            reqs = sorted(k for k, mk in store.load().changes[cid].marks.items()
                          if k in store.load().requirements and mk in ("new", "changed"))
            request = (f"{origin['request']}. This is now covered by {', '.join(reqs) or 'the changed requirements'}"
                       ": trace what was added for it to them.")
            applied = _revise_view({**state, **upd, "design_generated": generated}, store, origin["view"], request,
                                   cid)
            if applied is not None:
                tickets.add_marks(store, cid, {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                                               for c in applied.changes if c.kind != "trace"})
                upd.update(_design_change_set({**state, **upd, "design_generated": generated}, store, origin["view"],
                                              request, applied.changes, cid))
            upd["design_origin"] = None
        if cid and state.get("ticket_stage") in ("design", "review"):
            for view, applied in _repair({**state, **upd, "design_generated": generated}, store, cid):
                tickets.add_marks(store, cid, {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                                               for c in applied.changes if c.kind != "trace"})
        if lean and not generated:
            return {**upd, **_design_in_one_call(state, store, feedback)}
        for view in [v for v in VIEWS if v not in generated]:
            title = VIEW_TITLES[view]
            log.log(deps.design.name, "P2", f"Designing: {title}" + (" (with your feedback)" if feedback else ""), kind="phase_started")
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
        return {**upd, "design_generated": generated, "design_views": views, "design_problems": [], "phase": "P2",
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
        items = p2_items(model, generated, state.get("review_notes"), _marks(state), state.get("design_conflicts"),
                         _findings(model, generated))
        reply = interrupt({"gate": "P2", "phase": "P2", "views": gate_views(state),
                           "items": items,
                           # a diagram change not yet approved can be undone with everything it changed (ADR 0017)
                           "revertable": [i["key"] for i in items if i["status"] != "approved"
                                          and _snapshot(state, i["key"]).exists()],
                           "ticket": _ticket_card(state),
                           "upcoming": [VIEW_TITLES[v] for v in VIEWS if v not in generated],
                           "earlier": _earlier(state, False),
                           "conflicts": state.get("design_conflicts") or {},
                           "options": ["approve", "revise", "reject", "approve_item", "edit_item", "change_item",
                                       "change_earlier", "accept_conflict", "revert", "to_requirement",
                                       "accept_finding"]})
        action = reply.get("action")
        if action == "change_earlier":
            return {"review_action": {**reply, "origin": "design_gate"}, "outcome": ""}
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
        action, key, propagated = act.get("action"), act.get("item"), {}
        conflicts = dict(state.get("design_conflicts") or {})
        items = {i["key"]: i for i in p2_items(store.load(), generated, conflicts=conflicts,
                                               findings=_blocking(store.load(), generated))}
        item = items.get(key)
        if action == "approve" and lean:
            # findings inform: one fault-judged fix attempt per finding set, then everything is approved
            open_keys = sorted(f.key for f in _findings(store.load(), generated))
            if open_keys and open_keys != state.get("p2_autofixed"):
                log.log("orchestrator", "P2", f"{len(open_keys)} consistency finding(s): one attempt by the "
                        "DesignAgent, then the design is approved with what is left as notes", kind="activity")
                _repair(state, store, "approve")
            left = _findings(store.load(), generated)
            items = {i["key"]: i for i in p2_items(store.load(), generated, conflicts=conflicts)}
            for i in items.values():
                if i["status"] != "conflict":
                    store.set_status(i["ids"], "approved")
            log.log("developer", "P2", "Approved every diagram shown so far"
                    + (f" — {len(left)} finding(s) left as notes" if left else ""), kind="item_approved")
            for f in left:
                log.log("orchestrator", "P2", f"Note ({f.rule}): {f.message}", level="warning")
            propagated["p2_autofixed"] = open_keys
        elif action == "approve":
            open_keys = sorted(f["key"] for i in items.values() for f in i.get("findings") or [])
            if open_keys and open_keys != state.get("p2_autofixed"):
                # Live run 2026-12-02: "approve" with an open finding silently approved nothing, again and again.
                # The agent that owns the view where the finding is fixed gets one try first (once per finding set).
                log.log("orchestrator", "P2", f"{len(open_keys)} consistency finding(s) block approval — asking the "
                        "DesignAgent to fix them first", kind="activity")
                _repair(state, store, "approve")
                items = {i["key"]: i for i in p2_items(store.load(), generated, conflicts=conflicts,
                                                       findings=_findings(store.load(), generated))}
            for i in items.values():
                if i["status"] not in ("conflict", "finding"):  # decided first (ADR 0016 §5, ADR 0017)
                    store.set_status(i["ids"], "approved")
            blocked = [i["title"] for i in items.values() if i["status"] in ("conflict", "finding")]
            if blocked:
                log.log("orchestrator", "P2", "Approved the other diagrams; still blocked: " + ", ".join(blocked)
                        + " — fix the finding, accept it with a note, or decide the conflict", level="warning")
            else:
                log.log("developer", "P2", "Approved every diagram shown so far", kind="item_approved")
            propagated["p2_autofixed"] = open_keys
        elif item is None:
            log.log("orchestrator", "P2", f"Unknown diagram {key!r}", level="warning")
        elif action == "approve_item" and item["status"] == "conflict":
            log.log("orchestrator", "P2", f"{item['title']} contradicts or goes beyond a requirement — decide first",
                    level="warning")
        elif action == "approve_item" and item["status"] == "finding":
            log.log("orchestrator", "P2", f"{item['title']} has open consistency findings — fix or accept them first",
                    level="warning")
        elif action == "accept_finding":
            fields = act.get("fields") or {}
            fkey, note = fields.get("finding", ""), (act.get("feedback") or fields.get("note") or "").strip()
            f = next((x for x in item.get("findings", []) if x["key"] == fkey), None)
            if f is None or not note:
                log.log("orchestrator", "P2", "Accepting a finding needs the finding and a note", level="warning")
            else:
                refs = [i for i in fkey.split(":", 1)[1].split("+") if i in store.load().model_dump()["requirements"]
                        or any(i in getattr(store.load(), c) for c in ("classes", "use_cases", "actors", "components",
                                                                         "state_machines", "enums", "rules"))]
                store.apply(ModelPatch(agent="developer", phase="P2", summary=f"accept {fkey}", ops=[ModelOp(
                    op="add", kind="accepted_deviation", id="$dev", reason=note, fields={
                        "name": f["message"][:80], "finding": fkey, "refs": refs, "description": note})]))
                notes[key] = f"accepted: {f['message']} — {note}"
                log.log("developer", "P2", f"Accepted {fkey}: {note}", kind="conflict")
        elif action == "approve_item":
            store.set_status(item["ids"], "approved")
            log.log("developer", "P2", f"Approved {item['title']}", kind="item_approved")
        elif action == "accept_conflict" and key in conflicts:
            conflicts.pop(key)
            notes[key] = "kept although it goes beyond / against a requirement (developer)"
            log.log("developer", "P2", f"Kept {item['title']} despite the conflict", kind="conflict")
        elif action == "revert" and (key in conflicts or (_snapshot(state, key).exists()
                                                          and item["status"] != "approved")):
            # the diagram change AND its design change set (ADR 0017): the model, the ticket it opened and the
            # suspects it left go back to how they were before the change
            before, was_conflict = _snapshot(state, key), key in conflicts
            if before.exists():
                store.write_model(before.read_text(encoding="utf-8"))
                saved = before.with_suffix(".state.json")
                if saved.exists():
                    propagated = json.loads(saved.read_text(encoding="utf-8"))
                    before.with_suffix(".state.json").unlink()
                before.unlink()
            conflicts.pop(key, None)
            for k in [k for k, n in notes.items() if " · updated for: " in n]:
                notes.pop(k)  # the other views of the change set are back too
            notes[key] = "the change was reverted" + (" (it contradicted / went beyond a requirement)"
                                                      if was_conflict else ", with its design change set")
            log.log("developer", "P2", f"Reverted the change to {item['title']}"
                    + ("" if was_conflict else " and its design change set"), kind="item_changed")
        elif action == "to_requirement" and key in conflicts:
            # (a) the diagram change is really a requirement change: assess it like a requirement ticket
            cs = conflicts.pop(key)
            reasons = "; ".join(f"{c['kind']} {c['requirement'] or 'the requirements'}: {c['reason']}" for c in cs)
            cid = tickets.open_ticket(store, "requirement", f"{cs[0]['request']}\n(from a change to {item['title']}: "
                                      f"{reasons})", source="developer")
            notes[key] = f"turned into requirement change {cid}"
            log.log("developer", "P2", f"{item['title']}: the change becomes requirement change {cid}",
                    kind="ticket_opened")
            return {"review_notes": notes, "review_action": None, "design_conflicts": conflicts, "ticket": cid,
                    "ticket_answers": [], "design_next": "ticket_assess", "ticket_origin": "design_gate",
                    "design_origin": {"key": key, "view": item["view"], "request": cs[0]["request"]}}
        elif action in ("change_item", "edit_item"):
            if action == "edit_item":
                source = ((act.get("fields") or {}).get("source") or "").strip()
                request = ("The developer edited the PlantUML source of the diagram. Make the model match this "
                           "source exactly:\n" + source)
                how = "PlantUML source edited by the developer"
            else:
                request = (act.get("feedback") or "").strip() or "Improve this diagram."
                how = f"changed as asked: {request}"
            if lean:  # one call over the whole design; the developer reviews what changed
                before = store.model_path.read_text(encoding="utf-8")
                done = _revise_design({**state, "review_notes": notes}, store,
                                      f"{request}\n(asked on the diagram {item['title']})", item["title"])
                if done is None:
                    notes[key] = "the change could not be applied"
                    return {"review_notes": notes, "review_action": None, "design_next": "gate"}
                notes[key] = how if done.changes else "re-checked: nothing needed to change"
                if done.changes:
                    _save_snapshot(state, key, before)
                    propagated = {**propagated, **_propagate({**state, **propagated, "review_notes": notes}, store,
                                                             {c.id for c in done.changes if c.kind != "trace"},
                                                             f"change to {item['title']}",
                                                             {x for i in items.values() for x in i["ids"]})}
                    notes = propagated.get("review_notes", notes)
                model = store.load()
                return {**propagated, "review_notes": notes, "review_action": None, "design_conflicts": conflicts,
                        "design_next": "gate", "outcome": ""}
            scope = set(item["ids"]) if item["view"] in ("sequences", "states") else None
            log.log(deps.design.name, "P2", f"Revising {item['title']}: {request[:120]}", kind="item_changed")
            r = _with_retry(state, deps, f"revise {item['title']}", lambda: deps.design.revise(
                item["view"], store.load(), state["description"], request, scope), agent=deps.design.name, phase="P2")
            for w in r.warnings:
                log.log(deps.design.name, "P2", f"{item['title']}: {w}", level="warning")
            before = store.model_path.read_text(encoding="utf-8")
            try:
                applied = store.apply(r.patch)
            except PatchError as e:
                notes[key] = f"the change could not be applied: {e}"
                log.log("orchestrator", "P2", notes[key], level="error")
                return {"review_notes": notes, "review_action": None, "design_next": "gate"}
            store.set_status(item["ids"], "draft")  # the developer looks at it again
            notes[key] = how if applied.changes else "re-checked: nothing needed to change"
            if applied.changes:  # ADR 0016 §5: does the change still fit the approved requirements?
                _save_snapshot(state, key, before)
                try:
                    found, cr = check_against_requirements(deps.design, store.load(), item["view"], request, scope)
                    conflicts.pop(key, None)
                    if found:
                        conflicts[key] = found
                        log.log(deps.design.name, "P2", f"{item['title']}: " + "; ".join(
                            f"{c['kind']} {c['requirement'] or 'the requirements'} — {c['reason']}" for c in found),
                            level="warning", kind="conflict", tokens=cr.prompt_tokens + cr.completion_tokens)
                except LLMError as e:
                    log.log(deps.design.name, "P2", f"Requirement check of {item['title']} failed: {e}", level="warning")
                if key not in conflicts:  # it fits the requirements: now keep the whole design consistent (ADR 0017)
                    cs = _design_change_set({**state, "review_notes": notes, "design_conflicts": conflicts}, store,
                                            item["view"], request, applied.changes, item["title"])
                    conflicts = cs.pop("design_conflicts", conflicts)
                    notes = cs.pop("review_notes", notes)
                    propagated = {**propagated, **cs}
            if applied.changes:
                assessed = key not in conflicts  # the design change set re-checked every view already (ADR 0017)
                exclude = {x for i in items.values() for x in i["ids"]} if assessed else set(item["ids"])
                propagated = {**propagated, **_propagate({**state, **propagated, "review_notes": notes}, store,
                                                         _changed_ids(applied), f"change to {item['title']}",
                                                         exclude)}
                notes = propagated.get("review_notes", notes)
            log.log(deps.design.name, "P2", r.patch.summary, tokens=r.llm.prompt_tokens + r.llm.completion_tokens,
                    cached=r.llm.cached)
        else:
            log.log("orchestrator", "P2", f"Cannot {action} {key}", level="warning")
        model = store.load()
        done = complete(p2_items(model, generated, conflicts=conflicts, findings=_blocking(model, generated)))
        nxt = "gate" if not done else "design" if any(v not in generated for v in VIEWS) else "commit"
        return {**propagated, "review_notes": notes, "review_action": None, "design_conflicts": conflicts,
                "design_next": nxt, "outcome": "approved" if nxt == "commit" else ""}

    def commit_p2(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        m = store.load()
        ids = [eid for coll in ("actors", "use_cases", "concepts", "domain_assocs", "classes", "associations", "enums",
                                "state_machines", "sequences", "components", "nodes", "artifacts", "comm_paths")
               for eid in getattr(m, coll)]
        sha = _commit(state, store, "P2", ids, "design")
        log = deps.events(state["run_id"])
        log.log("orchestrator", "P2", f"Design approved and committed ({sha[:7]}): {len(ids)} element(s)", kind="phase_approved")
        upd: dict = {}
        cid = state.get("ticket")
        if cid and not state.get("design_commit") and not state.get("p3_ticket"):
            # a change set inside the first design (e.g. a P2 finding fixed): done once P2 is approved. Left open,
            # the rest of the first build ran as a later change: no P3 critique, P4 reviewing only marked files.
            if cid in m.changes:
                tickets.set_state(store, cid, "closed", "applied in the first design and approved in P2")
            log.log("orchestrator", "P2", f"{cid} closed: part of the first design", kind="phase_approved")
            upd = {"ticket": None, "ticket_stage": "", "code_suspect": {}, "test_suspect": {}}
        return {**upd, "design_commit": sha, "phase": "P3", "design_feedback": "", "review_notes": {}}

    # ------------------------------------------------------------------ P4 code
    def code(state: EnvState) -> EnvState:
        """Skeleton from the design + bodies per class + entry point, then compile/import/drift checks.
        Starts from the last approval: an uncommitted earlier attempt is discarded."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        feedback = state.get("code_feedback", "")
        if state.get("code_summary") and not feedback:  # code exists: keep it, update what the change touched
            store.reset(("model",))
            return _code_update(state, store, store.load())
        store.reset(("model", CODE_DIR))
        model = store.load()
        log.log(deps.code.name, "P4", f"Generating the skeleton of {len(model.classes)} class(es) from the design"
                + (" (with your feedback)" if feedback else ""), kind="phase_started")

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
                   "entry": _entry(e) if e else None}
        return {"phase": "P4", "code_summary": _code_checks(state, summary), "code_approvals": {},
                "code_suspect": {}, "review_notes": {}}

    def _regenerate(state: EnvState, model, eid: str, rel: str, root: Path, skeleton: str, why: str):
        """A class the design changed. Its current code is the starting point (ADR 0028): repairs live only in the
        code — constructors that build collaborators, helpers, fixed bodies — and regenerating from the bare skeleton
        threw them away (live run 2026-12-05: CR-001 brought back the missing constructors the RepairAgent had
        added). If the result lacks an operation of the changed design, the skeleton is filled instead, with the
        old code as the behaviour to keep."""
        current = (root / rel).read_text(encoding="utf-8") if (root / rel).exists() else ""
        ops = [o.id for o in model.classes[eid].operations]
        if current:
            source, warnings, r = _with_retry(state, deps, f"regenerate {rel}", lambda: deps.code.change_class(
                model, eid, current, f"The design of this class changed: {why}. Bring the code in line with the "
                "changed design (operations, signatures, attributes). Keep what the code already does beyond the "
                "design — constructors that build their collaborators, helper methods, fixes from earlier repairs."),
                agent=deps.code.name, phase="P4")
            if all(f"# trace: {op}" in source for op in ops):
                return source, warnings, r
        keep = (f"Keep the behaviour of the earlier version where the design did not change (its constructor, "
                f"helpers and fixes):\n```python\n{current[-12000:]}\n```") if current else ""
        return _with_retry(state, deps, f"regenerate {rel}", lambda: deps.code.fill_class(
            model, eid, skeleton, keep), agent=deps.code.name, phase="P4")

    def _code_update(state: EnvState, store: ArtefactStore, model) -> EnvState:
        """A pass after a change (ADR 0014): regenerate only suspect and new modules from the changed design,
        drop modules of removed elements; every other file keeps its approval."""
        log, root, adapter = deps.events(state["run_id"]), Path(state["project_root"]) / CODE_DIR, deps.code.adapter
        scaffold = adapter.scaffold(model)
        owner = {adapter.module_of(model, eid): eid for eid in [*model.enums, *model.classes]}
        suspect, notes = dict(state.get("code_suspect") or {}), dict(state.get("review_notes") or {})
        approvals, summary = dict(state.get("code_approvals") or {}), dict(state.get("code_summary") or {})
        for rel in project_files(root):  # modules of design elements that no longer exist
            first = (root / rel).read_text(encoding="utf-8", errors="replace")[:400]
            if rel.endswith(".py") and rel not in scaffold and "# trace: " in first and \
                    any(f"# trace: {pre}-" in first for pre in ("CLS", "ENM")):
                (root / rel).unlink()
                approvals.pop(rel, None)
                suspect.pop(rel, None)
                log.log("orchestrator", "P4", f"Removed {rel}: its design element is gone")
        redo = sorted({r for r in suspect if r in scaffold} | {r for r in scaffold if not (root / r).exists()})
        tokens = 0
        for rel in redo:
            eid, why = owner.get(rel), suspect.get(rel, "new in the design").removeprefix("suspect: ")
            c = model.classes.get(eid)
            if c is not None and c.operations and c.stereotype != "interface":
                log.log(deps.code.name, "P4", f"Regenerating {rel}: {why}")
                source, warnings, r = _regenerate(state, model, eid, rel, root, scaffold[rel], why)
                tokens += r.prompt_tokens + r.completion_tokens
                for w in warnings:
                    log.log(deps.code.name, "P4", w, level="warning")
            else:  # no operations: the skeleton is the code — plus the methods a repair added (ADR 0028)
                source = scaffold[rel]
                if (root / rel).exists():
                    source = carry_methods((root / rel).read_text(encoding="utf-8"), source)
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(source, encoding="utf-8")
            notes[rel], _ = f"regenerated: {why}", suspect.pop(rel, None)
            tickets.add_marks(store, state.get("ticket"), {f"{CODE_DIR}/{rel}": "changed" if rel in approvals else "new"})
            approvals.pop(rel, None)  # regenerated for a change: reviewed again, even if the text came out the same
        glue = sorted(r for r in suspect if r not in scaffold and (root / r).exists())
        if glue:  # the entry point uses what changed: regenerate the glue from the changed design
            why = "; ".join(suspect[r].removeprefix("suspect: ") for r in glue)
            out = CodeResult(files={})
            r = _with_retry(state, deps, "regenerate the entry point", lambda: deps.code.entrypoint(
                model, out, f"The design changed ({why}). Call the operations where the design now has them.",
                current=glue_files(root, set(scaffold))), agent=deps.code.name, phase="P4")
            tokens += r.prompt_tokens + r.completion_tokens
            for rel, content in out.files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(content, encoding="utf-8")
                notes[rel], _ = f"regenerated: {why}"[:200], suspect.pop(rel, None)
                approvals.pop(rel, None)
                tickets.add_marks(store, state.get("ticket"), {f"{CODE_DIR}/{rel}": "changed"})
            for rel in glue:
                suspect.pop(rel, None)
            if out.entry:
                summary["entry"] = _entry(out.entry)
            redo = [*redo, *glue]
        log.log("orchestrator", "P4", f"Updated {len(redo)} file(s) after the change; the others keep their approval")
        summary["tokens"] = summary.get("tokens", 0) + tokens
        return {"phase": "P4", "code_summary": _code_checks(state, summary), "code_approvals": approvals,
                "code_suspect": suspect, "review_notes": notes}

    def _code_checks(state: EnvState, summary: dict) -> dict:
        """Import check, drift and stubs of the code as it is now; drift per file for the review items."""
        log, model = deps.events(state["run_id"]), ArtefactStore(state["project_root"]).load()
        root, adapter = Path(state["project_root"]) / CODE_DIR, deps.code.adapter
        finished = finish_code(root) if root.exists() else []
        if finished:  # every change of the code passes here: one clock, `python -m app` works
            log.log("orchestrator", "P4", f"Fixed parts of every app (app/clock.py, app/__main__.py): "
                    f"{', '.join(finished)}")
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
                           "items": p4_items(model, root, state.get("code_approvals") or {},
                                             state.get("review_notes"), state.get("code_suspect"), _marks(state)),
                           "ticket": _ticket_card(state),
                           "earlier": _earlier(state, True),
                           "options": ["approve", "revise", "reject", "approve_item", "edit_item", "change_item",
                                       "change_earlier"]})
        action = reply.get("action")
        if action == "change_earlier":
            return {"review_action": {**reply, "origin": "code_gate"}, "outcome": ""}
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
        approvals, notes = dict(state.get("code_approvals") or {}), dict(state.get("review_notes") or {})
        suspect = dict(state.get("code_suspect") or {})
        action, key = act.get("action"), act.get("item")
        items = {i["key"]: i for i in p4_items(model, root, approvals, notes, suspect)}
        item, summary = items.get(key), dict(state.get("code_summary") or {})
        if action == "approve":
            for rel in items:
                approvals[rel] = file_hash(root / rel)
                suspect.pop(rel, None)
            log.log("developer", "P4", "Approved every file", kind="item_approved")
        elif item is None:
            log.log("orchestrator", "P4", f"Unknown file {key!r}", level="warning")
        elif action == "approve_item":
            approvals[key] = file_hash(root / key)
            suspect.pop(key, None)
            log.log("developer", "P4", f"Approved {key}", kind="item_approved")
        elif action == "edit_item":
            (root / key).write_text((act.get("fields") or {}).get("content", "").replace("\r\n", "\n"), encoding="utf-8")
            notes[key] = "edited by the developer"
            log.log("developer", "P4", f"Edited {key}", kind="item_changed")
            summary = _code_checks(state, summary)
        elif action == "change_item":
            feedback = (act.get("feedback") or "").strip() or "Improve this file."
            log.log(deps.code.name, "P4", f"Changing {key}: {feedback}", kind="item_changed")
            if item["element"] in model.classes:
                current = (root / key).read_text(encoding="utf-8") if (root / key).exists() else \
                    deps.code.adapter.scaffold(model)[key]
                source, warnings, r = _with_retry(state, deps, f"change {key}", lambda: deps.code.change_class(
                    model, item["element"], current, feedback), agent=deps.code.name, phase="P4")
                (root / key).write_text(source, encoding="utf-8")
            elif item["group"] == "Entry point" or key == "requirements.txt":
                out = CodeResult(files={})
                r = _with_retry(state, deps, f"change {key}", lambda: deps.code.entrypoint(
                    model, out, feedback, current=glue_files(root, set(deps.code.adapter.scaffold(model)))),
                    agent=deps.code.name, phase="P4")
                for rel, content in out.files.items():
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).write_text(content, encoding="utf-8")
                warnings, e = out.warnings, out.entry
                summary["entry"] = _entry(e)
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
        return {"code_approvals": approvals, "review_notes": notes, "code_suspect": suspect, "review_action": None,
                "code_summary": summary, "outcome": "approved" if done else ""}

    def commit_p4(state: EnvState) -> EnvState:
        sha = _commit(state, ArtefactStore(state["project_root"]), "P4", [], "code")
        deps.events(state["run_id"]).log("orchestrator", "P4", f"Code approved and committed ({sha[:7]})", kind="phase_approved")
        return {"code_commit": sha, "phase": "P5", "code_feedback": "", "review_notes": {}}

    def tests(state: EnvState) -> EnvState:
        """Plan from requirements and design → TestAgent (interface only) → pytest → status per requirement."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        feedback = state.get("test_feedback", "")
        if state.get("test_summary") and not feedback:  # tests exist: keep them, update what the change touched
            store.reset(("model",))
            return _start_test_repair(_tests_update(state, store))
        store.reset(("model", TEST_DIR))
        model = store.load()
        plan = project_test_plan(model, state["project_root"])
        log.log(deps.tests.name, "P5", f"Test plan from requirements and design: {plan.summary()}"
                + (" (with your feedback)" if feedback else ""), kind="phase_started")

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
        return _start_test_repair({"phase": "P5", "test_summary": _run_tests(state, summary), "test_approvals": {},
                                   "test_suspect": {}, "review_notes": {}})

    def _start_test_repair(result: EnvState) -> EnvState:
        """After a test run in P5: failing tests are repaired on their own before the gate (ADR 0026)."""
        summary = result["test_summary"]
        summary["repair"] = {"rounds": 0, "max": test_repair_cap, "stopped": None, "entries": []}
        go = bool(summary.get("failures")) and (deps.failure is not None or deps.repair is not None)
        return {**result, "test_next": "tests_repair" if go else "test_gate"}

    def tests_repair(state: EnvState) -> EnvState:
        """One automatic repair round in P5, then all tests run again; loops until they pass or a stopping
        condition holds (ADR 0026), then the test gate shows what was tried for each failure that is left."""
        log, summary = deps.events(state["run_id"]), dict(state.get("test_summary") or {})
        rep = dict(summary.get("repair") or {})
        entries = list(rep.get("entries") or [])
        root, before = Path(state["project_root"]), failing(summary.get("failures"))
        if rollback_interrupted(root):
            log.log("orchestrator", "P5", "An interrupted repair round was rolled back: its changes were never "
                    "checked", level="warning", kind="repair_round")
            summary = _run_tests(state, summary)
            before = failing(summary.get("failures"))
        save_before_repair(root)
        entry, updates = _repair_round(state, "P5", summary.get("failures") or [], entries,
                                       [*(rep.get("earlier") or []), *entries])
        entries.append(entry)
        summary["repair"] = {**rep, "rounds": len(entries), "max": test_repair_cap, "entries": entries}
        summary = _run_tests(state, summary)
        left = summary.get("failures") or []
        # keep what helped, put back what hurt (a RepairAgent round ran the tests itself: judged as a whole)
        if left and entry.get("changed") and not entry.get("agent"):
            _, reverted = salvage_repair(root, lambda: [0, sum(c.outcome in ("failed", "error")
                                                                for c in run_tests(root).cases)], entry.get("together"))
            if reverted:
                entry["reverted"] = reverted
                entry["broke"] = broken_by(root, reverted)
                updates = _forget_reverted(state, updates, entry, reverted)
                log.log("orchestrator", "P5", f"Round {entry['round']}: kept the changes that helped, put back "
                        + ", ".join(reverted), kind="repair_round", round=entry["round"])
                summary = _run_tests(state, summary)
                left = summary.get("failures") or []
        if failing(left) > before:  # a round never makes things worse (live run 2026-12-02: 105 → 61 passing)
            undo_repair(root)
            entry["stopped"] = (f"round {entry['round']} made it worse ({before} → {failing(left)} failing tests) — "
                                "its changes were undone")
            entry["changed"], updates = [], {}
            log.log("orchestrator", "P5", entry["stopped"], level="warning", kind="repair_round", round=entry["round"])
            summary = _run_tests(state, summary)
            left = summary.get("failures") or []
        close_round(root)
        stop = repair_stop(left, entries, test_repair_cap)
        summary["repair"]["stopped"] = stop
        if not left:
            log.log("orchestrator", "P5", f"Every generated test passes after {len(entries)} repair round(s)",
                    kind="repair_round", round=len(entries))
        elif stop:
            log.log("orchestrator", "P5", f"Automatic repair stopped: {stop} — {sum(g['count'] for g in left)} "
                    "failure(s) left for the developer", level="warning", kind="repair_round", stopped=stop)
        return {**updates, "test_summary": summary, "test_next": "tests_repair" if left and not stop else "test_gate"}

    def _rewrite_tests(state: EnvState, store: ArtefactStore, rid: str, feedback: str = ""):
        """Replace the tests of ONE requirement: new TST elements and module; the others keep theirs."""
        log, model = deps.events(state["run_id"]), store.load()
        plan = {k: v for k, v in project_test_plan(model, state["project_root"]).items() if k == rid}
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
        module = Path(state["project_root"]) / TEST_DIR / requirement_module(rid)
        files = write_test_files(build, applied.resolved, store.load())
        content = next((c for rel, c in files.items() if rel.endswith(requirement_module(rid))), None)
        if content is None:
            module.unlink(missing_ok=True)  # nothing left to test for this requirement
        else:
            module.parent.mkdir(parents=True, exist_ok=True)
            module.write_text(content, encoding="utf-8")
        return build

    def _tests_update(state: EnvState, store: ArtefactStore) -> EnvState:
        """A pass after a change (ADR 0014): rewrite the tests of suspect requirements and of new ones, drop
        modules of removed requirements, then run everything — the code may have changed too."""
        log, model, root = deps.events(state["run_id"]), store.load(), Path(state["project_root"]) / TEST_DIR
        suspect, notes = dict(state.get("test_suspect") or {}), dict(state.get("review_notes") or {})
        approvals, summary = dict(state.get("test_approvals") or {}), dict(state.get("test_summary") or {})
        modules = {requirement_module(rid): rid for rid in model.requirements}
        for rel in project_files(root):
            if rel.startswith("test_req_") and rel not in modules:
                (root / rel).unlink()
                approvals.pop(rel, None)
                suspect.pop(rel, None)
        plan = project_test_plan(model, state["project_root"])
        redo = sorted({r for r in suspect if r in modules} |
                      {m for m, rid in modules.items() if rid in plan and not (root / m).exists()})
        for rel in redo:
            why = suspect.get(rel, "new requirement").removeprefix("suspect: ")
            log.log(deps.tests.name, "P5", f"Rewriting the tests of {modules[rel]}: {why}", kind="item_changed")
            build = _rewrite_tests(state, store, modules[rel])
            summary["tokens"] = summary.get("tokens", 0) + build.tokens
            notes[rel], _ = f"rewritten: {why}", suspect.pop(rel, None)
            tickets.add_marks(store, state.get("ticket"), {f"{TEST_DIR}/{rel}": "changed"})
            approvals.pop(rel, None)
        return {"phase": "P5", "test_summary": _run_tests(state, summary), "test_approvals": approvals,
                "test_suspect": suspect, "review_notes": notes}

    def _run_tests(state: EnvState, summary: dict) -> dict:
        """Run every generated test and map the results to requirements (TST → REQ)."""
        log, model, root = deps.events(state["run_id"]), ArtefactStore(state["project_root"]).load(), Path(state["project_root"])
        n = sum(1 for _ in model.tests)
        log.log("orchestrator", "P5", f"Running {n} test(s) with pytest (separate process, no secrets)")
        run = run_tests(root)
        status = req_status(model, run)
        by_tst = {c.tst: c for c in run.cases if c.tst}
        aside = set_aside(root)
        rows = []
        for rid, r in model.requirements.items():
            tests = [{"id": tid, "name": t.name, "oracle": t.oracle_quote,
                      "outcome": "set aside" if tid in aside else by_tst[tid].outcome if tid in by_tst else "not run",
                      "message": by_tst[tid].message if tid in by_tst else "",
                      **({"proposal": aside[tid]} if tid in aside else {})}
                     for tid, t in model.tests.items() if rid in t.verifies]
            tried = [{**g, "round": e["round"]} for e in (summary.get("repair") or {}).get("entries", [])
                     for g in e["groups"] if g.get("rid") == rid]
            rows.append({"id": rid, "name": r.name, "status": status[rid], "tests": tests,
                         "module": requirement_module(rid), **({"repair": tried} if tried else {})})
        c = run.counts
        log.log("orchestrator", "P5", f"{c.get('passed', 0)} passed · {c.get('failed', 0)} failed · "
                f"{c.get('error', 0)} error(s) · requirements: " + ", ".join(
                    f"{k} {v}" for v, k in sorted({v: list(status.values()).count(v) for v in set(status.values())}.items())),
                level="info" if run.returncode == 0 else "warning")
        broken = next((x.message for x in run.cases if x.tst is None and x.outcome == "error"), None)
        ran = sum(1 for x in run.cases if x.tst)
        blocked = ("pytest could not collect or run the tests — fix the failing module first:\n" + broken[-1500:]
                   if broken else "no generated test ran" if n and not ran else None)
        if blocked:  # never approvable: a run that did not happen is not a result (Number Guess run)
            log.log("orchestrator", "P5", blocked.splitlines()[0], level="error", kind="check_failed")
        passing = {r["id"]: r["module"] for r in rows if r["status"] == "pass"}
        if passing and deps.seeded_faults and not blocked:
            # green tests alone proved nothing in the Number Guess run: do they catch a bug in their own code?
            log.log("orchestrator", "P5", f"Checking test strength: seeding up to {deps.seeded_faults} fault(s) into "
                    f"the code of each of {len(passing)} passing requirement(s)")
            strength = check_strength(root, model, passing, deps.seeded_faults)
            for r in rows:
                if r["id"] in strength:
                    r["strength"] = strength[r["id"]]
            caught, total = (sum(s[k] for s in strength.values()) for k in ("caught", "total"))
            weak = [rid for rid, s in strength.items() if s["caught"] < s["total"]]
            log.log("orchestrator", "P5", f"Test strength: {caught} of {total} seeded fault(s) caught" +
                    (f"; faults survived in {', '.join(weak)}" if weak else ""), level="warning" if weak else "info")
        return {**summary, "rows": rows, "counts": c, "output": run.output[-4000:], "timed_out": run.timed_out,
                "set_aside": sorted(aside),
                "tests": n, "blocked": blocked, "failures": failure_groups(model, run.cases)}

    def test_gate(state: EnvState) -> EnvState:
        """P5 review gate: one item per requirement's test module. Pure interrupt node."""
        model, root = ArtefactStore(state["project_root"]).load(), Path(state["project_root"]) / TEST_DIR
        names = {requirement_module(rid): rid for rid in model.requirements}
        summary = state.get("test_summary") or {}
        waiting = sorted(set_aside(Path(state["project_root"])))  # proposals to drop a test (ADR 0028)
        red = bool(summary.get("failures")) or bool(summary.get("blocked")) or bool(waiting)
        can_repair = bool(summary.get("failures")) and not summary.get("blocked") and (
            deps.failure is not None or deps.repair is not None)
        # a failing test is never approved (ADR 0026, amended 2026-12-03): the code is fixed, the test is fixed,
        # or the test is removed with a reason — or the design changes ("change_earlier")
        reply = interrupt({"gate": "P5", "phase": "P5", **state.get("test_summary", {}),
                           "items": p5_items(root, state.get("test_approvals") or {}, state.get("review_notes"),
                                             state.get("test_suspect"), names, _marks(state))
                           + _p5_code_items(state, model, state.get("code_approvals") or {}),
                           "ticket": _ticket_card(state),
                           "earlier": _earlier(state, True),
                           "options": [*([] if red else ["approve"]), "revise", "reject", "approve_item", "edit_item",
                                       "change_item", "change_earlier", *(["drop_test"] if summary.get("failures") else []),
                                       *(["drop_set_aside", "keep_test"] if waiting else []),
                                       *(["repair"] if can_repair else [])]})
        action = reply.get("action")
        if action == "change_earlier":
            return {"review_action": {**reply, "origin": "test_gate"}, "outcome": ""}
        if action == "repair" and can_repair:  # repair again: one more bounded series (ADR 0026), here in P5 only
            summary = dict(state.get("test_summary") or {})
            rep = dict(summary.get("repair") or {})
            summary["repair"] = {**rep, "rounds": 0, "stopped": None, "entries": [],
                                 "earlier": [*(rep.get("earlier") or []), *(rep.get("entries") or [])]}
            return {"test_summary": summary, "outcome": "repair", "review_action": None}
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
        approvals, notes = dict(state.get("test_approvals") or {}), dict(state.get("review_notes") or {})
        suspect, summary = dict(state.get("test_suspect") or {}), dict(state.get("test_summary") or {})
        code_approvals = dict(state.get("code_approvals") or {})
        action, key = act.get("action"), act.get("item")

        def all_items():
            return p5_items(root, approvals, notes, suspect, names) + _p5_code_items(state, model, code_approvals)

        items = {i["key"]: i for i in all_items()}
        item = items.get(key)

        def approve(rel: str) -> None:  # a code file repaired in P5 is approved like a P4 file (ADR 0026)
            if rel.startswith(f"{CODE_DIR}/"):
                code_approvals[rel.removeprefix(f"{CODE_DIR}/")] = file_hash(root.parent / rel)
            else:
                approvals[rel] = file_hash(root / rel)
                suspect.pop(rel, None)

        if action == "approve" and set_aside(root.parent):
            log.log("orchestrator", "P5", "Decide the tests the RepairAgent proposes to drop first", level="warning")
        elif action == "approve":
            for rel in items:
                approve(rel)
            log.log("developer", "P5", "Approved every test module" + (" and every repaired code file" if any(
                k.startswith(f"{CODE_DIR}/") for k in items) else ""), kind="item_approved")
        elif item is None:
            log.log("orchestrator", "P5", f"Unknown test module {key!r}", level="warning")
        elif action == "approve_item":
            approve(key)
            log.log("developer", "P5", f"Approved {key}", kind="item_approved")
        elif action == "edit_item":
            path = root.parent / key if key.startswith(f"{CODE_DIR}/") else root / key
            path.write_text((act.get("fields") or {}).get("content", "").replace("\r\n", "\n"), encoding="utf-8")
            notes[key] = "edited by the developer"
            summary = _run_tests(state, summary)
        elif action == "drop_test":
            summary = _drop_test(state, store, key, act.get("fields") or {}, notes, summary)
        elif action in ("drop_set_aside", "keep_test"):
            summary = _decide_set_aside(state, store, key, action, act.get("fields") or {}, notes, summary)
        elif action == "change_item" and item["requirement"]:
            rid, feedback = item["requirement"], (act.get("feedback") or "").strip() or "Improve these tests."
            log.log(deps.tests.name, "P5", f"Rewriting the tests of {rid}: {feedback}", kind="item_changed")
            build = _rewrite_tests(state, store, rid, feedback)
            notes[key], summary["tokens"] = f"rewritten as asked: {feedback}", summary.get("tokens", 0) + build.tokens
            suspect.pop(key, None)
            summary = _run_tests(state, summary)
        else:
            log.log("orchestrator", "P5", f"Cannot {action} {key}", level="warning")
        left = failing(summary.get("failures"))
        done = complete(all_items()) and not summary.get("blocked") and not left and not set_aside(root.parent)
        if complete(all_items()) and summary.get("blocked"):
            log.log("orchestrator", "P5", "Every test module is approved, but the tests did not run — P5 stays open",
                    level="warning")
        elif complete(all_items()) and left:
            log.log("orchestrator", "P5", f"Every test module is approved, but {left} test(s) fail — P5 stays open: "
                    "repair again, fix or remove the wrong tests, or change the design", level="warning")
        return {"test_approvals": approvals, "review_notes": notes, "test_suspect": suspect, "review_action": None,
                "test_summary": summary, "outcome": "approved" if done else "", "code_approvals": code_approvals}

    def _drop_test(state: EnvState, store: ArtefactStore, module: str, fields: dict, notes: dict, summary: dict) -> dict:
        """Remove ONE failing test that is wrong, with the reason (P5): its function goes from the module, its
        TestCase and traces from the model; the reason is kept in the summary, the review note and the log, so a
        removed test is never silent. A passing test, or one without a reason, is not removed."""
        log, model = deps.events(state["run_id"]), store.load()
        tid, reason = (fields.get("test") or "").strip(), (fields.get("reason") or "").strip()
        failing_ids = {t for g in summary.get("failures") or [] for t in g.get("tests", [])} | set(
            set_aside(state["project_root"]))
        path = Path(state["project_root"]) / TEST_DIR / (module or "")
        why_not = ("say why the test is wrong" if not reason else f"{tid} is not a failing test" if tid not in failing_ids
                   else f"{tid} is not in {module}" if tid not in model.tests or not path.is_file() else None)
        new = None if why_not else remove_test(path.read_text(encoding="utf-8"), tid)
        if why_not or new is None:
            log.log("orchestrator", "P5", f"Not removed: {why_not or f'{tid} is not in {module}'}", level="warning")
            return summary
        path.write_text(new, encoding="utf-8")
        t = model.tests[tid]
        store.apply(ModelPatch(agent="developer", phase="P5", summary=f"remove {tid}", ops=[
            *[ModelOp(op="unlink", kind="trace", id=tr.source, reason=reason[:200],
                      fields={"target": tr.target, "type": tr.type}) for tr in model.traces if tr.source == tid],
            ModelOp(op="remove", kind="test_case", id=tid, reason=reason[:200])]))
        dropped = [*(summary.get("dropped") or []), {"id": tid, "name": t.name, "module": module, "reason": reason,
                                                     "verifies": list(t.verifies)}]
        notes[module] = f"removed {tid}: {reason}"[:240]
        log.log("developer", "P5", f"Removed {tid} ({t.name}) from {module}: {reason}", kind="item_changed")
        return {**_run_tests(state, summary), "dropped": dropped}

    def _decide_set_aside(state: EnvState, store: ArtefactStore, module: str, action: str, fields: dict,
                          notes: dict, summary: dict) -> dict:
        """The developer's decision on a test the RepairAgent set aside (ADR 0028): drop it (with the agent's reason,
        recorded as confirmed) or keep it — then it runs again, and a failing test blocks the gate as before."""
        log, root = deps.events(state["run_id"]), Path(state["project_root"])
        tid, aside = (fields.get("test") or "").strip(), set_aside(root)
        p = aside.get(tid)
        if p is None:
            log.log("orchestrator", "P5", f"{tid or 'That test'} is not set aside", level="warning")
            return summary
        if action == "drop_set_aside":
            reason = f"{p.get('reason', '')} (goes beyond {p.get('criterion')}; proposed by the RepairAgent, " \
                     "confirmed by the developer)"
            out = _drop_test(state, store, module or test_ids_in_files(root).get(tid, "").removeprefix(f"{TEST_DIR}/"),
                             {"test": tid, "reason": reason}, notes, summary)
            if out is summary:  # not removed: keep the proposal, the log says why
                return summary
            aside = set_aside(root)
            aside.pop(tid, None)
            save_set_aside(root, aside)
            return _run_tests(state, out)
        aside.pop(tid, None)
        save_set_aside(root, aside)
        notes[module] = f"kept {tid}: the developer rejected the proposal to drop it"
        log.log("developer", "P5", f"Kept {tid}: it runs again", kind="item_changed")
        return _run_tests(state, summary)

    def _p5_code_items(state: EnvState, model, code_approvals: dict) -> list[dict]:
        """Every code file, reviewed at the P5 gate like a P4 file — same item, same content-hash approval in
        `code_approvals` (ADR 0026) — so P5 cannot close with unreviewed code. A file a P5 repair changed comes first
        with its note; the others stay approved by their P4 hash until the developer edits one (live run 2026-12-04:
        the bug sat in a file whose repair had been undone, and the developer could not fix it at P5)."""
        repaired = state.get("test_repaired_code") or {}
        items = p4_items(model, Path(state["project_root"]) / CODE_DIR, code_approvals)
        out = [{**i, "key": f"{CODE_DIR}/{i['key']}", "requirement": None,
                **({"group": "Code repaired in P5", "note": repaired[i["key"]]} if i["key"] in repaired
                   else {"group": "Code"})} for i in items]
        return sorted(out, key=lambda i: i["group"] != "Code repaired in P5")

    def commit_p5(state: EnvState) -> EnvState:
        store = ArtefactStore(state["project_root"])
        sha = _commit(state, store, "P5", list(store.load().tests), "tests")
        deps.events(state["run_id"]).log("orchestrator", "P5", f"Tests approved and committed ({sha[:7]})", kind="phase_approved")
        return {"test_commit": sha, "phase": "P6", "test_feedback": "", "review_notes": {}, "repair_rounds": 0,
                "repairs": [], "test_repaired_code": {}}

    def deploy(state: EnvState) -> EnvState:
        """Deployment files from the deployment view (templates, no LLM), then: does it really run? If not, the
        repair rounds start on their own until it runs or a stopping condition holds (ADR 0026). The generated
        tests run once more and must all pass, or the deployment is not approvable; but they are repaired only in
        P5 (live run 2026-12-03: P6 repeated P5's rounds for the same failures, 25 minutes each), so a failing
        test stops here and sends the developer back to P5."""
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
                f"({entry.kind}: `{entry.run}`) — checking …", kind="phase_started")

        def check():
            smoke = verify_deploy(root, entry, mode=deps.deploy_mode or "auto")
            app_log, groups = smoke.log, []
            if (root / TEST_DIR).exists():  # the deployed code against the generated tests: every one must pass
                run = run_tests(root)
                c = run.counts
                n, broken = sum(c.values()), next((x for x in run.cases if x.tst is None and x.outcome == "error"), None)
                detail = "pytest could not collect the tests" if broken else f"{c.get('passed', 0)} of {n} passed"
                smoke.checks.append(Check("generated tests pass", c.get("passed", 0) == n and n > 0 and not broken,
                                          detail))
                if not smoke.checks[-1].ok:  # which tests, for the gate and for closing tickets in P7
                    smoke.log = (smoke.log + "\n\n--- generated tests ---\n" + run.output[-3000:]).strip()
                    groups = failure_groups(store.load(), run.cases)  # after an undo: the model as restored
            for c in smoke.checks:
                log.log("orchestrator", "P6", f"{'✓' if c.ok else '✗'} {c.name} [{smoke.mode}] — {c.detail}",
                        level="info" if c.ok else "warning", kind="check" if c.ok else "check_failed")
            # the app itself (start, use-case calls) is one group: the only one a P6 repair round works on
            other = [f"✗ {c.name}: {c.detail}" for c in smoke.checks
                     if not c.ok and c.blocking and c.name != "generated tests pass"]
            if other:
                groups.insert(0, {"key": "deployment", "rid": None, "regression": False, "tests": [], "count": len(other),
                                  "failure": "\n".join(other) + "\n" + app_log[-max(500, 2900 - len("".join(other))):],
                                  "output": app_log[-6000:]})
            return smoke, app_log, groups

        smoke, app_log, groups = check()
        before, undone = state.get("repair_before"), None
        repairs = list(state.get("repairs") or [])
        if before is not None and not smoke.ok:  # keep what helped, put back what hurt

            def score() -> list[int]:
                checks = verify_deploy(root, entry, mode=deps.deploy_mode or "auto").checks
                tests = run_tests(root).cases if (root / TEST_DIR).exists() else []
                return [sum(not c.ok and c.blocking for c in checks),
                        sum(c.outcome in ("failed", "error") for c in tests)]

            _, reverted = salvage_repair(root, score, repairs[-1].get("together") if repairs else None)
            if reverted:
                if repairs:  # the next round is told what was put back (and why), so it does not repeat it
                    repairs[-1] = {**repairs[-1], "reverted": reverted}
                log.log("orchestrator", "P6", "Kept the repair changes that helped, put back " + ", ".join(reverted)
                        + " — checking again", kind="repair_round")
                smoke, app_log, groups = check()
        if before is not None and made_worse(repair_score(groups), before):  # never worse (ADR 0026)
            undo_repair(root)
            was = before if isinstance(before, int) else f"{before[0]} app check(s), {before[1]} test(s)"
            now = repair_score(groups)
            undone = (f"the last repair round made it worse ({was} → {now[0]} app check(s), {now[1]} test(s) "
                      "failing) — its changes were undone")
            log.log("orchestrator", "P6", undone + "; checking again", level="warning", kind="repair_round")
            smoke, app_log, groups = check()
        rounds = state.get("repair_rounds") or 0
        series = repairs[-rounds:] if rounds else []
        close_round(root)  # the round (if any) is judged
        tests_fail = [g for g in groups if g.get("key") != "deployment"]
        stop = None if smoke.ok else "no FailureAnalyst in this run" if deps.failure is None and deps.repair is None else \
            undone or repair_stop(deployment_failures(groups), series, deploy_repair_cap) or (
                f"{failing(tests_fail)} generated test(s) fail — tests are repaired in P5, not here: change an "
                "earlier phase (P5) to repair them" if tests_fail and not deployment_failures(groups) else None)
        if stop and series:
            log.log("orchestrator", "P6", f"Automatic repair stopped: {stop} — over to the developer",
                    level="warning", kind="repair_round", stopped=stop)
        elif smoke.ok and series:
            log.log("orchestrator", "P6", f"The app runs after {len(series)} repair round(s)", kind="repair_round",
                    round=len(series))
        return {"phase": "P6", "deploy_next": "deploy_gate" if smoke.ok or stop else "deploy_repair", "deploy_summary": {
            "files": {rel: content for rel, content in files.items()}, "mode": smoke.mode, "ok": smoke.ok,
            "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail, "blocking": c.blocking} for c in smoke.checks],
            "log": smoke.log, "entry": entry.as_dict(), "failures": groups, "repair_stop": stop}, "repair_before": None,
            "repairs": repairs}

    def deploy_gate(state: EnvState) -> EnvState:
        summary = state.get("deploy_summary") or {}
        ok = summary.get("ok")
        # no approval while anything fails, and no shipping anyway: a red app is never deployed (ADR 0015, amended
        # 2026-12-03). "repair" = repair again, only for the app itself: failing tests go back to P5.
        app_fails = bool(deployment_failures(summary.get("failures")))
        options = ["approve", "retry", "reject", "change_earlier"] if ok else \
            [*(["repair"] if (deps.failure is not None or deps.repair is not None) and app_fails else []), "retry",
             "reject", "change_earlier"]
        reply = interrupt({"gate": "P6", "phase": "P6", **state.get("deploy_summary", {}),
                           "repairs": state.get("repairs") or [], "repair_rounds": state.get("repair_rounds") or 0,
                           "max_repair_rounds": deploy_repair_cap,
                           "earlier": _earlier(state, True), "options": options})
        action = reply.get("action")
        if action == "change_earlier":
            return {"review_action": {**reply, "origin": "deploy_gate"}, "outcome": ""}
        if action == "repair" and "repair" in options:
            return {"outcome": "repair", "review_action": None, "repair_rounds": 0}
        if action == "approve" and not ok:  # enforced here too, not only by the UI
            deps.events(state["run_id"]).log("orchestrator", "P6", "Not approved: the app does not pass its checks "
                                             "— checking again", level="warning")
            return {"outcome": "", "review_action": None}
        return {"outcome": {"approve": "approved", "reject": "rejected"}.get(action, ""), "review_action": None}

    def _design_gap_ticket(store: ArtefactStore, model, root: Path, file: str, why: str, phase: str, log) -> str | None:
        """A fix that needed public methods the class diagram lacks: the code keeps them (the app must run) and
        the design catches up through a design ticket (code → design) instead of the fix being dropped."""
        structure = deps.code.adapter.extract_structure(root / CODE_DIR)
        in_file = {s.qualname for s in structure.symbols if s.file == file}
        gaps = sorted(f.code for f in detect_drift(model, structure) if f.kind == "missing_in_design" and f.code in in_file)
        if not gaps:
            return None
        text = (f"{why} needed {', '.join(gaps)}, which the class diagram does not have. Add the operation(s) to "
                "the design so design and code agree again.")
        if any(t.state in tickets.OPEN_STATES and t.text == text for t in model.changes.values()):
            return None  # the same gap from an earlier round is already a ticket
        owner = {deps.code.adapter.module_of(model, cid): cid for cid in model.classes}
        cid = tickets.open_ticket(store, "design", text, None, source="code_agent",
                                  seeds=[owner[file]] if file in owner else None)
        log.log(deps.code.name, phase, f"Opened {cid}: {text}", kind="ticket_opened")
        return cid

    def deploy_repair(state: EnvState) -> EnvState:
        """One automatic repair round in P6 (ADR 0015, ADR 0026), then the deployment is checked again. `deploy`
        decides whether another round follows; "repair again" at the gate starts a new series."""
        rounds, repairs = state.get("repair_rounds") or 0, list(state.get("repairs") or [])
        series = repairs[-rounds:] if rounds else []
        groups = (state.get("deploy_summary") or {}).get("failures") or []
        if rollback_interrupted(Path(state["project_root"])):
            deps.events(state["run_id"]).log("orchestrator", "P6", "An interrupted repair round was rolled back: its "
                                             "changes were never checked", level="warning", kind="repair_round")
        save_before_repair(Path(state["project_root"]))  # `deploy` undoes the round if it makes things worse
        entry, updates = _repair_round(state, "P6", deployment_failures(groups), series, repairs)
        return {**updates, "repair_rounds": rounds + 1, "repairs": [*repairs, entry], "outcome": "",
                "repair_before": repair_score(groups)}

    def _round_history(history: list[dict]) -> str:
        """What earlier rounds did, for the RepairAgent: their summary, what they changed, what was undone."""
        rows = []
        for e in history[-6:]:
            row = f"Round {e['round']}: " + (e.get("summary") or "; ".join(
                f"{g.get('classification', '')} {g.get('explanation', '')}".strip() for g in e.get("groups", []))[:400])
            if e.get("changed"):
                row += f"\n  changed: {', '.join(e['changed'])}"
            if e.get("stopped"):
                row += f"\n  {e['stopped']}"
            if e.get("reverted"):
                row += f"\n  put back (made more tests fail): {', '.join(e['reverted'])}"
            rows.append(row)
        return "\n".join(rows)

    def _agent_round(state: EnvState, phase: str, groups: list[dict], series: list[dict],
                     history: list[dict] | None = None, protect: set[str] = frozenset()) -> tuple[dict, EnvState]:
        """One repair round by the RepairAgent (ADR 0028): ONE session that sees every failure, reads any file,
        changes code or tests and runs the tests itself. Code then checks what it did: a test it removed without
        setting it aside comes back; what it reports as a design conflict or an unclear requirement becomes a ticket
        for the developer, as in ADR 0026. `protect`: test files it may not change (a bug's regression test)."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        model, root = store.load(), Path(state["project_root"])
        cap = test_repair_cap if phase == "P5" else deploy_repair_cap
        rnd = len(series) + 1
        given_up = {g["key"] for e in series for g in e["groups"] if g.get("needs_developer")}
        todo = [g for g in groups if g["key"] not in given_up]
        entry = {"round": rnd, "before": _signature(groups), "groups": [], "changed": [], "tickets": [],
                 "design_tickets": [], "stopped": None, "together": [], "agent": True, "set_aside": []}
        history = [*(history or []), *[e for e in series if e not in (history or [])]]
        tests_before, aside_before = test_ids_in_files(root), set(set_aside(root))
        protected = {rel: (root / rel).read_bytes() for rel in protect if (root / rel).is_file()}
        log.log(deps.repair.name, phase, f"Repair round {rnd} of {cap}: one session over {len(todo)} failure "
                f"group(s) — " + ("everything in view, one call" if getattr(deps.repair, "one_call", False)
                                  else "reading, changing and running the tests itself"), kind="repair_round", round=rnd)
        output = "\n".join((g.get("output") or g["failure"]) for g in todo)[-6000:]
        try:
            res = _with_retry(state, deps, f"repair round {rnd}", lambda: deps.repair.repair(
                model, root, todo, phase, ToolContext(root, run_output={"p6" if phase == "P6" else "tests": output}),
                _round_history(history)), agent=deps.repair.name, phase=phase)
        except StepFailed as f:
            entry["stopped"] = (f"the LLM budget is exhausted ({f.gate['message']})"
                                if f.gate.get("reason") == "budget_exhausted"
                                else f"the repair session failed: {f.gate['message']}")
            log.log("orchestrator", phase, entry["stopped"], level="warning", kind="repair_round", round=rnd)
            return entry, {}
        report = res.value
        _log_tools(log, deps.repair.name, phase, res)
        for rel, data in protected.items():  # the regression test is the bug's definition: never rewritten
            if (root / rel).read_bytes() != data:
                (root / rel).write_bytes(data)
                log.log("orchestrator", phase, f"{rel} is the regression test of the bug — the change to it was put "
                        "back", level="warning")
        aside_now = set(set_aside(root))
        gone = restore_removed_tests(root, tests_before, aside_now)
        if gone:
            log.log("orchestrator", phase, f"The RepairAgent removed {', '.join(gone)} without setting them aside — "
                    "their files were restored (dropping a test is the developer's decision)", level="warning")
        entry["set_aside"] = sorted(aside_now - aside_before)
        for tid in entry["set_aside"]:
            p = set_aside(root).get(tid, {})
            log.log(deps.repair.name, phase, f"Proposes to drop {tid}: goes beyond {p.get('criterion')}: "
                    f"{p.get('reason', '')}", kind="item_changed")
        entry["summary"] = report.summary
        log.log(deps.repair.name, phase, f"Round {rnd}: {report.summary}" if report.summary else f"Round {rnd} ended",
                tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached)
        why = {c.file.strip().lstrip("/"): c.why for c in report.changed}
        changed = {f: why.get(f) or why.get(f.removeprefix(f"{CODE_DIR}/")) or report.summary or "changed by the RepairAgent"
                   for f in changed_since_snapshot(root)}
        left_by_test = {t: r for r in report.remaining for t in r.tests}
        for r in report.remaining:  # what the agent may not or could not change: tickets, as in ADR 0026
            if r.kind == "spec_ambiguity":
                rid = next((x for t in r.tests if t in model.tests for x in model.tests[t].verifies
                            if x in model.requirements), next((x for x in r.elements if x in model.requirements), None))
                cid = next((k for k, t in store.load().changes.items() if t.state in tickets.OPEN_STATES
                            and t.kind == "requirement" and t.text == r.reason), None) or tickets.open_ticket(
                    store, "requirement", r.reason, rid, source="repair_agent", evidence=output[-2000:])
                entry["tickets"].append(cid)
                log.log(deps.repair.name, phase, f"Opened {cid}: {r.reason}", kind="ticket_opened")
            elif r.kind == "design_conflict":
                target = next((x for x in r.elements if x in model.classes), None)
                cid = next((k for k, t in store.load().changes.items() if t.state in tickets.OPEN_STATES
                            and t.kind == "design" and t.text == r.reason), None) or tickets.open_ticket(
                    store, "design", r.reason, target, source="repair_agent", evidence=output[-2000:])
                entry["design_tickets"].append(cid)
                log.log(deps.repair.name, phase, f"Opened {cid}: {r.reason}", kind="ticket_opened")
            else:
                continue
            for t in r.tests:
                left_by_test[t] = r.model_copy(update={"reason": f"{r.reason} → ticket {cid}"})
        for g in todo:
            mine = [left_by_test[t] for t in g.get("tests") or [] if t in left_by_test]
            ge = {"key": g["key"], "rid": g.get("rid"), "tests": g.get("tests", []), "frames": [], "file": "",
                  "fix": "", "classification": "REPAIR", "explanation": report.summary or "",
                  "action": "changed " + ", ".join(sorted(changed)) if changed else "nothing changed"}
            if mine:
                r = mine[0]
                ge.update(classification=r.kind.upper(), explanation=r.reason,
                          needs_developer=r.kind in ("design_conflict", "spec_ambiguity"),
                          action="ticket for the developer" if r.kind != "unsolved" else "not solved this round")
            entry["groups"].append(ge)
        notes, code_approvals = dict(state.get("review_notes") or {}), dict(state.get("code_approvals") or {})
        test_approvals, repaired = dict(state.get("test_approvals") or {}), dict(state.get("test_repaired_code") or {})
        for path, w in changed.items():
            if path.startswith(f"{CODE_DIR}/"):
                rel, notes[path] = path.removeprefix(f"{CODE_DIR}/"), f"repaired in {phase}, round {rnd}: {w}"[:240]
                if phase == "P5":
                    repaired[rel] = notes[path]
                    code_approvals.pop(rel, None)
            elif path.startswith(f"{TEST_DIR}/"):
                module = path.removeprefix(f"{TEST_DIR}/")
                test_approvals.pop(module, None)
                notes[module] = f"repaired in {phase}, round {rnd}: {w}"[:240]
        tickets.add_marks(store, state.get("ticket"), {path: "changed" for path in changed})
        entry["changed"] = sorted(changed)
        if not changed and not entry["set_aside"]:
            log.log("orchestrator", phase, f"Round {rnd} changed nothing", level="warning")
        updates: EnvState = {"review_notes": notes}
        if phase == "P5":
            updates.update(code_approvals=code_approvals, test_approvals=test_approvals, test_repaired_code=repaired)
        if any(path.startswith(f"{CODE_DIR}/") for path in changed):
            updates["code_summary"] = _code_checks(state, dict(state.get("code_summary") or {}))
        return entry, updates

    def _repair_round(state: EnvState, phase: str, groups: list[dict], series: list[dict],
                      history: list[dict] | None = None) -> tuple[dict, EnvState]:
        """One repair round (ADR 0026). The FailureAnalyst analyses every failure group still worth trying (located
        through the traceback and the `# trace:` comments); then all fixes are applied together: one CodeAgent call
        per code file (the fixes of several groups merged), one for the glue, one test rewrite per requirement whose
        tests are wrong. A SPEC_AMBIGUITY changes nothing: it becomes a requirement ticket and is not tried again in
        this series. An exhausted budget ends the round, and `repair_stop` then ends the loop.
        `history`: every earlier round, also before "repair again": what was put back is told to the analyst.
        Returns the round's record and the state updates (approvals and notes of what changed)."""
        if deps.repair is not None:
            return _agent_round(state, phase, groups, series, history)
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        model, root = store.load(), Path(state["project_root"])
        code_root, cap = root / CODE_DIR, test_repair_cap if phase == "P5" else deploy_repair_cap
        rnd = len(series) + 1
        given_up = {g["key"] for e in series for g in e["groups"] if g.get("needs_developer")}
        todo = [g for g in groups if g["key"] not in given_up]
        entry = {"round": rnd, "before": _signature(groups), "groups": [], "changed": [], "tickets": [],
                 "design_tickets": [], "stopped": None, "together": []}
        # what the last round's salvage put back, and why: the analyst and the CodeAgent must not repeat it
        history = [*(history or []), *[e for e in series if e not in (history or [])]]
        previous = history[-1] if history else None
        undone = [u for u in (previous.get("reverted") or []) if u != "the rewritten tests"] if previous else []

        def tried(key: str) -> str:
            """The fixes of this failure group that were put back because more tests failed: never proposed again.
            Live run 2026-12-03: "repair again" sent the same input, got the same fix and undid it again."""
            out = [f"- {g['file']}: {g['fix']}" + "".join(f" (with {a['file']}: {a['fix']})" for a in g.get("also") or [])
                   + "".join(f"\n  With it, these tests that passed before failed — the fix must keep them passing:"
                             + "".join(f"\n    {b}" for b in broke) for u, broke in (e.get("broke") or {}).items()
                             if f"{CODE_DIR}/{g['file']}" in u.split(" + ") and broke)
                   for e in history for g in e.get("groups", [])
                   if g.get("key") == key and g.get("file") and any(
                       f"{CODE_DIR}/{g['file']}" in u.split(" + ") or g.get("test_file") in u.split(" + ")
                       for u in e.get("reverted") or [])]
            return ("Already tried for these failures and put back, because MORE tests failed with it — do not propose "
                    "it again; read the code and find what it got wrong:\n" + "\n".join(dict.fromkeys(out[-6:]))
                    + "\n\n") if out else ""
        def verdicts(key: str) -> str:
            """What earlier rounds decided about this failure group and what came of it — so a verdict is not
            thrown over without a reason (live run 2026-12-04: CODE_BUG, TEST_BUG, CODE_BUG, DESIGN_CONFLICT,
            CODE_BUG for the same four tests)."""
            out = []
            for n, e in enumerate(history, 1):
                for g in e.get("groups", []):
                    if g.get("key") != key or not g.get("classification"):
                        continue
                    units = [u for x in e.get("reverted") or [] for u in x.split(" + ")]
                    fate = ("its change was put back (more tests failed)" if f"{CODE_DIR}/{g.get('file')}" in units
                            or g.get("test_file") in units else f"opened ticket {g['ticket']}" if g.get("ticket")
                            else "its change was kept, but tests of this group still fail")
                    out.append(f"- earlier round {n}: {g['classification']} — {g['explanation'][:400]} → {fate}")
            return "\n".join(out[-6:])

        undone_note = (f"Note: in the last repair round the change to {', '.join(undone)} was undone because it made MORE "
                       "tests fail — most likely it changed what a caller relies on. Change the callers with it "
                       "(\"also\"), or fix it differently.\n\n") if undone else ""
        log.log(deps.failure.name, phase, f"Repair round {rnd} of {cap}: analysing {len(todo)} failure group(s)"
                + (f" ({len(groups) - len(todo)} left to the developer)" if len(todo) < len(groups) else ""),
                kind="repair_round", round=rnd)

        def failed(f: StepFailed, what: str) -> bool:
            """An LLM step failed: an exhausted budget stops the round (True); anything else skips `what`."""
            if f.gate.get("reason") == "budget_exhausted":
                entry["stopped"] = f"the LLM budget is exhausted ({f.gate['message']})"
                return True
            log.log("orchestrator", phase, f"{what} failed, going on without it: {f.gate['message']}", level="warning")
            return False

        fixes: dict[str, list[str]] = {}  # code file -> the fixes of every group that points at it
        planned: list[tuple[dict, dict[str, str]]] = []  # (group, file -> its fix): which of them run is decided below
        rewrites: dict[str, list[str]] = {}  # requirement -> why its tests are wrong (a module that does not import)
        test_fixes: dict[str, dict] = {}  # requirement -> {"tids": the failing tests to change, "why": [...]}
        broken_of = [collection_error(g) if g.get("rid") and not g.get("regression") and deps.tests else None
                     for g in todo]

        def analyse(g: dict):
            out = g.get("output") or g["failure"]
            try:
                return _with_retry(state, deps, f"analyse {g['key']}", lambda: deps.failure.analyse(
                    model, root, g["failure"], phase, output=out, tried=tried(g["key"]) + undone_note,
                    verdicts=verdicts(g["key"]),
                    tools=ToolContext(root, run_output={"p6" if g["key"] == "deployment" else "tests": out})),
                    agent=deps.failure.name, phase=phase)
            except StepFailed as f:
                return f

        # the groups are analysed at the same time: one at a time took 50 minutes for 10 groups (live run 2026-12-02)
        asked = [i for i, b in enumerate(broken_of) if not b]
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(asked)))) as pool:
            answers = dict(zip(asked, pool.map(lambda i: analyse(todo[i]), asked)))
        for i, g in enumerate(todo):
            out = g.get("output") or g["failure"]
            broken = broken_of[i]
            if broken:  # deterministic: the module never ran, so the tests are wrong, not the app
                detail = "\n".join(l for l in out.splitlines() if "Error" in l or "import" in l)[-1200:]
                rewrites.setdefault(g["rid"], []).append(
                    f"The test module does not import, so none of its tests ran:\n{detail}\nImport only the module "
                    "paths and names listed in the interface (a web app is `from app.main import app`).")
                entry["groups"].append({"key": g["key"], "rid": g["rid"], "tests": g.get("tests", []),
                                        "classification": "TEST_BUG", "explanation": f"the test module does not "
                                        f"import: {broken}", "file": "", "fix": "rewrite the module's imports",
                                        "frames": [], "action": f"rewrite the tests of {g['rid']}"})
                log.log("orchestrator", phase, f"{g['key']} — TEST_BUG: the module does not import ({broken[:120]}) "
                        "→ its tests are rewritten", kind="activity")
                continue
            answer = answers[i]
            if isinstance(answer, StepFailed):
                f = answer
                if failed(f, f"The analysis of {g['key']}"):
                    break
                entry["groups"].append({"key": g["key"], "rid": g.get("rid"), "tests": g.get("tests", []),
                                        "classification": "", "explanation": f"the analysis failed: {f.gate['message']}",
                                        "file": "", "fix": "", "frames": [], "action": "nothing changed"})
                continue
            analysis, frames, r = answer
            _log_tools(log, deps.failure.name, phase, r)
            also = [a for a in analysis.also if analysis.classification in ("CODE_BUG", "ENV_OR_DRIFT")]
            log.log(deps.failure.name, phase, f"{g['key']} — {analysis.classification}: {analysis.explanation}"
                    + (f" → {analysis.file}: {analysis.fix}" if analysis.file else "")
                    + "".join(f"; with {a.file}: {a.fix}" for a in also),
                    tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached)
            ge = {"key": g["key"], "rid": g.get("rid"), "tests": g.get("tests", []),
                  "classification": analysis.classification, "explanation": analysis.explanation,
                  "file": analysis.file, "fix": analysis.fix,
                  "frames": [f"{f.file}:{f.line} {f.symbol or f.function} {f.trace_id or ''}".strip() for f in frames]}
            kind = analysis.classification
            if kind in ("CODE_BUG", "ENV_OR_DRIFT") and analysis.file:
                head = g["failure"].splitlines()[0]
                texts = {analysis.file: f"{head}\nCause: {analysis.explanation}\nFix: {analysis.fix}" + "".join(
                    f"\n(Changed in the same step: {a.file} — {a.fix})" for a in also)}
                for a in also:  # the callers that must change with it (live run 2026-12-03)
                    texts.setdefault(a.file, f"{head}\nCause: {analysis.explanation}\nFix: {a.fix}\n(This goes "
                                              f"together with the change of {analysis.file}: {analysis.fix})")
                ge["also"] = [a.model_dump() for a in also]
                ge["action"] = "change " + " + ".join(f"{CODE_DIR}/{f}" for f in texts)
                planned.append((ge, texts))
            elif kind == "TEST_BUG" and g.get("rid") and not g.get("regression") and deps.tests:
                module = root / TEST_DIR / requirement_module(g["rid"])
                traced = traced_tests(module.read_text(encoding="utf-8")) if module.is_file() else {}
                mine = [t for t in g.get("tests", []) if t in traced]
                if mine:  # change only these tests (live run 2026-12-04: a seat 0 → 1 fix rewrote the module)
                    fx = test_fixes.setdefault(g["rid"], {"tids": [], "why": []})
                    fx["tids"] += [t for t in mine if t not in fx["tids"]]
                    fx["why"].append(f"{analysis.explanation}\nFix: {analysis.fix}")
                    ge["test_file"] = f"{TEST_DIR}/{requirement_module(g['rid'])}"
                    ge["action"] = f"fix {', '.join(mine)} in {requirement_module(g['rid'])}"
                else:
                    rewrites.setdefault(g["rid"], []).append(f"The tests failed: {analysis.explanation}\nFix: {analysis.fix}")
                    ge["action"] = f"rewrite the tests of {g['rid']}"
            elif kind == "SPEC_AMBIGUITY":  # code and tests cannot be right until the requirement is clear
                rid = g.get("rid") or next((t.target for f in frames for t in model.traces if f.trace_id
                                            and t.source == f.trace_id and t.target in model.requirements), None)
                cid = next((k for k, t in store.load().changes.items() if t.state in tickets.OPEN_STATES
                            and t.kind == "requirement" and t.text == analysis.explanation), None)
                if cid is None:  # the same ambiguity found again (another round, a later series): one ticket
                    cid = tickets.open_ticket(store, "requirement", analysis.explanation, rid,
                                              source="failure_analyst", evidence=g["failure"])
                    entry["tickets"].append(cid)
                    log.log(deps.failure.name, phase, f"Opened {cid}: {analysis.explanation}", kind="ticket_opened")
                ge.update(ticket=cid, needs_developer=True, action=f"requirement ticket {cid} — clarify it first")
            elif kind == "DESIGN_CONFLICT":  # two views disagree: no code passes both sets of tests; P2 must decide
                cls = next((c for f in frames if (c := FailureAnalyst._class_of(model, f.trace_id))), None)
                cid = next((k for k, t in store.load().changes.items() if t.state in tickets.OPEN_STATES
                            and t.kind == "design" and t.text == analysis.explanation), None)
                if cid is None:
                    cid = tickets.open_ticket(store, "design", analysis.explanation, cls, source="failure_analyst",
                                              evidence=g["failure"])
                    entry["design_tickets"].append(cid)
                    log.log(deps.failure.name, phase, f"Opened {cid}: {analysis.explanation}", kind="ticket_opened")
                ge.update(ticket=cid, needs_developer=True,
                          action=f"design ticket {cid} — the design contradicts itself: change it in P2 first")
            else:  # a wrong regression test, a test bug without a requirement, a fix without a file
                ge.update(needs_developer=True, action="nothing the agents may change" + (
                    " (a regression test is kept as written)" if g.get("regression") else ""))
            entry["groups"].append(ge)

        # One fix per file where the last round put that file back: several fixes merged into one file are kept or
        # undone together, and a wrong one took the right ones with it (live run 2026-12-03: the correct load_log
        # fix went back with a wrong build_page change, round after round). The group with the most failing tests
        # goes first; the others wait for the next round, so each fix is judged on its own.
        put_back = {f.removeprefix(f"{CODE_DIR}/") for e in history[-1:] for u in e.get("reverted") or []
                    for f in u.split(" + ")}
        fixes, entry["together"], deferred = plan_fixes(planned, put_back)
        if deferred:
            entry["deferred"] = deferred
        owner = {deps.code.adapter.module_of(model, eid): eid for eid in [*model.enums, *model.classes]}
        notes, code_approvals = dict(state.get("review_notes") or {}), dict(state.get("code_approvals") or {})
        test_approvals, repaired = dict(state.get("test_approvals") or {}), dict(state.get("test_repaired_code") or {})
        code_summary, changed, glue = dict(state.get("code_summary") or {}), {}, []
        for rel, why in sorted(fixes.items()) if not entry["stopped"] else []:
            cid = owner.get(rel)
            feedback = f"Repair round {rnd} in {phase}: the generated app fails.\n" + (
                undone_note if f"{CODE_DIR}/{rel}" in " + ".join(undone) else "") + "\n\n".join(why)
            if cid is None:
                glue.append(feedback)
                continue
            if cid not in model.classes or not model.classes[cid].operations:
                continue  # an enum or a class without operations: nothing the CodeAgent fills
            try:
                source, warnings, _ = _with_retry(state, deps, f"repair {rel}", lambda: deps.code.change_class(
                    model, cid, (code_root / rel).read_text(encoding="utf-8") if (code_root / rel).exists()
                    else deps.code.adapter.scaffold(model)[rel], feedback), agent=deps.code.name, phase=phase)
            except StepFailed as f:
                if failed(f, f"The repair of {rel}"):
                    break
                continue
            (code_root / rel).write_text(source, encoding="utf-8")
            for w in warnings:
                log.log(deps.code.name, phase, w, level="warning")
            changed[f"{CODE_DIR}/{rel}"] = "; ".join(w.split("\nCause: ")[-1].split("\nFix:")[0] for w in why)
            gap = _design_gap_ticket(store, model, root, rel, f"The {phase} repair of {rel}", phase, log)
            if gap:
                entry["design_tickets"].append(gap)
        if glue and not entry["stopped"]:  # the entry point, its web files, requirements.txt: one call for all
            out = CodeResult(files={})
            try:
                _with_retry(state, deps, "repair the entry point", lambda: deps.code.entrypoint(
                    model, out, "\n\n".join(glue), current=glue_files(code_root, set(deps.code.adapter.scaffold(model)))),
                    agent=deps.code.name, phase=phase)
                for rel, content in out.files.items():
                    (code_root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (code_root / rel).write_text(content, encoding="utf-8")
                    changed[f"{CODE_DIR}/{rel}"] = "the entry point was changed"
                for w in out.warnings:
                    log.log(deps.code.name, phase, w, level="warning")
                if out.entry:
                    code_summary["entry"] = _entry(out.entry)
            except StepFailed as f:
                failed(f, "The repair of the entry point")
        for rid, fx in sorted(test_fixes.items()) if not entry["stopped"] else []:
            module = root / TEST_DIR / requirement_module(rid)
            src = module.read_text(encoding="utf-8")
            try:
                tf = _with_retry(state, deps, f"fix the tests of {rid}", lambda: deps.tests.fix_tests(
                    model, rid, src, fx["tids"], "\n\n".join(fx["why"]), api=web_api(root / CODE_DIR)),
                    agent=deps.tests.name, phase=phase)
            except StepFailed as f:
                if failed(f, f"The fix of the tests of {rid}"):
                    break
                continue
            for w in tf.warnings:
                log.log(deps.tests.name, phase, w, level="warning")
            new, done = add_imports(src, tf.imports), []
            for tid, body in tf.bodies.items():
                out = replace_test_body(new, tid, body)
                if out is not None:
                    new, done = out, [*done, tid]
            if not done:
                log.log(deps.tests.name, phase, f"No test of {rid} could be changed", level="warning")
                continue
            module.write_text(new, encoding="utf-8")
            name = requirement_module(rid)
            changed[f"{TEST_DIR}/{name}"] = f"changed {', '.join(done)}: " + "; ".join(fx["why"])
            test_approvals.pop(name, None)  # changed: reviewed again
            notes[name] = f"repaired in {phase}, round {rnd}: changed {', '.join(done)}"[:200]
            log.log(deps.tests.name, phase, f"Changed {', '.join(done)} in {name}", kind="item_changed")
        for rid, why in sorted(rewrites.items()) if not entry["stopped"] else []:
            try:
                _rewrite_tests(state, store, rid, "\n".join(why))
            except StepFailed as f:
                if failed(f, f"The rewrite of the tests of {rid}"):
                    break
                continue
            module = requirement_module(rid)
            changed[f"{TEST_DIR}/{module}"] = "; ".join(why)
            test_approvals.pop(module, None)  # rewritten: reviewed again
            notes[module] = f"repaired in {phase}, round {rnd}: " + "; ".join(why)[:200]
        for path, why in changed.items():
            if path.startswith(f"{CODE_DIR}/"):
                rel, notes[path] = path.removeprefix(f"{CODE_DIR}/"), f"repaired in {phase}, round {rnd}: {why}"[:240]
                if phase == "P5":  # reviewed at the P5 gate; a P6 change is listed at the P6 gate (ADR 0026)
                    repaired[rel] = notes[path]
                    code_approvals.pop(rel, None)
        tickets.add_marks(store, state.get("ticket"), {path: "changed" for path in changed})
        entry["changed"] = sorted(changed)
        if changed:
            log.log(deps.code.name, phase, f"Round {rnd} changed {', '.join(entry['changed'])} — checking again",
                    kind="item_changed")
        else:
            log.log("orchestrator", phase, f"Round {rnd} changed nothing"
                    + (f": {entry['stopped']}" if entry["stopped"] else ""), level="warning")
        updates: EnvState = {"review_notes": notes}
        if phase == "P5":
            updates.update(code_approvals=code_approvals, test_approvals=test_approvals, test_repaired_code=repaired)
        if any(path.startswith(f"{CODE_DIR}/") for path in changed):
            updates["code_summary"] = _code_checks(state, code_summary)
        return entry, updates

    # ------------------------------------------------------------------ P7 maintenance: tickets (ADR 0015)
    def _drift(state: EnvState) -> list[dict]:
        """Design and code that no longer agree (ENV-63), each with the file it is about."""
        model, root = ArtefactStore(state["project_root"]).load(), Path(state["project_root"]) / CODE_DIR
        if not root.exists():
            return []
        adapter = deps.code.adapter
        rows = []
        for f in detect_drift(model, adapter.extract_structure(root)):
            m = re.search(r"\((app/[^:)]+\.py)", f.message)
            owner = next((cid for cid, c in model.classes.items()
                          if f.design_id == cid or f.design_id in {x.id for x in [*c.attributes, *c.operations]}), None)
            rows.append({"kind": f.kind, "message": f.message,
                         "file": m.group(1) if m else (adapter.module_of(model, owner) if owner else None)})
        return rows

    def p7_gate(state: EnvState) -> EnvState:
        """After a deployment that runs: the ticket queue, and the drift between design and code with the two
        directions to repair it (ENV-64). Pure interrupt node."""
        store = ArtefactStore(state["project_root"])
        reply = interrupt({"gate": "P7", "phase": "P7", "tickets": tickets.rows(store),
                           "deploy": state.get("deploy_summary") or {}, "earlier": _earlier(state, True),
                           "notice": state.get("p7_notice") or "", "drift": _drift(state),
                           "options": ["open_ticket", "work_ticket", "reject_ticket", "undo_ticket", "repair_drift"]})
        return {"review_action": reply, "outcome": "", "p7_notice": ""}

    def _repair_drift(state: EnvState, store: ArtefactStore, direction: str) -> EnvState:
        """ENV-64: the developer chooses the direction. design_from_code: one design ticket — the DesignAgent takes
        over what the code does; code_from_design: a code ticket per file — the CodeAgent follows the design.
        Both go the normal ticket way (review gates, tests, deployment)."""
        log, drift = deps.events(state["run_id"]), _drift(state)
        if not drift:
            return {"review_action": None, "p7_next": "p7_gate", "p7_notice": "Design and code agree: no drift."}
        if direction == "design_from_code":
            text = ("Bring the design in line with the code (drift found in P7):\n"
                    + "\n".join(f"- {d['message']}" for d in drift))
            cid = tickets.open_ticket(store, "design", text)
            log.log("developer", "P7", f"Drift: the design follows the code — {cid} ({len(drift)} difference(s))",
                    kind="ticket_opened")
            return {"review_action": None, "ticket": cid, "p7_next": "design_ticket"}
        by_file: dict[str, list[str]] = {}
        for d in drift:
            by_file.setdefault(d["file"] or "", []).append(d["message"])
        opened = [tickets.open_ticket(store, "code", "Bring the code in line with the design (drift found in "
                                      "P7):\n" + "\n".join(f"- {m}" for m in msgs), f or None)
                  for f, msgs in sorted(by_file.items())]
        log.log("developer", "P7", f"Drift: the code follows the design — {', '.join(opened)}", kind="ticket_opened")
        first = store.load().changes[opened[0]]
        done = _work_code_ticket(state, store, opened[0], first, "P7")
        if done is None:
            return {"review_action": None, "p7_next": "p7_gate"}
        return {**done, "p7_next": "code_gate"}

    def p7_apply(state: EnvState) -> EnvState:
        """Open, reject or start working on a ticket. Requirement and design tickets are change requests on
        their target (ADR 0014); code tickets regenerate their file with the ticket as the request; bug
        tickets take the reproduce-first path."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        store = ArtefactStore(state["project_root"])
        fields, action = act.get("fields") or {}, act.get("action")
        if action == "open_ticket":
            kind, text = fields.get("kind") or "bug", (act.get("feedback") or fields.get("text") or "").strip()
            if not text:
                log.log("orchestrator", "P7", "A ticket needs a description", level="warning")
                return {"review_action": None, "p7_next": "p7_gate"}
            target = fields.get("target") or None
            if kind == "auto" and deps.change is not None:  # the system decides what kind of change it is (ADR 0030)
                root = Path(state["project_root"])
                res = _with_retry(state, deps, "analyse the ticket", lambda: deps.change.analyse(
                    store.load(), text, "P7", [(i["key"], i["title"]) for i in p2_items(
                        store.load(), state.get("design_generated") or [])], root, True, tools=ToolContext(root)),
                    agent=deps.change.name, phase="P7")
                a = res.value
                kind = {"requirements": "requirement", "design": "design", "code": "code", "bug": "bug"}[a.level]
                target = None if kind == "requirement" else (a.target or None)
                log.log(deps.change.name, "P7", f"A {kind} change" + (f" on {target}" if target else "")
                        + f": {a.reason}", tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached)
            elif kind == "auto":
                kind = "requirement"
            cid = tickets.open_ticket(store, kind, text, target)
            log.log("developer", "P7", f"Opened {cid} ({kind}): {text[:100]}", kind="ticket_opened")
            return {"review_action": None, "p7_next": "p7_gate"}
        if action == "repair_drift":
            return _repair_drift(state, store, fields.get("direction") or "code_from_design")
        cid = act.get("item") or fields.get("ticket")
        if action == "undo_ticket":
            try:
                sha = tickets.undo(store, cid or "")
            except tickets.UndoRefused as e:
                log.log("orchestrator", "P7", f"Cannot undo {cid}: {e}", level="warning")
                return {"review_action": None, "p7_next": "p7_gate", "p7_notice": f"Cannot undo {cid}: {e}"}
            log.log("developer", "P7", f"Undid {cid}: the project is back where it was before the change set "
                    f"({sha[:7]}, a new commit — nothing rewritten); checking the deployment again", kind="ticket_status")
            # the restored version must prove it runs; the re-check is part of the undo, so it carries the ticket
            return {"review_action": None, "ticket": cid, "ticket_stage": "", "p7_next": "deploy",
                    "code_suspect": {}, "test_suspect": {}}
        t = store.load().changes.get(cid or "")
        if t is None or t.state not in tickets.OPEN_STATES:
            log.log("orchestrator", "P7", f"No open ticket {cid!r}", level="warning")
            return {"review_action": None, "p7_next": "p7_gate"}
        if action == "reject_ticket":
            tickets.set_state(store, cid, "rejected", act.get("feedback") or "rejected by the developer")
            log.log("developer", "P7", f"Rejected {cid}", kind="ticket_status")
            if t.kind == "bug" and t.regression_test:
                # never proved by a deployed fix: it would stay in the suite and fail every later deployment
                # (Kaffeekasse run 2026-12-04: TST-315 of the rejected CR-009 blocked the fix of CR-010 in P5)
                _drop_regression(store, Path(state["project_root"]), cid, t.regression_test, f"{cid} was rejected")
                log.log("orchestrator", "P7", f"Removed {t.regression_test}, the regression test of the rejected "
                        f"{cid}", kind="ticket_status")
            return {"review_action": None, "p7_next": "p7_gate"}
        if action != "work_ticket":
            return {"review_action": None, "p7_next": "p7_gate"}
        if t.kind == "bug":
            return {"review_action": None, "ticket": cid, "p7_next": "bug_reproduce"}
        if t.kind == "requirement":
            # ADR 0016: the RequirementsAgent finds what the change touches — no target needed
            return {"review_action": None, "ticket": cid, "ticket_answers": [], "p7_next": "ticket_assess",
                    "ticket_origin": "p7_gate"}
        if t.kind == "design" and not t.target:
            return {"review_action": None, "ticket": cid, "p7_next": "design_ticket"}  # ADR 0017
        if t.kind == "design":
            tickets.set_state(store, cid, "fixing", f"change request on {t.target}")
            log.log("orchestrator", "P7", f"Working on {cid}: change request on {t.target}", kind="ticket_status")
            return {"ticket": cid, "p7_next": "change_request", "review_action": {
                "action": "change_earlier", "fields": {"target": t.target}, "feedback": t.text, "origin": "p7_gate"}}
        # code ticket: change the target file with the ticket as the request, then review it in P4
        done = _work_code_ticket(state, store, cid, t, "P7")
        if done is None:
            return {"review_action": None, "p7_next": "p7_gate"}
        return {**done, "p7_next": "code_gate"}

    # ------------------------------------------------------------------ change sets (ADR 0016)
    def ticket_assess(state: EnvState) -> EnvState:
        """Assess a requirement change into a change set: modified, new and removed requirements, questions
        (one round), fundamental or not. The change set is applied as draft requirements and reviewed in P1."""
        log, store, cid = deps.events(state["run_id"]), ArtefactStore(state["project_root"]), state["ticket"]
        model = store.load()
        t = model.changes[cid]
        answered = [Clarification(**a) for a in state.get("ticket_answers") or []]
        request = t.text + (f"\n(The developer points at {t.target}.)" if t.target else "")
        log.log(agent.name, "P7", f"Assessing {cid}: which requirements does it change?", kind="ticket_status")
        res = _with_retry(state, deps, f"assess {cid}", lambda: assess_change(
            agent, model, state["description"], request, answered, tools=ToolContext(state["project_root"])),
            agent=agent.name, phase="P7")
        _log_tools(log, agent.name, "P7", res)
        cs = res.value
        log.log(agent.name, "P7", f"{cid}: {len(cs.changes)} change(s), {len(cs.questions)} question(s)"
                + (" — FUNDAMENTAL: " + cs.reason if cs.fundamental else ""),
                tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached)
        if cs.questions and not answered:
            return {"questions": [q.model_dump() for q in cs.questions], "ticket_next": "ticket_ask"}
        patch, marks, warnings = change_set_patch(model, cs, cid)
        for w in warnings:
            log.log(agent.name, "P7", w, level="warning")
        if not patch.ops:
            tickets.set_state(store, cid, "open", "the assessment found no requirement to change: " + (cs.reason or "—"))
            return {"ticket_next": state.get("ticket_origin") or "p7_gate", "ticket": None}
        try:
            applied = store.apply(patch)
        except PatchError as e:  # an invalid change set never stops the run (live run 2026-12-05): it goes back
            tickets.set_state(store, cid, "open", f"the change set could not be applied: {e}")
            log.log("orchestrator", "P1", f"{cid}: the change set could not be applied ({e}) — the ticket stays open; "
                    "ask again or describe the change differently", level="error")
            return {"ticket_next": state.get("ticket_origin") or "p7_gate", "ticket": None}
        marks = {applied.resolved.get(k, k): v for k, v in marks.items()}
        store.set_status([k for k, v in marks.items() if v != "removed"], "draft")
        seeds = sorted({c.id for c in applied.changes if c.kind != "trace"} | set(marks))
        conflicts = dict(state.get("conflicts") or {})
        for rid in [k for k, v in marks.items() if v != "removed"]:
            try:  # advisory, as for any edit in P1
                found, _ = agent.check(store.load(), rid)
                if found:
                    conflicts[rid] = [c.model_dump() for c in found]
            except LLMError as e:
                log.log(agent.name, "P1", f"Conflict check for {rid} failed: {e}", level="warning")
        conflicts, rnotes, reconciled, _ = reconcile(state, deps, store, conflicts, {},
                                                     [k for k, v in marks.items() if v != "removed"])
        counts = {k: list(marks.values()).count(k) for k in ("changed", "new", "removed")}
        tickets.set_state(store, cid, "fixing", f"change set: {counts['changed']} changed, {counts['new']} new, "
                          f"{counts['removed']} removed" + (f"; fundamental — {cs.reason}" if cs.fundamental else ""),
                          seeds=[x for x in seeds if x in store.load().requirements],  # removed ones live in marks
                          fundamental=cs.fundamental)
        tickets.add_marks(store, cid, marks)
        notes = dict(state.get("review_notes") or {})
        for rid, kind in marks.items():
            notes[rid] = f"{cid} · {kind}: " + next((c.reason for c in cs.changes if c.ref == rid), t.text)[:120]
            if rid in rnotes:
                notes[rid] += " · " + rnotes[rid]
        log.log("orchestrator", "P1", f"{cid}: review the change set in P1", kind="change_request")
        return {"ticket_next": "gate", "ticket_stage": "requirements", "phase": "P1", "conflicts": conflicts,
                "review_notes": notes, "ticket_seeds": seeds, "questions": [], "reconciled": reconciled}

    def ticket_ask(state: EnvState) -> EnvState:
        """The change set's open questions, one at a time (the P1 question screen). Pure interrupt node."""
        reply = interrupt({"gate": "P1.questions", "phase": "P1", "questions": state["questions"], "round": 1,
                           "ticket": state.get("ticket"), "options": ["answer", "skip"]})
        answers = (reply.get("answers") or []) if reply.get("action") == "answer" else []
        new = [{**{k: q.get(k) for k in ("question", "why", "options", "assumption_if_unanswered")},
                "answer": ((answers[i] if i < len(answers) else None) or "").strip() or None}
               for i, q in enumerate(state["questions"])]
        return {"ticket_answers": new, "questions": []}

    # ------------------------------------------------------------------ design change sets (ADR 0017)
    def _view_items(store: ArtefactStore, generated: list[str], view: str, applied=None) -> list[dict]:
        """The diagrams of `view`; with `applied`, only those the applied change touched (one sequence of many)."""
        items = [i for i in p2_items(store.load(), generated) if i["view"] == view]
        if applied is None:
            return items
        touched = {c.id for c in applied.changes} | {(c.after or {}).get("component") for c in applied.changes}
        return [i for i in items if touched & set(i["ids"])]

    def _revise_view(state: EnvState, store: ArtefactStore, view: str, request: str, label: str,
                     use_cases: list[str] | None = None):
        """Revise ONE view as a delta (IDs kept); its diagrams need review again. Returns the applied patch.
        `use_cases` (sequences): only the sequences of those use cases are written."""
        if lean:
            return _revise_design(state, store, request, label)
        log, generated = deps.events(state["run_id"]), state.get("design_generated") or []
        log.log(deps.design.name, "P2", f"Updating {VIEW_TITLES[view]}: {request[:140]}", kind="item_changed")
        r = _with_retry(state, deps, f"update {view}", lambda: deps.design.revise(
            view, store.load(), state["description"], request, None, use_cases=use_cases),
            agent=deps.design.name, phase="P2")
        for w in r.warnings:
            log.log(deps.design.name, "P2", f"{VIEW_TITLES[view]}: {w}", level="warning")
        try:
            applied = store.apply(r.patch)
        except PatchError as e:
            log.log("orchestrator", "P2", f"{VIEW_TITLES[view]}: the update could not be applied: {e}", level="error")
            return None
        if applied.changes:
            ids = [x for i in _view_items(store, generated, view, applied) for x in i["ids"]]
            store.set_status(ids + [c.id for c in applied.changes if c.op == "add" and c.kind != "trace"], "draft")
        log.log(deps.design.name, "P2", f"{label}: {r.patch.summary}", tokens=r.llm.prompt_tokens + r.llm.completion_tokens,
                cached=r.llm.cached)
        return applied

    def _repair(state: EnvState, store: ArtefactStore, label: str) -> list[tuple[str, object]]:
        """Each open consistency finding goes to the view where it is fixed; that view is revised once. Lean mode:
        ONE call over the whole design for all findings, and the agent says for each whose fault it is."""
        generated, model = state.get("design_generated") or [], store.load()
        if lean:
            open_ = _findings(model, generated)
            if not open_:
                return []
            request = ("Fix these consistency findings, each only if the design is at fault; for each one say in "
                       "\"verdicts\" whose fault it is (design / requirement / check) and why, with \"finding\" = "
                       "the key in brackets:\n" + "\n".join(f"- [{f.key}] {f.message}" for f in open_))
            done = _revise_design(state, store, request, f"{label} — consistency")
            return [("design", done)] if done and done.changes else []
        by_view: dict[str, list[str]] = {}
        missing: list[str] = []  # use cases without a sequence: only theirs are written (live run 2026-12-03:
        for f in _findings(model, generated):  # an unscoped repair rewrote every sequence and deleted two)
            if FIXED_IN.get(f.rule) in generated:
                by_view.setdefault(FIXED_IN[f.rule], []).append(f.message)
                if f.rule == "COV-UC":
                    missing += [i for i in f.ids if i in model.use_cases]
        out = []
        for view in [v for v in VIEWS if v in by_view]:
            only = sorted(set(missing)) if view == "sequences" and missing else None
            applied = _revise_view(state, store, view, "Make this view consistent with the rest of the design: "
                                   + "; ".join(by_view[view]), f"{label} — consistency", use_cases=only)
            if applied and applied.changes:
                out.append((view, applied))
        return out

    def _design_change_set(state: EnvState, store: ArtefactStore, view: str | None, request: str,
                           origin_changes: list, label: str) -> dict:
        """After a design change (or for a design ticket): which other views must change? Revise them in order,
        repair what the consistency pass still finds, check the result against the requirements, and record it
        as a design ticket with marks and an impact summary (ADR 0017). Requirements are never edited here."""
        log, generated = deps.events(state["run_id"]), state.get("design_generated") or []
        model = store.load()
        changes_text = "\n".join(f"- {c.op} {c.kind} {c.id}" + (f" ({(c.after or c.before or {}).get('name', '')})"
                                                                 if (c.after or c.before) else "")
                                  for c in origin_changes if c.kind != "trace") or "(see the request)"
        if lean:  # the one-call change already covered every view: record the ticket, nothing more to revise
            proposals, reason, revised = [], "", []
            if view is None and not origin_changes:  # a design ticket without a target: no call was made yet
                # (Kaffeekasse 2026-12-05: "split the service" closed at once as "the DesignAgent changed nothing")
                done = _revise_design(state, store, request, label)
                origin_changes = list(done.changes) if done else []
        else:
            proposals, reason, revised = _assess_and_revise(state, store, model, view, request, changes_text, label)
        return _record_change_set(state, store, view, request, origin_changes, label, proposals, reason, revised)

    def _assess_and_revise(state, store, model, view, request, changes_text, label):
        log, generated = deps.events(state["run_id"]), state.get("design_generated") or []
        findings = [f"{f.rule}: {f.message}" for f in _findings(model, generated)]
        proposals, reason, r = _with_retry(state, deps, "assess the design change", lambda: assess_design_change(
            deps.design, model, view, request, changes_text, findings, tools=ToolContext(state["project_root"])),
            agent=deps.design.name, phase="P2")
        _log_tools(deps.events(state["run_id"]), deps.design.name, "P2", r)
        proposals = [p_ for p_ in proposals if p_.view in generated]
        log.log(deps.design.name, "P2", f"Design change set: {len(proposals)} other view(s) to update"
                + (f" ({', '.join(VIEW_TITLES[p_.view] for p_ in proposals)})" if proposals else "")
                + (f" — {reason}" if reason else ""), tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached,
                kind="impact")
        revised = []
        for p_ in proposals:
            applied = _revise_view(state, store, p_.view, p_.request, label)
            if applied and applied.changes:
                revised.append((p_.view, applied))
        revised += _repair(state, store, label)
        return proposals, reason, revised

    def _record_change_set(state, store, view, request, origin_changes, label, proposals, reason, revised) -> dict:
        log, generated = deps.events(state["run_id"]), state.get("design_generated") or []
        marks = {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                 for c in origin_changes if c.kind != "trace"}
        placed: dict[str, str] = {}
        for _, applied in revised:  # a later view updating a new element (its component) keeps it "new"
            for c in applied.changes:
                if c.kind != "trace" and marks.get(c.id) not in ("new", "removed"):
                    marks[c.id] = {"add": "new", "remove": "removed"}.get(c.op, "changed")
                moved = {(x or {}).get("component") for x in (c.before, c.after)} if c.kind == "design_class" else set()
                for k in moved - {None} if len(moved) > 1 else ():  # a class placed in a component: the component
                    placed.setdefault(k, "changed")  # diagram changed, but not the component's other classes
        upd: dict = {}
        if not revised and not state.get("ticket"):
            return upd  # a change that stays inside its own view: no change set to record
        cid = state.get("ticket") or tickets.open_ticket(store, "design", request, target=view, source="developer")
        if not state.get("ticket"):
            tickets.set_state(store, cid, "fixing", f"design change set from {VIEW_TITLES.get(view, 'a ticket')}")
        tickets.add_marks(store, cid, {**{k: v for k, v in placed.items() if k not in marks}, **marks})
        notes, conflicts = dict(state.get("review_notes") or {}), dict(state.get("design_conflicts") or {})
        for v, applied in revised:  # the requirements check over the whole change set (ADR 0016 §5)
            for i in _view_items(store, generated, v, applied):
                notes[i["key"]] = f"{cid} · updated for: {request[:100]}"
            if lean:
                continue  # the critic reviews the design against the requirements; no extra LLM check here
            try:
                found, _ = check_against_requirements(deps.design, store.load(), v, request)
                for i in _view_items(store, generated, v, applied):
                    if found:
                        conflicts[i["key"]] = found
            except LLMError as e:
                log.log(deps.design.name, "P2", f"Requirement check of {VIEW_TITLES[v]} failed: {e}", level="warning")
        changed_ids = {k for k in marks if k in owners_of(store.load())}
        # the assessment has just looked at every view: within the design nothing more is suspect; the closure
        # still reaches the code files and test modules
        design_ids = {x for i in p2_items(store.load(), generated) for x in i["ids"]}
        prop = _propagate({**state, "ticket": cid, "review_notes": notes}, store, changed_ids, f"{cid}", design_ids)
        total = len(set(owners_of(store.load()).values()))
        views = {v for v, _ in revised} | ({view} if view else set()) | {  # lean: the one call's views
            i["view"] for i in p2_items(store.load(), generated) if set(i["ids"]) & set(marks)}
        summary = (f"{len(marks)} element(s) in {len(views)} view(s) changed; "
                   f"{len((prop.get('code_suspect') or {}))} code file(s) and {len((prop.get('test_suspect') or {}))} "
                   f"test module(s) marked; {max(total - len(marks), 0)} untouched")
        tickets.add_marks(store, cid, {}, impact_summary=summary, impact=sorted(marks))
        log.log("orchestrator", "P2", f"Impact of {cid}: {summary}", kind="impact")
        return {**prop, "review_notes": {**notes, **(prop.get("review_notes") or {})}, "design_conflicts": conflicts,
                "ticket": cid, "ticket_stage": state.get("ticket_stage") or "review", "design_reason": reason or ""}

    # ------------------------------------------------------------------ P3 design critique (ADR 0020)
    def _after_p3() -> str:
        return "code" if deps.code else "end"

    def critique(state: EnvState) -> EnvState:
        """Review the committed design before any code: rule findings first (no LLM), then the DesignCritic with
        its tools. Skipped once P3 is approved, and for tickets that did not come from P3 (they keep ADR 0017's
        consistency pass)."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        upd: dict = {}
        if state.get("p3_ticket"):  # the ticked findings were applied and approved in P2: record, then close
            cid = state["p3_ticket"]
            if cid in store.load().changes:
                tickets.set_state(store, cid, "closed", "applied in P3 and approved in P2")
            upd = {"ticket": None, "ticket_stage": "", "p3_ticket": None, "code_suspect": {}, "test_suspect": {}}
            if lean:  # the applied findings were reviewed in P2: refinement is done, no second LLM review
                log.log(deps.critic.name, "P3", f"{cid}: the applied findings were approved in P2 — refinement done",
                        kind="phase_approved")
                return {**upd, "p3_done": True, "p3_next": _after_p3()}
        if state.get("p3_done") or (state.get("ticket") and not state.get("p3_ticket")):
            return {**upd, "p3_next": _after_p3()}
        model, generated = store.load(), state.get("design_generated") or []
        rules = _findings(model, generated)
        rnd = (state.get("p3_round") or 0) + 1
        applied = state.get("p3_applied") or [] if rnd > 1 else []
        log.log(deps.critic.name, "P3", f"Critique round {rnd}: {len(rules)} rule finding(s); " + (
                f"the critic verifies the {len(applied)} applied finding(s)" if applied else
                "the critic reviews the whole design"), kind="phase_started")
        found, warnings, r = _with_retry(state, deps, "critique the design", lambda: deps.critic.critique(
            model, [f"{f.rule} {'+'.join(f.ids)}: {f.message}" for f in rules],
            tools=None if lean else ToolContext(state["project_root"]), applied=applied,
            touched=state.get("p3_touched") or []),
            agent=deps.critic.name, phase="P3")
        _log_tools(log, deps.critic.name, "P3", r)
        for w in warnings:
            log.log(deps.critic.name, "P3", w, level="warning")
        items = [{"source": "rules", "kind": "inconsistency" if not f.rule.startswith("COV-REQ") else
                  "uncovered_requirement", "view": FIXED_IN.get(f.rule, ""), "elements": list(f.ids),
                  "requirements": [i for i in f.ids if i in model.requirements], "why": f"{f.rule}: {f.message}",
                  "suggestion": ""} for f in rules]
        items += [{"source": "critic", **f.model_dump()} for f in found]
        for n, it in enumerate(items, 1):
            it["key"] = f"F{n}"
        log.log(deps.critic.name, "P3", f"{len(items)} finding(s) in round {rnd}"
                + (": " + "; ".join(f"{i['key']} {i['kind']}" for i in items) if items else " — the design looks sound"),
                tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached, kind="critique")
        return {**upd, "phase": "P3", "p3_round": rnd, "p3_findings": items, "p3_notice": "", "p3_next": "gate"}

    def p3_gate(state: EnvState) -> EnvState:
        """P3 gate: the findings of this round; tick some and apply them, or approve the design as it is."""
        rnd = state.get("p3_round") or 1
        last = rnd >= MAX_P3_ROUNDS  # the last round: what is still open is approved as it is or taken up later
        reply = interrupt({"gate": "P3", "phase": "P3", "round": rnd, "max_rounds": MAX_P3_ROUNDS,
                           "findings": state.get("p3_findings") or [], "notice": state.get("p3_notice") or (
                               f"Round {rnd} of {MAX_P3_ROUNDS}: approve the design, or open a ticket in P7 for "
                               "what is still open." if last and state.get("p3_findings") else ""),
                           "options": [*([] if last else ["apply"]), "approve", "reject",
                                       *(["change_earlier"] if deps.change else [])]})
        action = reply.get("action")
        if action == "reject":
            return {"outcome": "rejected", "p3_next": "rejected"}
        if action == "change_earlier":  # ask for a change: the ChangeAnalyst decides where it starts (ADR 0030)
            return {"review_action": {**reply, "origin": "p3_gate"}, "p3_next": "change_request"}
        if action == "apply" and not last:
            return {"review_action": reply, "p3_next": "apply"}
        deps.events(state["run_id"]).log("developer", "P3", f"Design approved after {state.get('p3_round') or 1} "
                                         "critique round(s)", kind="phase_approved")
        return {"p3_done": True, "review_action": None, "p3_next": _after_p3()}

    def p3_apply(state: EnvState) -> EnvState:
        """Apply the ticked findings the way a developer's diagram change is applied in P2 (ADR 0017): first the
        view(s) the findings name are revised as deltas (IDs survive), then the design change set brings every other
        view in line, runs the consistency pass and the requirements check. Findings without a view go to the change
        set over the whole design. Recorded as one design ticket; P2 reviews the changed diagrams."""
        act, log = state.get("review_action") or {}, deps.events(state["run_id"])
        picked = [f for f in state.get("p3_findings") or [] if f["key"] in set(act.get("items") or [])]
        if not picked:
            return {"review_action": None, "p3_notice": "Tick at least one finding to apply, or approve the design.",
                    "p3_next": "gate"}
        comment = (act.get("feedback") or "").strip()

        def request_for(found: list[dict]) -> str:
            lines = [f"- {f['kind']}{' in ' + f['view'] if f['view'] else ''}: {f['why']}"
                     + (f" → {f['suggestion']}" if f.get("suggestion") else "")
                     + (f" (about {', '.join(f['elements'] + f['requirements'])})"
                        if f['elements'] or f['requirements'] else "") for f in found]
            return ("Apply these design review findings (P3), and only these:\n" + "\n".join(lines)
                    + (f"\nThe developer adds: {comment}" if comment else ""))

        keys = ", ".join(f["key"] for f in picked)
        request = request_for(picked)
        log.log("developer", "P3", f"Apply {len(picked)} finding(s): {keys}", kind="review")
        store, generated = ArtefactStore(state["project_root"]), state.get("design_generated") or []
        cid = tickets.open_ticket(store, "design", request, source="developer")
        tickets.set_state(store, cid, "fixing", f"P3 round {state.get('p3_round') or 1}: findings {keys}")
        st = {**state, "ticket": cid}
        changes, first = [], None
        if lean:  # ONE call applies every picked finding to the whole design
            done = _revise_design(st, store, request, f"{cid} (P3 {keys})")
            changes = list(done.changes) if done else []
            if changes:
                tickets.add_marks(store, cid, {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                                               for c in changes if c.kind != "trace"})
                upd = _record_change_set(st, store, None, request, changes, f"{cid} (P3 {keys})", [], "", [])
            else:
                upd = {}
            picked_views: list[str] = []
        else:
            picked_views = [v for v in VIEWS if v in generated and any(f["view"] == v for f in picked)]
        for view in picked_views:
            applied = _revise_view(st, store, view, request_for([f for f in picked if f["view"] == view]),
                                   f"{cid} (P3 {keys})")
            if applied and applied.changes:
                changes += applied.changes
                first = first or view
        if lean:
            pass
        elif changes or any(not f["view"] for f in picked):
            upd = _design_change_set(st, store, first, request, changes, f"{cid} (P3 {keys})")
        else:
            upd = {}
        if not changes and not upd.get("code_suspect") and not (upd.get("review_notes") or {}):
            tickets.set_state(store, cid, "rejected", "the DesignAgent changed nothing for these findings")
            return {"review_action": None, "p3_next": "gate",
                    "p3_notice": "The DesignAgent changed nothing for these findings — say in the comment what to "
                                 "change and apply again, or approve the design."}
        touched = sorted({c.id for c in changes} | set(store.load().changes[cid].marks))
        return {**upd, "ticket": cid, "phase": "P2", "p3_ticket": cid, "review_action": None, "design_next": "",
                "outcome": "", "p3_next": "design_gate", "p3_applied": picked, "p3_touched": touched}

    def design_ticket(state: EnvState) -> EnvState:
        """A P7 design ticket without a target (ADR 0017): the DesignAgent decides which views change, as a design
        change set over the whole design; the developer reviews the marked diagrams in P2 and goes forward."""
        store, cid = ArtefactStore(state["project_root"]), state["ticket"]
        t = store.load().changes[cid]
        tickets.set_state(store, cid, "fixing", "design change set over the whole design")
        upd = _design_change_set(state, store, None, t.text, [], cid)
        if not store.load().changes[cid].impact:  # nothing changed: no empty P2 review (live run 2026-12-03)
            why = (upd.get("design_reason") or "no view needs to change").strip()
            tickets.set_state(store, cid, "open", f"the DesignAgent changed nothing: {why}")
            deps.events(state["run_id"]).log(deps.design.name, "P7", f"{cid}: no design change — {why[:300]}",
                                             kind="ticket_status")
            return {**{k: v for k, v in upd.items() if k not in ("ticket", "ticket_stage")}, "ticket": None,
                    "ticket_stage": "", "phase": "P7",
                    "p7_notice": f"{cid} changed nothing in the design: {why[:400]} — reject it to close it, or open a "
                                 "ticket on a specific diagram or requirement."}
        return {**upd, "ticket": cid, "phase": "P2", "ticket_stage": "review"}

    def _ticket_impact(state: EnvState, store: ArtefactStore) -> dict:
        """After the change set is approved: the FULL impact of the changed requirements (ADR 0016), recorded on
        the ticket and marked in every artefact; the developer then reviews only what is marked."""
        log, cid, root = deps.events(state["run_id"]), state["ticket"], Path(state["project_root"])
        model = store.load()
        t = model.changes[cid]
        code_root = root / CODE_DIR
        structure = deps.code.adapter.extract_structure(code_root) if deps.code and code_root.exists() else None
        seeds = set(state.get("ticket_seeds") or t.seeds) & set(owners_of(model))
        imp = impact_closure(model, seeds, structure)
        files = sorted(imp.code_files)
        mods = sorted(requirement_module(r) for r in imp.test_modules if (root / TEST_DIR / requirement_module(r)).exists())
        summary = (f"{len(imp.elements)} element(s), {len(files)} code file(s), {len(mods)} test module(s) affected; "
                   f"{imp.untouched} untouched")
        upd = _propagate(state, store, seeds, f"{cid}")
        tickets.add_marks(store, cid, {}, impact=sorted(imp.elements) + [f"{CODE_DIR}/{f}" for f in files]
                          + [f"{TEST_DIR}/{m}" for m in mods], impact_summary=summary)
        log.log("orchestrator", "P1", f"Impact of {cid}: {summary}" + (" — a fundamental change: the affected views "
                "are rebuilt" if t.fundamental else ""), kind="impact")
        return {**upd, "ticket_stage": "design"}

    def _rebuild_views(state: EnvState, store: ArtefactStore) -> dict:
        """A fundamental change (ADR 0016): rebuild every affected view in order, as a delta (IDs survive); what
        a rebuilt view changes marks the views after it."""
        log, cid = deps.events(state["run_id"]), state["ticket"]
        t = store.load().changes[cid]
        changed = "\n".join(requirement_text(store.load(), r) for r in t.seeds if r in store.load().requirements)
        upd: dict = {}
        for view in VIEWS:
            st = {**state, **upd}
            items = [i for i in p2_items(store.load(), st.get("design_generated") or []) if i["view"] == view]
            if not any(i["status"] == "suspect" for i in items):
                continue
            log.log(deps.design.name, "P2", f"Rebuilding {VIEW_TITLES[view]} for {cid}", kind="item_changed")
            r = _with_retry(state, deps, f"rebuild {view}", lambda: deps.design.revise(
                view, store.load(), state["description"], f"Requirement change {cid}: {t.text}\n"
                f"The changed requirements:\n{changed}\nRebuild this view so it fits them.", None),
                agent=deps.design.name, phase="P2")
            try:
                applied = store.apply(r.patch)
            except PatchError as e:
                log.log("orchestrator", "P2", f"{VIEW_TITLES[view]}: the rebuild could not be applied: {e}", level="error")
                continue
            ids = [x for i in items for x in i["ids"]]
            store.set_status(ids + [c.id for c in applied.changes if c.op == "add" and c.kind != "trace"], "draft")
            tickets.add_marks(store, cid, {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                                           for c in applied.changes if c.kind != "trace"})
            notes = dict(st.get("review_notes") or {})
            for i in items:
                notes[i["key"]] = f"{cid} · rebuilt: {r.patch.summary}"
            upd["review_notes"] = notes
            if applied.changes:
                upd.update(_propagate({**st, **upd}, store, _changed_ids(applied), f"{cid} rebuild of {VIEW_TITLES[view]}",
                                      set(ids)))
            log.log(deps.design.name, "P2", r.patch.summary, tokens=r.llm.prompt_tokens + r.llm.completion_tokens,
                    cached=r.llm.cached)
        return upd

    # ------------------------------------------------------------------ P7 bugs: reproduce first (ADR 0015)
    def _requirement_of(model, t) -> str | None:
        if t.target in model.requirements:
            return t.target
        return next((s for s in t.seeds if s in model.requirements), None)

    def _regression_path(root: Path, cid: str) -> Path:
        return root / TEST_DIR / REGRESSION_DIR / f"test_{cid.lower().replace('-', '_')}.py"

    def _drop_regression(store: ArtefactStore, root: Path, cid: str, tid: str, reason: str) -> None:
        """A ticket's regression test that never proved a fix goes: its file, its TestCase and its traces."""
        _regression_path(root, cid).unlink(missing_ok=True)
        if tid not in store.load().tests:
            return
        store.apply(ModelPatch(agent="orchestrator", phase="P7", summary=f"drop {tid}", ops=[
            *[ModelOp(op="unlink", kind="trace", id=tr.source, reason=reason,
                      fields={"target": tr.target, "type": tr.type}) for tr in store.load().traces if tr.source == tid],
            ModelOp(op="remove", kind="test_case", id=tid, reason=reason)]))

    def _not_reproduced(store: ArtefactStore, root: Path, cid: str, tid: str, case, output: str, log) -> EnvState:
        """The regression test passes (or does not run): it and its TestCase go, the ticket goes back with a
        request for detail — no fix is attempted on a guess."""
        _drop_regression(store, root, cid, tid, "did not reproduce the bug")
        why = "the regression test passes on the current code" if case else \
            "the regression test did not run:\n" + output.strip()[-1500:]
        tickets.set_state(store, cid, "cannot_reproduce", f"{why}\n— describe the steps and the expected result")
        log.log("orchestrator", "P7", f"{cid} could not be reproduced: {why}", level="warning", kind="ticket_status")
        return {"bug_next": "p7_gate", "phase": "P7", "ticket": None}

    def bug_reproduce(state: EnvState) -> EnvState:
        """Write ONE regression test from the bug report and run it. Red = reproduced → fix. Green = the bug is
        not reproduced → back to the developer, and no fix is attempted on a guess."""
        log, store, cid = deps.events(state["run_id"]), ArtefactStore(state["project_root"]), state["ticket"]
        model, root = store.load(), Path(state["project_root"])
        t = model.changes[cid]
        log.log(deps.tests.name, "P7", f"Reproducing {cid}: writing a regression test", kind="ticket_status")
        reg = _with_retry(state, deps, f"reproduce {cid}", lambda: deps.tests.regression(
            model, cid, t.text, t.evidence, _requirement_of(model, t), api=web_api(root / CODE_DIR)),
            agent=deps.tests.name, phase="P7")
        for w in reg.warnings:
            log.log(deps.tests.name, "P7", w, level="warning")
        tid = store.apply(reg.patch).resolved["$reg"]
        path = _regression_path(root, cid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(regression_file(tid, reg.name, cid, reg.body, reg.imports), encoding="utf-8")
        run = run_tests(root, paths=[path.relative_to(root).as_posix()])  # alone: other modules cannot stop it
        case = next((c for c in run.cases if c.tst == tid), None)
        if case is None or case.outcome == "passed":
            return _not_reproduced(store, root, cid, tid, case, run.output, log)
        tickets.set_state(store, cid, "reproduced", f"{tid} fails: {case.message[:200]}", regression_test=tid,
                          evidence=(t.evidence + "\n\n" if t.evidence else "") + case.message[:2000])
        log.log("orchestrator", "P7", f"{cid} reproduced: {tid} fails on the current code", kind="ticket_status",
                tokens=reg.llm.prompt_tokens + reg.llm.completion_tokens, cached=reg.llm.cached)
        return {"bug_next": "bug_fix", "fix_rounds": 0, "phase": "P7"}

    def _agent_bug_fix(state: EnvState, store: ArtefactStore, cid: str, t, tid: str, rnd: int, before: dict) -> EnvState:
        """A reproduced bug fixed by the RepairAgent (ADR 0028): it sees the failing regression test and every file,
        changes the code and runs the tests itself; the regression test itself stays as written."""
        log, root, model = deps.events(state["run_id"]), Path(state["project_root"]), store.load()
        reg = next((rel for x, rel in test_ids_in_files(root).items() if x == tid), None)
        save_before_repair(root)
        group = {"key": cid, "rid": None, "tests": [tid], "count": 1, "regression": True,
                 "failure": f"{cid}: {t.text}\nThe regression test {tid} reproduces it and fails:\n{t.evidence}\n"
                            "(If this regression test itself checks something the requirement and the bug report do "
                            "not say, do not change it: report it as wrong_regression_test.)"}
        group["output"] = group["failure"]  # the agent is shown the output: it must carry the hint too
        entry, _ = _agent_round(state, "P7", [group], [], [], protect={reg} if reg else set())
        close_round(root)
        wrong = next((g for g in entry["groups"] if g.get("classification") == "WRONG_REGRESSION_TEST"), None)
        if wrong and not any(h.note.startswith("regression test corrected") for h in t.history):
            # the RepairAgent says the regression test itself is wrong: it is corrected once (by the TestAgent,
            # without the code), must still fail on the current code, and the fix goes on; its code changes go back
            undo_repair(root)
            log.log(deps.repair.name, "P7", f"{cid}: the regression test {tid} itself is wrong — {wrong['explanation']}",
                    kind="ticket_status")
            from types import SimpleNamespace
            return _correct_regression(state, store, root, cid, SimpleNamespace(
                explanation=wrong["explanation"], fix="Correct the test so it checks exactly what the requirement "
                "and the bug report say, through the app's real public interface."), log)
        after = {c.tst: c.outcome for c in run_tests(root).cases if c.tst}
        broke = sorted(x for x, o in before.items() if o == "passed" and after.get(x) != "passed")
        files = [f for f in entry["changed"] if f.startswith(f"{CODE_DIR}/")]
        if after.get(tid) == "passed" and not broke and files:
            rels = [f.removeprefix(f"{CODE_DIR}/") for f in files]
            tickets.set_state(store, cid, "verified", f"{tid} passes and no other test broke; changed {', '.join(rels)}")
            log.log("orchestrator", "P7", f"{cid} fixed in {', '.join(rels)}: {tid} passes, no regression — review "
                    "in P4", kind="ticket_status")
            notes = dict(state.get("review_notes") or {})
            for rel in rels:
                notes[rel] = f"fixed for {cid}: {entry.get('summary') or ''}"[:160]
            approvals = {k: v for k, v in (state.get("code_approvals") or {}).items() if k not in rels}
            return {"bug_next": "code_gate", "phase": "P4", "fix_rounds": rnd, "review_notes": notes,
                    "code_approvals": approvals, "code_summary": _code_checks(state, dict(state.get("code_summary") or {}))}
        if entry.get("design_tickets") or entry.get("tickets"):
            opened = ", ".join(entry["design_tickets"] + entry["tickets"])
            tickets.set_state(store, cid, "open", f"needs a decision first: {opened} — {entry.get('summary') or ''}")
            return {"bug_next": "p7_gate", "ticket": None}
        why = f"{tid} still fails" if after.get(tid) != "passed" else f"the fix broke {', '.join(broke)}" if broke \
            else "nothing in the code changed"
        if broke or after.get(tid) != "passed":
            undo_repair(root)  # a fix that did not work never stays in the code
        log.log("orchestrator", "P7", f"Fix attempt {rnd} for {cid} did not work: {why}", level="warning",
                kind="ticket_status")
        if rnd >= MAX_FIX_ROUNDS:
            tickets.set_state(store, cid, "reproduced", f"{MAX_FIX_ROUNDS} fix attempts did not work: {why}")
            return {"bug_next": "p7_gate", "fix_rounds": rnd, "ticket": None}
        return {"bug_next": "bug_fix", "fix_rounds": rnd}

    def bug_fix(state: EnvState) -> EnvState:
        """Fix a reproduced bug: the FailureAnalyst locates it from the failing test, the CodeAgent changes that
        one file, then the regression test must pass and every test that passed before must still pass. The
        developer then reviews the changed file in P4 and the change goes forward to a deployment."""
        log, store, cid = deps.events(state["run_id"]), ArtefactStore(state["project_root"]), state["ticket"]
        model, root = store.load(), Path(state["project_root"])
        t, rnd = model.changes[cid], (state.get("fix_rounds") or 0) + 1
        before = {c.tst: c.outcome for c in run_tests(root).cases if c.tst}
        tid = t.regression_test
        # what earlier attempts decided and what came of it: without it the same prompt gave the same (cached)
        # answer and the same failed fix twice (Kaffeekasse run 2026-12-04, 4 s per "attempt")
        earlier = "\n".join(f"- {h.note}" for h in t.history if h.state in ("fixing", "reproduced")
                            and h.note.startswith(("attempt ", "regression test corrected")))
        tickets.set_state(store, cid, "fixing", f"fix attempt {rnd} of {MAX_FIX_ROUNDS}")
        if deps.repair is not None:
            return _agent_bug_fix(state, store, cid, t, tid, rnd, before)
        analysis, frames, r = _with_retry(state, deps, f"analyse {cid}", lambda: deps.failure.analyse(
            model, root, f"{cid}: {t.text}\nThe regression test {tid} fails:\n{t.evidence}", "P7", output=t.evidence,
            tools=ToolContext(root, run_output={"tests": t.evidence or ""}), verdicts=earlier),
            agent=deps.failure.name, phase="P7")
        _log_tools(log, deps.failure.name, "P7", r)
        log.log(deps.failure.name, "P7", f"{analysis.classification}: {analysis.explanation}"
                + (f" → {analysis.file}: {analysis.fix}" if analysis.file else ""),
                tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached, kind="repair_round")
        corrected = any(h.note.startswith("regression test corrected") for h in t.history)
        if analysis.classification == "TEST_BUG" and not corrected:
            return _correct_regression(state, store, root, cid, analysis, log)
        if analysis.classification in ("SPEC_AMBIGUITY", "TEST_BUG") or not analysis.file:
            tickets.set_state(store, cid, "open", f"{analysis.classification}: {analysis.explanation}")
            return {"bug_next": "p7_gate", "ticket": None}
        code_root = root / CODE_DIR
        kept = {p: p.read_text(encoding="utf-8") for p in code_root.rglob("*.py") if "__pycache__" not in p.parts}
        owner = {deps.code.adapter.module_of(model, eid): eid for eid in [*model.enums, *model.classes]}
        cls, feedback = owner.get(analysis.file), f"Bug {cid}: {t.text}\nCause: {analysis.explanation}\nFix: {analysis.fix}"
        if cls in model.classes and model.classes[cls].operations:
            source, warnings, _ = _with_retry(state, deps, f"fix {analysis.file}", lambda: deps.code.change_class(
                model, cls, (code_root / analysis.file).read_text(encoding="utf-8"), feedback),
                agent=deps.code.name, phase="P7")
            for w in warnings:
                log.log(deps.code.name, "P7", w, level="warning")
            (code_root / analysis.file).write_text(source, encoding="utf-8")
            _design_gap_ticket(store, model, root, analysis.file, f"The fix for {cid} in {analysis.file}", "P7", log)
        else:
            out = CodeResult(files={})
            _with_retry(state, deps, f"fix {analysis.file}", lambda: deps.code.entrypoint(
                model, out, feedback, current=glue_files(code_root, set(deps.code.adapter.scaffold(model)))),
                agent=deps.code.name, phase="P7")
            for rel, content in out.files.items():
                (code_root / rel).parent.mkdir(parents=True, exist_ok=True)
                (code_root / rel).write_text(content, encoding="utf-8")
        unchanged = all(p.read_text(encoding="utf-8") == text for p, text in kept.items() if p.exists())
        cases = {c.tst: c for c in run_tests(root).cases if c.tst} if not unchanged else {}
        after = {x: c.outcome for x, c in cases.items()}
        broke = sorted(x for x, o in before.items() if o == "passed" and after.get(x) != "passed")
        if not unchanged and after.get(tid) == "passed" and not broke:
            tickets.set_state(store, cid, "verified", f"{tid} passes and no other test broke; {analysis.file} changed")
            log.log("orchestrator", "P7", f"{cid} fixed in {analysis.file}: {tid} passes, no regression — review the "
                    "file in P4", kind="ticket_status")
            notes = dict(state.get("review_notes") or {})
            notes[analysis.file] = f"fixed for {cid}: {analysis.fix}"[:160]
            approvals = {k: v for k, v in (state.get("code_approvals") or {}).items() if k != analysis.file}
            return {"bug_next": "code_gate", "phase": "P4", "fix_rounds": rnd, "review_notes": notes,
                    "code_approvals": approvals, "code_summary": _code_checks(state, dict(state.get("code_summary") or {}))}
        still = f"{tid} still fails: " + (cases[tid].message if tid in cases else "it did not run")[:600]
        if unchanged:
            outcome = f"the CodeAgent changed nothing in {analysis.file}"
        elif broke:
            # worse: the next attempt starts from the code that was deployed (as a P5 round that made it worse)
            for p in code_root.rglob("*.py"):
                if "__pycache__" not in p.parts and p not in kept:
                    p.unlink()
            for p, text in kept.items():
                if not p.exists() or p.read_text(encoding="utf-8") != text:
                    p.write_text(text, encoding="utf-8")
            outcome = f"PUT BACK — its change is NOT in the code any more: it broke {', '.join(broke)}"
        else:
            # no test that passed broke: the change stays, the next attempt builds on it. Kaffeekasse run
            # 2026-12-04: attempt 1 fixed the page, was put back, and attempt 2 (assuming it kept) fixed the rest
            outcome = f"KEPT in the code (no passing test broke), but {still}"
        tickets.set_state(store, cid, "fixing", f"attempt {rnd}: {analysis.classification} — {analysis.explanation[:400]}"
                          f" → {analysis.file}: {analysis.fix[:300]} — did not work; {outcome}")
        log.log("orchestrator", "P7", f"Fix attempt {rnd} for {cid} did not work; {outcome[:300]}",
                level="warning", kind="ticket_status")
        why = outcome
        if rnd >= MAX_FIX_ROUNDS:
            store.reset((CODE_DIR,))  # kept attempts are not deployed: the code goes back to the deployed version
            tickets.set_state(store, cid, "reproduced", f"{MAX_FIX_ROUNDS} fix attempts did not work: {why} — the code "
                              "is back to the deployed version")
            return {"bug_next": "p7_gate", "fix_rounds": rnd, "ticket": None}
        return {"bug_next": "bug_fix", "fix_rounds": rnd}

    def _correct_regression(state: EnvState, store: ArtefactStore, root: Path, cid: str, analysis, log) -> EnvState:
        """The analyst says the regression test itself is wrong (TEST_BUG): the TestAgent corrects that one test in
        place, still without seeing the code, and it must fail again on the current code — then the fix goes on.
        Once per ticket; it is not a fix attempt. Kaffeekasse run 2026-12-04: the test built its own TestClient,
        the app's database never existed, and two right fixes were thrown away because the test could not pass."""
        model = store.load()
        t, path = model.changes[cid], _regression_path(root, cid)
        tid = t.regression_test
        src = path.read_text(encoding="utf-8")
        instruction = f"{analysis.explanation}\n{analysis.fix}".strip()
        tf = _with_retry(state, deps, f"correct {tid}", lambda: deps.tests.fix_tests(
            model, _requirement_of(model, t) or "", src, [tid], instruction, api=web_api(root / CODE_DIR)),
            agent=deps.tests.name, phase="P7")
        for w in tf.warnings:
            log.log(deps.tests.name, "P7", w, level="warning")
        new = replace_test_body(add_imports(src, tf.imports), tid, tf.bodies[tid]) if tid in tf.bodies else None
        if new is None:
            tickets.set_state(store, cid, "open", f"TEST_BUG: {analysis.explanation} — the TestAgent could not "
                              f"correct {tid}")
            return {"bug_next": "p7_gate", "ticket": None}
        path.write_text(new, encoding="utf-8")
        run = run_tests(root, paths=[path.relative_to(root).as_posix()])
        case = next((c for c in run.cases if c.tst == tid), None)
        if case is None or case.outcome == "passed":
            return _not_reproduced(store, root, cid, tid, case, run.output, log)
        tickets.set_state(store, cid, "reproduced", f"regression test corrected ({analysis.explanation[:300]}): "
                          f"{tid} now fails with: {case.message[:300]}", evidence=case.message[:2000])
        log.log(deps.tests.name, "P7", f"{cid}: {tid} corrected and still fails on the current code: "
                f"{case.message[:200]}", kind="ticket_status")
        return {"bug_next": "bug_fix", "fix_rounds": state.get("fix_rounds") or 0}

    def commit_p6(state: EnvState) -> EnvState:
        """Only reached when the app runs and every generated test passes (no "ship anyway": a red app is never
        deployed). Every ticket being fixed is done now: its change is in a deployment that passes (ADR 0015)."""
        store, log = ArtefactStore(state["project_root"]), deps.events(state["run_id"])
        sha = _commit(state, store, "P6", [], "deployment")
        log.log("orchestrator", "P6", f"Deployment approved and committed ({sha[:7]}) — the app runs and every "
                "generated test passes; maintenance continues with tickets (P7)", kind="deployed")
        done = []
        for cid, t in store.load().changes.items():
            if t.state in ("fixing", "verified"):
                tickets.set_state(store, cid, "closed", f"deployed and passing ({sha[:7]})", commit=sha)
                log.log("orchestrator", "P7", f"Closed {cid}: its change is deployed and every check passes",
                        kind="ticket_status")
                done.append(cid)
        if done:
            _commit(state, store, "P7", done, "close " + ", ".join(done), ticket=", ".join(done))
        return {"deploy_commit": sha, "phase": "P7", "ticket": None, "ticket_stage": "", "shipped_bug": None,
                "repair_rounds": 0, "repairs": [], "p7_notice": ""}

    g = StateGraph(EnvState)
    # every node (gates and commits too, not only the LLM work) runs in the scope of the ticket being worked on,
    # so each event it logs carries the ticket's ID and the ticket's story in P7 is complete
    _add_node = g.add_node
    g.add_node = lambda name, fn: _add_node(name, _ticket_scoped(fn))
    guarded = ["clarify", "draft", "p1_apply"]  # work nodes that call an LLM: failures go to the llm_error gate
    nodes = [("clarify", clarify), ("ask", ask), ("draft", draft), ("draft_error", draft_error), ("gate", gate),
             ("p1_apply", p1_apply), ("commit_p1", commit_p1), ("rejected", rejected), ("llm_error", llm_error)]
    if deps.design:
        guarded += ["design", "design_apply", "change_request", "ticket_assess"]
        nodes += [("design", design), ("design_error", design_error), ("design_gate", design_gate),
                  ("design_apply", design_apply), ("commit_p2", commit_p2), ("change_request", change_request)]
    if deps.design and deps.critic:
        guarded += ["critique", "p3_apply"]  # nodes added below; listed here so llm_error can retry them
    if deps.code:
        guarded += ["code", "code_apply"]
    if deps.code and deps.tests:
        guarded += ["tests", "tests_repair", "test_apply"]
    if deps.code and deps.tests and deps.deploy_mode:
        guarded += ["deploy_repair", "p7_apply", "bug_reproduce", "bug_fix", "design_ticket"]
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
                            "change_request" if (s.get("review_action") or {}).get("action") == "change_earlier" else
                            "p1_apply" if s.get("review_action") else "draft",
                            ["p1_apply", "rejected", "draft", *(["change_request"] if deps.design else [])])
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
    g.add_conditional_edges("design_gate", lambda s: "change_request" if (s.get("review_action") or {}).get("action") == "change_earlier" else "rejected" if s.get("outcome") == "rejected" else
                            "design_apply" if s.get("review_action") else "design",
                            ["change_request", "design_apply", "rejected", "design"])
    full = bool(deps.code and deps.tests and deps.deploy_mode)  # the P7 queue, design tickets and bugs exist
    gates = ["gate", "design_gate"] + (["p3_gate"] if deps.critic else []) + (["code_gate"] if deps.code else []) + \
        (["test_gate"] if deps.code and deps.tests else []) + (["deploy_gate", "p7_gate"] if full else [])
    back = [*gates, "design", "ticket_assess"] + (["design_ticket", "bug_reproduce"] if full else [])
    g.add_conditional_edges("change_request", _or_error(lambda s: s.get("back_to") or "gate"), [*back, "llm_error"])
    g.add_node("ticket_assess", _guarded("ticket_assess", ticket_assess))
    g.add_node("ticket_ask", ticket_ask)
    g.add_edge("ticket_ask", "ticket_assess")
    if not (deps.code and deps.tests and deps.deploy_mode):  # no P7 queue: a change set returns to P1 or P2
        g.add_conditional_edges("ticket_assess", _or_error(lambda s: s.get("ticket_next") or s.get("ticket_origin")
                                                           or "design_gate"), ["ticket_ask", *gates, "llm_error"])
    g.add_conditional_edges("design_apply", _or_error(lambda s: {"commit": "commit_p2", "design": "design",
                                                                 "ticket_assess": "ticket_assess"}.get(
        s.get("design_next"), "design_gate")), ["commit_p2", "design", "design_gate", "ticket_assess", "llm_error"])
    after_p2 = "critique" if deps.critic else ("code" if deps.code else END)
    if deps.critic:
        g.add_node("critique", _guarded("critique", critique))
        g.add_node("p3_gate", p3_gate)
        g.add_node("p3_apply", _guarded("p3_apply", p3_apply))
        nxt = {"gate": "p3_gate", "code": "code" if deps.code else END, "end": END}
        g.add_conditional_edges("critique", _or_error(lambda s: nxt[s.get("p3_next") or "gate"]),
                                list(dict.fromkeys([*nxt.values(), "llm_error"])))
        g.add_conditional_edges("p3_gate", lambda s: {"apply": "p3_apply", "rejected": "rejected",
                                                      "change_request": "change_request"}.get(
            s.get("p3_next"), nxt["code"]), list(dict.fromkeys(["p3_apply", "rejected", "change_request", nxt["code"]])))
        g.add_conditional_edges("p3_apply", _or_error(lambda s: {"design_gate": "design_gate"}.get(
            s.get("p3_next"), "p3_gate")), ["design_gate", "p3_gate", "llm_error"])
    if not deps.code:
        g.add_edge("commit_p2", after_p2)
        return g.compile(checkpointer=checkpointer)
    g.add_node("code", _guarded("code", code))
    g.add_node("code_gate", code_gate)
    g.add_node("code_apply", _guarded("code_apply", code_apply))
    g.add_node("commit_p4", commit_p4)
    g.add_edge("commit_p2", after_p2)
    g.add_conditional_edges("code", _or_error(lambda s: "code_gate"), ["code_gate", "llm_error"])
    g.add_conditional_edges("code_gate", lambda s: "change_request" if (s.get("review_action") or {}).get("action") == "change_earlier" else "rejected" if s.get("outcome") == "rejected" else
                            "code_apply" if s.get("review_action") else "code",
                            ["change_request", "code_apply", "rejected", "code"])
    g.add_conditional_edges("code_apply", _or_error(lambda s: "commit_p4" if s.get("outcome") == "approved" else
                                                    "code_gate"), ["commit_p4", "code_gate", "llm_error"])
    if not deps.tests:
        g.add_edge("commit_p4", END)
        return g.compile(checkpointer=checkpointer)
    g.add_node("tests", _guarded("tests", tests))
    g.add_node("tests_repair", _guarded("tests_repair", tests_repair))
    g.add_node("test_gate", test_gate)
    g.add_node("test_apply", _guarded("test_apply", test_apply))
    g.add_node("commit_p5", commit_p5)
    g.add_edge("commit_p4", "tests")
    for node in ("tests", "tests_repair"):  # failing tests are repaired on their own first (ADR 0026)
        g.add_conditional_edges(node, _or_error(lambda s: s.get("test_next") or "test_gate"),
                                ["tests_repair", "test_gate", "llm_error"])
    g.add_conditional_edges("test_gate", lambda s: "change_request" if (s.get("review_action") or {}).get("action") == "change_earlier" else "rejected" if s.get("outcome") == "rejected" else
                            "tests_repair" if s.get("outcome") == "repair" else
                            "test_apply" if s.get("review_action") else "tests",
                            ["change_request", "test_apply", "rejected", "tests_repair", "tests"])
    g.add_conditional_edges("test_apply", _or_error(lambda s: "commit_p5" if s.get("outcome") == "approved" else
                                                    "test_gate"), ["commit_p5", "test_gate", "llm_error"])
    if not deps.deploy_mode:
        g.add_edge("commit_p5", END)
        return g.compile(checkpointer=checkpointer)
    g.add_node("deploy", deploy)
    g.add_node("deploy_gate", deploy_gate)
    g.add_node("deploy_repair", _guarded("deploy_repair", deploy_repair))
    g.add_conditional_edges("deploy_repair", _or_error(lambda s: "deploy"), ["deploy", "llm_error"])
    g.add_node("commit_p6", commit_p6)
    g.add_edge("commit_p5", "deploy")
    g.add_conditional_edges("deploy", lambda s: s.get("deploy_next") or "deploy_gate", ["deploy_repair", "deploy_gate"])
    g.add_conditional_edges("deploy_gate", lambda s: "change_request" if (s.get("review_action") or {}).get("action") == "change_earlier" else {"approved": "commit_p6", "rejected": "rejected", "repair": "deploy_repair"}.get(
        s.get("outcome"), "deploy"), ["change_request", "commit_p6", "rejected", "deploy", "deploy_repair"])
    g.add_node("p7_gate", p7_gate)
    g.add_node("p7_apply", _guarded("p7_apply", p7_apply))
    g.add_edge("commit_p6", "p7_gate")
    g.add_edge("p7_gate", "p7_apply")
    g.add_conditional_edges("p7_apply", _or_error(lambda s: s.get("p7_next") or "p7_gate"),
                            ["p7_gate", "change_request", "code_gate", "bug_reproduce", "ticket_assess",
                             "design_ticket", "deploy", "llm_error"])
    g.add_node("design_ticket", _guarded("design_ticket", design_ticket))
    g.add_conditional_edges("design_ticket", _or_error(lambda s: "p7_gate" if s.get("phase") == "P7" else "design_gate"),
                            ["design_gate", "p7_gate", "llm_error"])
    g.add_conditional_edges("ticket_assess", _or_error(lambda s: s.get("ticket_next") or s.get("ticket_origin")
                                                       or "p7_gate"), ["ticket_ask", *gates, "llm_error"])
    g.add_node("bug_reproduce", _guarded("bug_reproduce", bug_reproduce))
    g.add_node("bug_fix", _guarded("bug_fix", bug_fix))
    for node in ("bug_reproduce", "bug_fix"):
        g.add_conditional_edges(node, _or_error(lambda s: s.get("bug_next") or "p7_gate"),
                                ["bug_fix", "code_gate", "p7_gate", "llm_error"])
    return g.compile(checkpointer=checkpointer)
