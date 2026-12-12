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

import datetime as dt
import json
import ast
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from env.agents.code import CodeAgent
from env.agents.critic import finding_key, DesignCritic
from env.agents.design import FIXED_IN, VIEW_TITLES, VIEWS, DesignAgent
from env.adapters.python import finish_code
from env.artefacts.validate import validate as validate_model
from env.consistency.drift import detect_drift
from env.consistency.impact import impact_closure
from env.consistency.rules import accepted_keys, check as consistency_check
from env.consistency.impact import owners as owners_of
from env.agents.requirements import MAX_ROUNDS as MAX_QUESTION_ROUNDS
from env.agents.requirements import (Clarification, RequirementsAgent, assess_change, change_set_patch,
                                     current_draft, form_to_revision, requirement_patch, requirement_text)
from env.agents.change import ChangeAnalyst
from env.agents.repair import RepairAgent, agent_may_write, environment_fault_accepted, failures_text
from env.agents.test import (ALLOWED_IMPORT, TestAgent, existing_tests_text, import_line, regression_file,
                             requirement_module, strength_function, write_test_files, _slug)
from env.artefacts.ops import ModelOp, ModelPatch, PatchError
from env.artefacts.store import ArtefactStore
from env.llm import usage
from env.llm.transport import BudgetExhausted, LLMError
from env.deploy.render import DEPLOY_DIR, Entry, render_deploy, resolve_port
from env.deploy.verify import Check, verify_deploy
from env.tools import ToolContext
from env.testing.derive import project_test_plan
from env.testing.evidence import evidence_pack
from env.testing.kill import match_label, survivors, verify_kill
from env.testing.pagemap import page_map
from env.testing.mutants import Fault, _functions, check_strength
from env.testing.edit import add_imports, remove_test, replace_test_body
from env.testing.static import code_problems
from env.testing.webapi import web_api
from env.testing.runner import SET_ASIDE, TEST_DIR, req_status, run_tests, save_set_aside, set_aside

from .events import EventLog
from . import tickets
from .review import complete, file_hash, in_conflict, p1_items, p2_items, p4_items, p5_items, project_files

ITEM_ACTIONS = ["approve_item", "edit_item", "change_item", "accept_conflict"]  # review decisions (ADR 0014)
MAX_PATCH_REPAIRS = 1  # automatic re-drafts when a draft does not validate (NFR-06)
# One rule for every repair loop (2026-12-11): up to FIX_ROUNDS rounds, each sees what the earlier ones tried and
# why it failed; it ends early only on success, then the developer decides about what is left (NFR-06). Caps of 1,
# 2 and 4 rounds and a "no progress" stop had cut off agents that a further round with the reasons could fix.
FIX_ROUNDS = 3
TEST_REPAIR_ROUNDS = FIX_ROUNDS  # P5: failing tests
REPAIR_ROUNDS = FIX_ROUNDS  # P6 (the app itself) and P7 fixes
MAX_FOLLOW_UPS = 2  # spec D2: follow-up calls inside one round for what its change missed, then it is judged
KILL_ROUNDS = 3  # P5: seeded-fault rounds; each sees why its earlier tests were dropped
MAX_P3_ROUNDS = 3  # P3: critique rounds; round 1 of a new design is whole, every later one only what changed
MAX_FIX_ROUNDS = FIX_ROUNDS  # P7: fix attempts for a reproduced bug before the developer decides
REGRESSION_DIR = "regression"  # inside 04-tests: tests that reproduced a bug, kept for good
MAX_REGRESSION_TESTS = 10  # the regression suite keeps the newest ten; older ones of closed tickets go (logged)
BUG_CHECK = "# bug check"  # marks the assertion of a regression test that checks the reported bug


def requirement_changed(reason: str) -> bool:
    """A suspect test module is rewritten only when what it checks changed (its requirement or one of its acceptance
    criteria) or a class it calls by name changed. Tests suspect only through a use case, a sequence or a state
    machine they trace to are kept and run again; what fails goes to the RepairAgent. Room booking film, CR-004: one changed requirement rewrote all 22
    test modules in one 18-minute call, because the critic's rounds touched the use cases every test traces to."""
    return bool(re.match(r"(suspect: )?((REQ|AC)-\d+ changed|uses \w+, which changed)", reason))


def kept_test_paths(project_root, test_suspect: dict) -> list[str]:
    """The test files a change does not rewrite (paths relative to the project): their requirements did not change,
    so they still pass after the code is brought in line with a changed design. Departure board rerun 2026-12-12
    (CR-005): the update rewrote main.py's route wiring that 14 such tests relied on; P4 showed nothing, and P5's
    three repair rounds could not untangle it from the rewritten tests."""
    tests = Path(project_root) / TEST_DIR
    if not tests.exists():
        return []
    out = []
    for p in sorted(tests.rglob("test_*.py")):
        rel = p.relative_to(tests).as_posix()
        if "__pycache__" in p.parts or requirement_changed(test_suspect.get(rel, "")):
            continue
        out.append(f"{TEST_DIR}/{rel}")
    return out


def broken_tests_text(run, limit: int = 12) -> str:
    """The failing tests of a run, each with the end of its message, for one follow-up call."""
    bad = [c for c in run.cases if c.outcome in ("failed", "error")]
    return "\n".join(f"- {c.name}: {(c.message or '').strip()[-400:]}" for c in bad[:limit])


def unnamed_class_removals(changes: list, findings: list[dict]) -> list[str]:
    """Classes a refinement update removed (a rename is a removal plus an addition) that none of the applied findings
    names: inside a ticket such an update is undone (departure board 2026-12-12)."""
    named = {e for f in findings for e in f.get("elements") or []}
    # the store's kind is "design_class": with "class" this guard never fired in a run (room booking rerun
    # 2026-12-12 — its test had built the changes by hand with the wrong kind)
    return sorted({c.id for c in changes if c.op == "remove" and c.kind in ("design_class", "enum")} - named)


def unnamed_member_removals(before, after, findings: list[dict]) -> list[str]:
    """Operations and attributes of classes that stay, which a refinement update removed although no applied
    finding names the class or the member. Room booking rerun 2026-12-12 (CR-008, drift): the drift repair added
    Account.export_csv from the code; the first refinement answer set Account's operations to [] again, the design
    lost the method and P4 stopped on the drift the ticket had just repaired."""
    named = {e for f in findings for e in f.get("elements") or []}
    gone = []
    for cid, c in before.classes.items():
        if cid in named or cid not in after.classes:
            continue
        now = after.classes[cid]
        for kind in ("operations", "attributes"):
            have = {x.name for x in getattr(now, kind)}
            gone += [f"{c.name}.{x.name}" for x in getattr(c, kind) if x.name not in have and x.id not in named]
    return sorted(gone)


def regressions_to_drop(model: "ProjectModel", keep: int) -> list[tuple[str, str]]:
    """(ticket, test) pairs to let go so at most `keep` regression tests stay: the oldest of closed tickets first;
    an open ticket's test is never dropped."""
    have = sorted((cid, t.regression_test) for cid, t in model.changes.items()
                  if t.regression_test and t.regression_test in model.tests)
    excess = len(have) - keep
    closed = [(cid, tid) for cid, tid in have if model.changes[cid].state == "closed"]
    return closed[:max(excess, 0)]


def fails_before_bug_check(source: str, file_name: str, output: str, message: str) -> str | None:
    """None when the regression test failed AT its `# bug check` statement; otherwise why it reproduced nothing.
    Room booking film, CR-002: a too-short password made the test fail at login, long before the bug."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return f"the test does not parse ({e.msg})"
    lines = source.splitlines()
    marked: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assert, ast.With)):
            span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
            if any(BUG_CHECK in lines[i - 1] for i in span if i - 1 < len(lines)):
                marked.update(span)
    if not marked:
        return f"the test has no assertion marked `{BUG_CHECK}`"
    at = [int(x) for x in re.findall(rf"{re.escape(file_name)}:(\d+):", output)]
    if at and at[-1] in marked:
        return None
    where = f"line {at[-1]}: {lines[at[-1] - 1].strip()}" if at and at[-1] - 1 < len(lines) else "an earlier step"
    return f"it failed at {where} — {message.strip()[:300]}"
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
    p3_decided: list[str]  # spec D8: finding keys (kind:IDs) the developer applied or dismissed — not raised again
    p3_round: int  # P3 rounds so far (a round = one critique; applying findings starts the next)
    p3_done: bool  # the developer approved the first P3: later rounds only review what a change touched
    p3_own: bool  # the applied findings have their own design ticket (no other ticket was being worked on)
    p3_for: str  # the ticket the last scoped P3 round was for (one scoped review series per ticket)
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
    repair: RepairAgent | None = None  # one call per repair round with every failure and file in view (ADR 0035)
    change: ChangeAnalyst | None = None  # where a change asked for in any phase starts (ADR 0030)
    critic: DesignCritic | None = None  # P3 design critique (ADR 0020); None: P2 goes straight to P4
    seeded_faults: int = 0  # test strength (ADR 0022): faults seeded per passing requirement after a test run; 0 = off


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
                 "add references to other requirements. If nothing of this requirement is left that another one "
                 "does not already say, remove it: set \"remove\" to why.")
NO_CRITERION = ("it has no acceptance criterion, so nothing can test it: give at least one testable criterion, or "
                "remove it if it says nothing of its own")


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
        model = store.load()
        if rid not in model.requirements:
            continue
        found = [c for c in conflicts.get(rid) or [] if c.get("kind") != "untestable"]
        empty = not model.requirements[rid].acceptance  # caught here, where the agent can fix it, not at P6
        if not found and not empty:
            continue
        before = _req_fields(model, rid)
        lines = [f"- {c['kind']} with {c['other']}: {c['reason']}" for c in found] + ([f"- {NO_CRITERION}"] if empty else [])
        ask = RECONCILE_ASK.format(lines="\n".join(lines))
        log.log(agent.name, "P1", f"Reconciling {rid}: " + ", ".join(
            [f"{c['kind']} with {c['other']}" for c in found] + (["no acceptance criterion"] if empty else [])),
            kind="item_changed")
        try:
            patch, warnings, res = agent.revise_one(model, state["description"], rid, ask, allow_remove=True)
            applied = store.apply(patch)
        except (LLMError, PatchError) as e:  # the conflict stays with the developer, as before ADR 0027
            log.log(agent.name, "P1", f"Could not reconcile {rid}: {e}", level="warning")
            continue
        changed |= _changed_ids(applied)
        conflicts = _drop_conflicts(conflicts, rid)
        if rid not in store.load().requirements:  # it only repeated another requirement: removed
            notes.pop(rid, None)
            log.log(agent.name, "P1", f"Removed {rid}: {res.value.remove.strip()}", kind="item_changed",
                    tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached)
            continue
        store.set_status([rid], "draft")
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
    model = store.load()
    for rid in rids:  # still nothing to test: blocking, like a contradiction — the developer decides
        if rid in model.requirements and not model.requirements[rid].acceptance:
            conflicts[rid] = [*[c for c in conflicts.get(rid) or [] if c.get("kind") != "untestable"],
                              {"other": rid, "kind": "untestable", "reason": "no acceptance criterion: nothing can test it"}]
            notes[rid] = (notes.get(rid, "") + "; " if notes.get(rid) else "") + \
                "no acceptance criterion — give one, or remove the requirement"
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


def undo_code(root: Path) -> None:
    """Put back only the code and the tests of the snapshot; the model keeps what the round recorded (the tickets
    it opened upstream)."""
    snap = Path(root) / REPAIR_SNAPSHOT
    for rel in (CODE_DIR, TEST_DIR):
        shutil.rmtree(Path(root) / rel, ignore_errors=True)
        if (snap / rel).exists():
            shutil.copytree(snap / rel, Path(root) / rel)


def undo_files(root: Path, rels: list[str]) -> None:
    """Put back single files of the snapshot (a file the snapshot did not have goes)."""
    snap = Path(root) / REPAIR_SNAPSHOT
    for rel in rels:
        target, saved = Path(root) / rel, snap / rel
        if saved.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(saved, target)
        elif target.exists():
            target.unlink()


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


def _traces_only_removed_elements(source: str, model) -> bool:
    """A module whose classes all trace to design classes or enums that are gone: its design element was removed.

    The whole file is read: room booking 2026-12-12 (CR-006) put `class StudyRoomService:  # trace: CLS-003` on line
    41, after a long docstring and the imports; the first 400 characters held no trace, the file stayed and the
    removed class showed as 15 drift findings."""
    ids = re.findall(r"^class \w+.*#\s*trace:\s*((?:CLS|ENM)-\d+)", source, flags=re.M)
    if not ids or any(i in model.classes or i in model.enums for i in ids):
        return False
    try:  # nothing else at module level that another file could still import: a helper function, a constant
        body = ast.parse(source).body
    except SyntaxError:
        return False
    classes = sum(isinstance(n, ast.ClassDef) for n in body)
    other = [n for n in body if not isinstance(n, (ast.ClassDef, ast.Import, ast.ImportFrom))
             and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) and not _type_checking_imports(n)]
    return classes == len(ids) and not other


def _type_checking_imports(node) -> bool:
    """`if TYPE_CHECKING:` holding only imports — every generated module has one. Tic-tac-toe rerun 2026-12-12
    (CR-006, a rename): it counted as other code, so no generated module was ever removed."""
    return (isinstance(node, ast.If) and not node.orelse
            and getattr(node.test, "id", getattr(node.test, "attr", None)) == "TYPE_CHECKING"
            and all(isinstance(n, (ast.Import, ast.ImportFrom, ast.Pass)) for n in node.body))


def stale_imports(test_file: Path, code_root: Path) -> list[str]:
    """The `from app… import name` lines of a test that the code no longer has: the module is gone, or it no longer
    defines the name. Room booking rerun 2026-12-12 (CR-005): a refinement split StudyRoomService, the bug's
    regression test still imported it, and the repair put a StudyRoomService back that the design does not have."""
    try:
        tree = ast.parse(test_file.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "app"):
            continue
        path = code_root / Path(*node.module.split("."))
        src = path.with_suffix(".py") if path.with_suffix(".py").is_file() else path / "__init__.py"
        if not src.is_file():
            out += [f"{node.module}.{a.name}" for a in node.names]
            continue
        try:
            names = _defined_names(ast.parse(src.read_text(encoding="utf-8")))
        except SyntaxError:
            continue
        out += [f"{node.module}.{a.name}" for a in node.names if a.name != "*" and a.name not in names
                and not (path / f"{a.name}.py").is_file()]
    return out


def _defined_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for n in tree.body:
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                names |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name)}
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, ast.If):  # `if TYPE_CHECKING:` imports, try/except imports
            names |= _defined_names(ast.Module(body=n.body + n.orelse, type_ignores=[]))
        elif isinstance(n, ast.Try):
            names |= _defined_names(ast.Module(body=n.body + [x for h in n.handlers for x in h.body], type_ignores=[]))
    return names


def importers_of(code_root: Path, removed: list[str]) -> list[str]:
    """Files under `code_root` that import one of the removed modules (paths relative to `code_root`, like
    `app/x.py`); they are changed in the same pass, or they keep importing a file that is gone."""
    names = {r.removesuffix(".py").replace("/", ".") for r in removed}
    out = []
    for p in sorted(Path(code_root).rglob("*.py")):
        rel = p.relative_to(code_root).as_posix()
        if rel in removed or "__pycache__" in p.parts:
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
               {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        if mods & names:
            out.append(rel)
    return out


def drift_rows(project_root, adapter) -> list[dict]:
    """Design and code that no longer agree (ENV-63), each with the file it is about. Read again whenever P7 is
    shown: a hand edit made while P7 waits must show up there (tic-tac-toe 2026-12-12: it was computed only when
    the gate was built, so the developer's own edit never appeared and the drift button never came)."""
    model, root = ArtefactStore(project_root).load(), Path(project_root) / CODE_DIR
    if not root.exists():
        return []
    rows = []
    for f in detect_drift(model, adapter.extract_structure(root)):
        m = re.search(r"\((app/[^:)]+\.py)", f.message)
        owner = next((cid for cid, c in model.classes.items()
                      if f.design_id == cid or f.design_id in {x.id for x in [*c.attributes, *c.operations]}), None)
        rows.append({"kind": f.kind, "message": f.message,
                     "file": m.group(1) if m else (adapter.module_of(model, owner) if owner else None)})
    return rows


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
    return None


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
                           "round": state.get("round", 2) - 1, "max_rounds": MAX_QUESTION_ROUNDS,
                           "options": ["answer", "skip"]})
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
            if action == "change_item":  # the agent's change: a conflict or no criterion, it reconciles once (ADR 0027)
                conflicts, notes, reconciled, more = reconcile({**state, "reconciled": reconciled}, deps, store,
                                                               conflicts, notes, [key])
                changed |= more
            propagated = _propagate({**state, "review_notes": notes}, store, changed, f"{key} {how}"[:120], {key})
            notes = {**propagated.get("review_notes", notes), **({key: notes[key]} if key in notes else {})}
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
                   exclude: set[str] = frozenset(), drift_sync: bool = True) -> dict:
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
        cid = state.get("ticket")
        sync = drift_sync and bool(cid and cid in model.changes and model.changes[cid].source == "drift")
        if sync:
            # the design follows code that already runs: nothing in the code or the tests is to be redone (tic-tac-toe
            # 2026-12-12: one hand-added method updated 12 code files and rewrote the tests of 13 requirements);
            # P5 runs every test as it is and the drift check confirms design and code agree
            imp.code_files.clear()
            imp.test_modules.clear()
        for rel, why in imp.code_files.items():
            code_suspect[rel] = f"suspect: {why} ({cause})"
        for rid, why in imp.test_modules.items():
            if (root / TEST_DIR / requirement_module(rid)).exists() and not requirement_changed(
                    test_suspect.get(requirement_module(rid), "")):  # a requirement change is not overwritten
                test_suspect[requirement_module(rid)] = f"suspect: {why} ({cause})"
        # a test module that uses a changed class by name must be re-derived too — tests trace to requirements,
        # not to classes, so the graph alone does not reach them (ADR 0017: split GameService → TurnLoop)
        names = {c.name for eid, c in model.classes.items() if eid in changed}  # changed, not merely suspect
        if sync:  # a refinement inside a drift ticket changes the design further: the code must follow THAT
            names = set()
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
        The design draws one main sequence, so "a use case / class / actor appears in no sequence" is the design,
        not a gap. The findings inform the developer; they do not block approving the design."""
        found = consistency_check(model, generated, accepted_keys(model))
        return [f for f in found if f.rule not in ("COV-UC", "COV-SEQ", "L5")]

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
                                          source="design_agent", state="suggested")  # no step waits on it (D9)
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

    def _test_results(state: EnvState) -> str:
        rows = (state.get("test_summary") or {}).get("rows") or []
        return "\n".join(f"- {r.get('id')}: {r.get('status')}" for r in rows) or ""

    LEVEL_KIND = {"requirements": "requirement", "design": "design", "code": "code", "bug": "bug"}

    def _triage(state: EnvState, store: ArtefactStore, text: str, kind: str | None, phase: str):
        """The ChangeAnalyst's view of a new ticket (ADR 0035): kind, starting IDs, a diagram target, and why. None
        without a ChangeAnalyst. Code keeps it honest: unknown IDs are dropped, a design target must be a diagram,
        a bug needs a deployment."""
        if deps.change is None:
            return None
        log, model, root = deps.events(state["run_id"]), store.load(), Path(state["project_root"])
        diagrams = [(i["key"], i["title"]) for i in p2_items(model, state.get("design_generated") or [])]
        deployed = bool(state.get("deploy_commit"))
        res = _with_retry(state, deps, "analyse the ticket", lambda: deps.change.analyse(
            model, text, phase, diagrams, root, deployed, kind, _test_results(state)),
            agent=deps.change.name, phase=phase)
        a = res.value
        found = LEVEL_KIND[a.level]
        if found == "bug" and not deployed:
            found = "code"
        known = set(owners_of(model))
        seeds = [x for x in a.seeds if x in known]
        target = (a.target or "").strip() or None
        if found == "design" and target not in {k for k, _ in diagrams}:
            target = None
        if found == "requirement":
            target = None
        log.log(deps.change.name, phase, f"A {found} change" + (f" starting at {', '.join(seeds)}" if seeds else "")
                + f": {a.reason}", tokens=res.prompt_tokens + res.completion_tokens, cached=res.cached,
                kind="change_request")
        return found, target, seeds, a.reason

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
            model, request, phase, diagrams, root, deployed, None, _test_results(state)),
            agent=deps.change.name, phase=phase)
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
        seeds = [x for x in (a.seeds or []) if x in set(owners_of(model))]
        if level == "requirements":
            cid = tickets.open_ticket(store, "requirement", request, None, source="developer", seeds=seeds or None)
            return {"review_action": None, "ticket": cid, "ticket_answers": [], "ticket_origin": origin,
                    "back_to": "ticket_assess"}
        if level == "design":
            if target in {k for k, _ in diagrams}:  # one diagram: the change request on it, as before
                cid = tickets.open_ticket(store, "design", request, target, source="developer")
                tickets.set_state(store, cid, "fixing", f"change request on {target}")
                return {**change_request({**state, "ticket": cid, "review_action": {
                    "action": "change_earlier", "fields": {"target": target}, "feedback": request, "origin": origin}}),
                        "ticket": cid}
            cid = tickets.open_ticket(store, "design", request, None, source="developer", seeds=seeds or None)
            return {"review_action": None, "ticket": cid, "back_to": "design_ticket"}
        if level == "bug":
            cid = tickets.open_ticket(store, "bug", request, target, source="developer")
            return {"review_action": None, "ticket": cid, "back_to": "bug_reproduce"}
        cid = tickets.open_ticket(store, "code", request, target, source="developer")
        done = _work_code_ticket(state, store, cid, store.load().changes[cid], phase)
        if done is None:
            return {"review_action": None, "back_to": origin}
        return {**done, "back_to": "code_gate"}

    def _change_code(state: EnvState, model, request: str, phase: str, extra: dict[str, str] | None = None):
        """Every change of the existing app is ONE CodeAgent call that sees the current files (ADR 0035): a ticket,
        a review comment, a changed design, a bug fix. `extra`: files to add to the current ones first (the skeleton
        of a class the design just added). Writes what the answer changed; returns (changed paths, result)."""
        log, root = deps.events(state["run_id"]), Path(state["project_root"]) / CODE_DIR
        current = {rel: (root / rel).read_text(encoding="utf-8", errors="replace") for rel in project_files(root)}
        current.update(extra or {})

        def progress(msg, r):
            log.log(deps.code.name, phase, msg, tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached)

        out = _with_retry(state, deps, "change the code", lambda: deps.code.change(model, current, request, progress),
                          agent=deps.code.name, phase=phase)
        changed = sorted(set(out.changed) | set(extra or {}))
        for rel in changed:
            if rel in out.files:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(out.files[rel], encoding="utf-8")
        for w in out.warnings:
            log.log(deps.code.name, phase, w, level="warning")
        return changed, out

    def _request_test(state: EnvState, store: ArtefactStore, cid: str, t, phase: str) -> str | None:
        """ONE test of what a code ticket asks for, written before the change and kept with the app like a bug's
        regression test: P5 tests come from requirements, and a code ticket has none (tic-tac-toe run 2026-12-11:
        "Turn: X" in bold shipped untested). Never blocks the ticket: without a test it goes on as before."""
        log, root = deps.events(state["run_id"]), Path(state["project_root"])
        if deps.tests is None:
            return None
        try:
            reg = deps.tests.regression(store.load(), cid, "Requested change — the app does not do this yet; the test "
                                        f"checks the requested behaviour: {t.text}", t.evidence, _requirement_of(
                                            store.load(), t), api=web_api(root / CODE_DIR),
                                        pages=_pages(state, _routes_in(t.text)))
        except (LLMError, SyntaxError, ValueError) as e:
            log.log(deps.tests.name, phase, f"{cid}: no test of the request could be written ({e})", level="warning")
            return None
        tid = store.apply(reg.patch).resolved["$reg"]
        path = _regression_path(root, cid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(regression_file(tid, reg.name, cid, reg.body, reg.imports,
                                        why="the test of what this code ticket asked for"), encoding="utf-8")
        case = next((c for c in run_tests(root, paths=[path.relative_to(root).as_posix()]).cases if c.tst == tid), None)
        log.log(deps.tests.name, phase, f"{cid}: {tid} tests the request — " + (
            "it fails before the change, as it should" if case and case.outcome != "passed" else
            "it already passes, so it guards the behaviour but does not show the change"), kind="ticket_status",
            tokens=reg.llm.prompt_tokens + reg.llm.completion_tokens, cached=reg.llm.cached)
        return tid

    def _work_code_ticket(state: EnvState, store: ArtefactStore, cid: str, t, phase: str,
                          request_test: bool = True) -> EnvState | None:
        """A code ticket: one change of the app with the ticket as the request; the developer reviews it in P4.
        None: the answer changed nothing. A drift repair writes no test of its request: the P6 check "design and
        code agree" already guards it."""
        log, model = deps.events(state["run_id"]), store.load()
        request = t.text + (f"\n(The developer points at {t.target}.)" if t.target else "")
        tid = _request_test(state, store, cid, t, phase) if request_test else None
        changed, out = _change_code(state, model, request, phase)
        up = _upstream(store, f"The code ticket {cid}", [("", g) for g in out.design_gaps], "code_agent", phase, log,
                       raised_by=cid)
        if up:  # the change needs the design first: nothing of it stays, the ticket waits (ADR 0035)
            store.reset((CODE_DIR,))
            tickets.set_state(store, cid, "open", f"waiting for {up}: the change needs a design change first",
                              blocked_by=up)
            return None
        if not changed:
            log.log("orchestrator", phase, f"{cid}: the change left every file as it was", level="warning")
            return None
        # every test that passed before still passes (room booking rerun 2026-12-12, CR-007: "create the schema
        # once" broke 87 tests, found only by P5's repair two rounds later)
        changed = sorted(set(changed) | set(_keep_kept_tests(state, model, {}, skip=cid.lower().replace("-", "_"))))
        tickets.set_state(store, cid, "fixing", f"{', '.join(changed)} changed with the ticket as the request",
                          **({"regression_test": tid} if tid else {}))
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
            exclude, back, phase = set(item["ids"]), "design", "P2"
        before = store.model_path.read_text(encoding="utf-8")
        if target in model.requirements:
            for w in warnings:
                log.log("orchestrator", phase, w, level="warning")
            try:
                applied = store.apply(patch)
            except PatchError as e:
                log.log("orchestrator", phase, f"The change could not be applied: {e}", level="error")
                return {"review_action": None, "back_to": origin}
        else:  # a diagram: ONE call over the whole design, so the other views follow in the same answer
            applied = _revise_design(state, store, f"Change the diagram {item['title']} as the developer asks: "
                                     f"{request}", f"change request on {item['title']}")
            if applied is None:
                return {"review_action": None, "back_to": origin}
        store.set_status(sorted(exclude), "draft")
        notes[target] = f"change request: {request}"
        design_upd: dict = {}
        if target not in model.requirements and applied.changes:  # a diagram: recorded as a design change set
            _save_snapshot(state, target, before)
            design_upd = _design_change_set({**state, "review_notes": notes}, store, item["view"], request,
                                            applied.changes, item["title"])
        log.log("orchestrator", phase, f"{target} changed ({len(applied.changes)} change(s)); going back to {phase}",
                kind="item_changed")
        if design_upd.get("ticket"):
            notes = design_upd.pop("review_notes", notes)
        if target not in model.requirements:
            # the one call revised the whole design: within it nothing is left to re-check (a second call only
            # repeated the first — ADR 0035); the closure still reaches the code files and test modules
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
    def _requirement_changes(store: ArtefactStore) -> str:
        """Each requirement as the current design was approved against it (the last P2 commit) and as it is now: a
        re-check that only hears THAT REQ-014 changed guessed the opposite meaning (tic-tac-toe run 2026-12-11)."""
        sha = store.last_commit("P2")
        before = store.load_at(sha) if sha else None
        if before is None:
            return ""
        now, lines = store.load(), []

        def text(r) -> str:
            return f"{r.name}: {r.description} " + " ".join(
                f"[{a.id}: given {a.given}; when {a.when}; then {a.then}]" for a in r.acceptance)
        for rid in sorted(set(before.requirements) | set(now.requirements)):
            old, new = before.requirements.get(rid), now.requirements.get(rid)
            if old is None:
                lines.append(f"- {rid} is new — now: {text(new)}")
            elif new is None:
                lines.append(f"- {rid} was removed — before: {text(old)}")
            elif text(old) != text(new) or old.kind != new.kind:
                lines.append(f"- {rid} — before: {text(old)}\n  now: {text(new)}")
        return ("\n\nWhat changed in the requirements since the design was approved:\n" + "\n".join(lines)) if lines else ""

    def design(state: EnvState) -> EnvState:
        """The whole design in one call (ADR 0033), reviewed in one gate; after a change upstream, ONE call re-checks
        the suspect diagrams. "Redesign everything" drops the P2 draft and designs again."""
        store = ArtefactStore(state["project_root"])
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
        if suspects:  # one call re-checks every suspect diagram against what changed
            whys = sorted({(i.get("note") or "something it depends on changed").removeprefix("suspect: ")
                           for i in suspects})
            done = _revise_design({**state, **upd, "design_generated": generated}, store,
                                  "Something these diagrams depend on changed: " + "; ".join(whys) + ". Diagrams: "
                                  + ", ".join(i["title"] for i in suspects) + ". Change them only where they no "
                                  "longer fit; if they still fit, leave them as they are."
                                  + _requirement_changes(store), "re-check")
            notes = dict(upd.get("review_notes") or state.get("review_notes") or {})
            for i in suspects:
                store.set_status(i["ids"], "draft")  # the developer confirms it
                notes[i["key"]] = "re-checked: " + ("updated" if done and done.changes else "still fits")
            upd["review_notes"] = notes
            if cid and done is not None:  # re-checked and left as it was: no longer suspect (spec D8); a failed
                # re-check (no answer applied) proves nothing (review 2026-12-11)
                changed = {c.id for c in (done.changes if done else [])}
                marks = store.load().changes[cid].marks
                fit = [x for i in suspects for x in i["ids"] if x not in changed and marks.get(x) == "suspect"]
                tickets.clear_marks(store, cid, list(dict.fromkeys(fit)),
                                    "the DesignAgent re-checked them: they still fit")
            if done and done.changes:
                upd.update(_propagate({**state, **upd}, store, {c.id for c in done.changes if c.kind != "trace"},
                                      "re-check of the suspect diagrams", {x for i in suspects for x in i["ids"]}))
        origin = state.get("design_origin")
        if cid and origin and state.get("ticket_stage") == "design":
            # the diagram change that went beyond the requirements now has its requirement: trace the change to it,
            # then keep the rest of the design consistent with it (ADR 0017)
            reqs = sorted(k for k, mk in store.load().changes[cid].marks.items()
                          if k in store.load().requirements and mk in ("new", "changed"))
            request = (f"{origin['request']}. This is now covered by {', '.join(reqs) or 'the changed requirements'}"
                       ": trace what was added for it to them.")
            applied = _revise_design({**state, **upd, "design_generated": generated}, store, request, cid)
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
        if not generated:
            return {**upd, **_design_in_one_call(state, store, feedback)}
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
        model_now = store.load()
        items = {i["key"]: i for i in p2_items(model_now, generated, conflicts=conflicts,
                                               findings=_findings(model_now, generated))}
        item = items.get(key)
        if action == "approve":
            # findings inform: one fault-judged fix attempt per finding set, then everything is approved
            open_keys = sorted(f.key for f in _findings(store.load(), generated))
            if open_keys and open_keys != state.get("p2_autofixed"):
                log.log("orchestrator", "P2", f"{len(open_keys)} consistency finding(s): up to {FIX_ROUNDS} attempts "
                        "by the DesignAgent, then the design is approved with what is left as notes", kind="activity")
                for attempt in range(1, FIX_ROUNDS + 1):
                    if not _findings(store.load(), generated):
                        break
                    _repair(state, store, "approve", attempt)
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
            # one call over the whole design; the developer reviews what changed
            before = store.model_path.read_text(encoding="utf-8")
            done = _revise_design({**state, "review_notes": notes}, store,
                                  f"{request}\n(asked on the diagram {item['title']})", item["title"])
            if done is None:
                notes[key] = "the change could not be applied"
                return {"review_notes": notes, "review_action": None, "design_next": "gate"}
            notes[key] = how if done.changes else "re-checked: nothing needed to change"
            if done.changes:
                _save_snapshot(state, key, before)
                # a change that reached other views is one reviewable, revertable design ticket (ADR 0017)
                cs = _record_change_set({**state, **propagated, "review_notes": notes}, store, item["view"], request,
                                        list(done.changes), item["title"], "", [])
                if not cs:  # it stayed inside its own diagram: only code and tests can depend on it
                    cs = _propagate({**state, **propagated, "review_notes": notes}, store,
                                    {c.id for c in done.changes if c.kind != "trace"}, f"change to {item['title']}",
                                    {x for i in items.values() for x in i["ids"]})
                propagated = {**propagated, **cs}
                notes = propagated.pop("review_notes", notes)
                conflicts = propagated.pop("design_conflicts", conflicts)
            return {**propagated, "review_notes": notes, "review_action": None, "design_conflicts": conflicts,
                    "design_next": "gate", "outcome": ""}
        else:
            log.log("orchestrator", "P2", f"Cannot {action} {key}", level="warning")
        model = store.load()
        done = complete(p2_items(model, generated, conflicts=conflicts, findings=[]))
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
        """The whole app in one call from the design (merged into the skeleton), then import/drift checks.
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

    def _code_update(state: EnvState, store: ArtefactStore, model) -> EnvState:
        """A pass after a change (ADR 0014): drop modules of removed elements, then ONE change call brings the code in
        line with the changed design (suspect and new modules); every other file keeps its approval."""
        log, root, adapter = deps.events(state["run_id"]), Path(state["project_root"]) / CODE_DIR, deps.code.adapter
        scaffold = adapter.scaffold(model)
        suspect, notes = dict(state.get("code_suspect") or {}), dict(state.get("review_notes") or {})
        approvals, summary = dict(state.get("code_approvals") or {}), dict(state.get("code_summary") or {})
        removed: list[str] = []
        for rel in project_files(root):  # modules of design elements that no longer exist
            if rel.endswith(".py") and rel not in scaffold and _traces_only_removed_elements(
                    (root / rel).read_text(encoding="utf-8", errors="replace"), model):
                (root / rel).unlink()
                approvals.pop(rel, None)
                suspect.pop(rel, None)
                removed.append(rel)
                log.log("orchestrator", "P4", f"Removed {rel}: its design element is gone")
        for rel in importers_of(root, removed):  # still import the removed file: changed in this pass
            suspect.setdefault(rel, f"suspect: imports {', '.join(removed)}, which is gone")
        new = {rel: scaffold[rel] for rel in scaffold if not (root / rel).exists()}
        todo = sorted(set(suspect) | set(new))
        changed: list[str] = []
        if todo:
            why = "; ".join(f"{rel}: {suspect.get(rel, 'new in the design').removeprefix('suspect: ')}" for rel in todo)
            log.log(deps.code.name, "P4", f"Bringing the code in line with the changed design: {why[:200]}")
            changed, out = _change_code(state, model, "The design changed. Bring the code in line with it (operations, "
                                        "signatures, attributes, routes) and keep everything else as it is:\n" + why,
                                        "P4", new)
            summary["tokens"] = summary.get("tokens", 0) + out.tokens
            if out.entry and out.entry.run:
                summary["entry"] = _entry(out.entry)
            changed = sorted(set(changed) | set(_keep_kept_tests(state, model, summary)))
        for rel in sorted(set(changed) | set(todo)):
            notes[rel] = f"regenerated: {suspect.get(rel, 'new in the design').removeprefix('suspect: ')}"[:200]
            tickets.add_marks(store, state.get("ticket"), {f"{CODE_DIR}/{rel}": "changed" if rel in approvals else "new"})
            approvals.pop(rel, None)  # changed for a change: reviewed again, even if the text came out the same
            suspect.pop(rel, None)
        log.log("orchestrator", "P4", f"Updated {len(changed)} file(s) after the change; the others keep their approval")
        return {"phase": "P4", "code_summary": _code_checks(state, summary), "code_approvals": approvals,
                "code_suspect": suspect, "review_notes": notes}

    def _keep_kept_tests(state: EnvState, model, summary: dict, skip: str = "") -> list[str]:
        """After the code is brought in line with a changed design: the tests of unchanged requirements still pass,
        or ONE follow-up change call gets their failures (what they rely on was changed on the way). Returns the
        files the follow-up changed; what still fails goes on to P5 and its repair."""
        log = deps.events(state["run_id"])
        if not state.get("test_summary"):
            return []
        paths = [p for p in kept_test_paths(state["project_root"], state.get("test_suspect") or {})
                 if not (skip and skip in p)]  # a ticket's own request test fails before the change, by design
        if not paths:
            return []
        run = run_tests(state["project_root"], paths=paths)
        broken = broken_tests_text(run)
        if not broken:
            return []
        n = sum(1 for c in run.cases if c.outcome in ("failed", "error"))
        log.log("orchestrator", "P4", f"{n} test(s) of requirements this change does not touch fail after the "
                "update — one follow-up call", level="warning")
        more, out = _change_code(state, model, "Your update broke tests of requirements this change does not "
                                 "touch; they passed before it. Keep what they rely on (module-level names, how the "
                                 "app and its parts are created and wired, the routes) and change only what the "
                                 "design change needs. The failing tests:\n" + broken, "P4")
        summary["tokens"] = summary.get("tokens", 0) + out.tokens
        still = sum(1 for c in run_tests(state["project_root"], paths=paths).cases if c.outcome in ("failed", "error"))
        log.log("orchestrator", "P4", f"After the follow-up: {still} of them still fail" if still else
                "After the follow-up the tests of the untouched requirements pass again",
                level="warning" if still else "info")
        return more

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
        """One review decision on a file. A change request is one change of the app with the current files (the
        designed names and signatures stay: designed modules are merged into their skeleton); an edit is saved as
        it is. Checks re-run."""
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
            changed, out = _change_code(state, model, f"The developer asks for a change of {key}: {feedback}", "P4")
            up = _upstream(store, f"The change of {key} ({feedback[:80]})", [("", g) for g in out.design_gaps],
                           "code_agent", "P4", log)
            if up:
                notes[key] = f"part of the change needs a design change first: {up}"
            if out.entry and out.entry.run:
                summary["entry"] = _entry(out.entry)
            for rel in changed:
                if rel != key:
                    notes[rel] = f"changed with {key}: {feedback}"[:200]
                    approvals.pop(rel, None)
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
            return _start_test_repair(_tests_update(state, store), state)
        store.reset(("model", TEST_DIR))
        model = store.load()
        plan = project_test_plan(model, state["project_root"])
        log.log(deps.tests.name, "P5", f"Test plan from requirements and design: {plan.summary()}"
                + (" (with your feedback)" if feedback else ""), kind="phase_started")

        def progress(msg, r):
            log.log(deps.tests.name, "P5", msg, tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached)

        pages = _pages(state)
        build = _with_retry(state, deps, "tests", lambda: deps.tests.generate(model, plan, feedback, progress, pages),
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
                                   "test_suspect": {}, "review_notes": {}}, state)

    def _pages(state: EnvState, first: list[str] | None = None) -> str:
        """The running app's pages for a test call (spec D6); "" for a command-line app or when it cannot be read —
        a test call never fails for want of a page map."""
        entry = (state.get("code_summary") or {}).get("entry")
        if not entry:
            return ""
        try:
            return page_map(Path(state["project_root"]), Entry.from_summary(entry), first=first)
        except Exception as e:  # noqa: BLE001 — evidence, not a gate
            deps.events(state["run_id"]).log("orchestrator", state.get("phase") or "P5",
                                             f"No page map: {type(e).__name__}: {e}"[:300], level="warning")
            return ""

    def _routes_in(text: str) -> list[str]:
        """The paths a ticket names ("/bookings", "/rooms/1"): their pages come first in its page map (spec D6)."""
        return list(dict.fromkeys(r.rstrip(".,;:)") for r in re.findall(r"(?<![\w.:/])/[A-Za-z0-9_\-/{}]+", text or "")))

    def _start_test_repair(result: EnvState, state: EnvState | None = None) -> EnvState:
        """After a test run in P5: failing tests are repaired on their own before the gate (ADR 0026)."""
        summary = result["test_summary"]
        summary["repair"] = {"rounds": 0, "max": TEST_REPAIR_ROUNDS, "stopped": None, "entries": []}
        go = bool(summary.get("failures")) and deps.repair is not None
        if not go and state is not None:
            result = {**result, "test_summary": _kill_survivors({**state, **result}, summary)}
        return {**result, "test_next": "tests_repair" if go else "test_gate"}

    def _kill_survivors(state: EnvState, summary: dict) -> dict:
        """Spec D4, once per P5 pass as it reaches the gate: the seeded faults that survived the tests of passing
        requirements go to the TestAgent, in up to KILL_ROUNDS rounds; a test is kept only when the system proves it
        passes on the real code and fails with its fault. A round sees the faults still open and, for each, the
        tests it tried before and why they were dropped (tic-tac-toe 2026-12-11: one call, a dropped test was never
        explained, the rest of the survivors never asked for). Never blocking: a failed call is logged, P5 goes on."""
        # once per P5 pass of the build and of each ticket: the summary is carried into the tickets, so a "kill" from
        # the build skipped the loop in every ticket (room booking 2026-12-12: 53/104 caught after the build, 35/108
        # after the staff ticket, no round asked for)
        if (summary.get("kill") is not None and summary.get("kill_ticket") == state.get("ticket")) \
                or not deps.seeded_faults or deps.tests is None or summary.get("blocked"):
            return summary
        log, store, root = deps.events(state["run_id"]), ArtefactStore(state["project_root"]), Path(state["project_root"])
        strength = {r["id"]: r["strength"] for r in summary.get("rows") or [] if r.get("strength")}
        rids = set(strength)
        if state.get("ticket"):  # inside a ticket: the requirements whose tests, or whose code with a fault, it touched
            marked = set(tickets.active_marks(store, state["ticket"]))
            touched = {f.removeprefix(f"{CODE_DIR}/") for f in marked} | set(state.get("test_repaired_code") or {})
            rids = {r for r in rids if f"{TEST_DIR}/{requirement_module(r)}" in marked or r in marked or any(
                (f.get("fault") or {}).get("file") in touched for f in strength[r].get("faults", []))}
        before = {k: sum(strength[r][k] for r in rids) for k in ("caught", "total")}
        kill = {"added": [], "dropped": [], "judged": [], "before": before, "after": {**before, "equivalent": 0},
                "rounds": 0}
        handled: set[str] = set()  # labels caught by a new test or judged
        tried: dict[str, list[dict]] = {}  # label -> earlier tests and why they were dropped
        modules = {r: root / TEST_DIR / requirement_module(r) for r in rids}
        for rnd in range(1, KILL_ROUNDS + 1):
            open_ = {r: {**s, "faults": [f for f in s.get("faults", []) if f.get("label") not in handled]}
                     for r, s in strength.items()}
            items = survivors(open_, rids)
            if not items:
                break
            for i in items:  # the function each fault sits in, and what was tried before, for the agent
                src = root / CODE_DIR / i["fault"]["file"]
                text = src.read_text(encoding="utf-8") if src.is_file() else ""
                span = _functions(text).get(i["fault"]["op"]) if text else None
                i["source"] = "\n".join(text.splitlines()[span[0] - 1:span[1]]) if span else ""
                i["tried"] = tried.get(i["label"], [])
            tests_of = {r: p.read_text(encoding="utf-8") for r, p in modules.items() if p.is_file()}
            log.log(deps.tests.name, "P5", f"Seeded-fault round {rnd} of {KILL_ROUNDS}: {len(items)} fault(s) "
                    "survived — asking for tests that catch them", kind="check")
            kill["rounds"] = rnd
            try:
                res = deps.tests.kill(store.load(), items, tests_of, _pages(state))
            except Exception as e:  # never blocking (spec D4)
                kill["error"] = f"{type(e).__name__}: {str(e)[:300]}"
                log.log("orchestrator", "P5", f"Seeded-fault round {rnd} failed: {kill['error']}", level="warning")
                if "Budget" in type(e).__name__:
                    break  # no budget left: the next round would fail the same way
                continue  # a failed call is a round that changed nothing (ADR 0037)
            by_label = {i["label"]: i for i in items}
            progress = 0
            for kt in res.value.tests:
                label = match_label(kt.fault, list(by_label)) or ""
                item = by_label.get(label)
                if item is None:
                    kill["dropped"].append({"fault": kt.fault, "reason": "it names no surviving fault"})
                    continue
                rid, slug = item["rid"], _slug(kt.name)
                path = modules[rid]
                current = path.read_text(encoding="utf-8") if path.is_file() else "import pytest\n"
                imports = [line for line in dict.fromkeys(import_line(x) for x in kt.imports)
                           if ALLOWED_IMPORT.match(line) and line not in current]
                body = "\n".join("    " + x if x.strip() else x for x in kt.body.strip("\n").splitlines())
                head, sep, rest = current.partition("import pytest\n")
                text = (head + sep + "".join(f"{x}\n" for x in imports) + rest if sep else
                        "".join(f"{x}\n" for x in imports) + current).rstrip("\n") + "\n\n\n" + \
                    strength_function("TST-0000", slug, body)
                ok, why = verify_kill(root, Fault(**item["fault"]), path.name, f"test_tst0000_{slug}", text)
                if not ok:
                    kill["dropped"].append({"fault": kt.fault, "reason": why})
                    tried.setdefault(label, []).append({"body": kt.body.strip()[:800], "why": why})
                    continue
                applied = store.apply(ModelPatch(agent=deps.tests.name, phase="P5", summary=f"strength test for {rid}", ops=[
                    ModelOp(op="add", kind="test_case", id="$k", reason=f"catches the seeded fault {kt.fault}", fields={
                        "name": kt.name[:120], "verifies": [rid], "level": "strength",
                        "technique": "catches a seeded fault", "oracle_quote": kt.criterion}),
                    ModelOp(op="link", kind="trace", id="$k", reason=f"strength test for {rid}",
                            fields={"target": rid, "type": "verifies", "origin": "llm"})]))
                tid = applied.resolved["$k"]
                path.write_text(text.replace("TST-0000", tid).replace("test_tst0000_", f"test_tst{tid.split('-')[1]}_"),
                                encoding="utf-8")
                kill["added"].append({"tst": tid, "fault": kt.fault, "rid": rid})
                handled.add(label)
                progress += 1
            for j in res.value.judged:
                label = match_label(j.fault, list(by_label))
                if label and label not in handled:
                    kill["judged"].append({**j.model_dump(), "fault": label})
                    handled.add(label)
                    progress += 1
        eq = len(kill["judged"])
        kill["after"] = {"caught": before["caught"] + len(kill["added"]), "total": before["total"] - eq,
                         "equivalent": eq}
        log.log(deps.tests.name, "P5", f"Seeded-fault loop ({kill['rounds']} round(s)): {len(kill['added'])} test(s) "
                f"added, {len(kill['dropped'])} dropped, {eq} fault(s) judged equivalent or beyond the requirements — "
                f"caught {before['caught']}/{before['total']} → {kill['after']['caught']}/{kill['after']['total']}",
                kind="check")
        return {**summary, "kill": kill, "kill_ticket": state.get("ticket")}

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
        summary["repair"] = {**rep, "rounds": len(entries), "max": TEST_REPAIR_ROUNDS, "entries": entries}
        summary = _run_tests(state, summary)
        left = summary.get("failures") or []
        if failing(left) > before:  # a round never makes things worse (live run 2026-12-02: 105 → 61 passing)
            undo_repair(root)
            # undone and noted, not a stop: the next round sees why (one rule for every loop — 3 rounds, then
            # the developer; departure board 2026-12-12 ended after one worse round with two rounds left)
            entry["note"] = (f"round {entry['round']} made it worse ({before} → {failing(left)} failing tests) — "
                             "its changes were undone")
            entry["changed"], updates = [], {}
            log.log("orchestrator", "P5", entry["note"], level="warning", kind="repair_round", round=entry["round"])
            summary = _run_tests(state, summary)
            left = summary.get("failures") or []
        close_round(root)
        corrected = list(rep.get("corrected") or [])
        if _correct_wrong_ticket_tests(state, root, entry, corrected, log):
            summary["repair"]["corrected"] = corrected
            summary = _run_tests(state, summary)
            left = summary.get("failures") or []
        stop = entry.get("waits") or repair_stop(left, entries, TEST_REPAIR_ROUNDS)
        summary["repair"]["stopped"] = stop
        if not left:
            log.log("orchestrator", "P5", f"Every generated test passes after {len(entries)} repair round(s)",
                    kind="repair_round", round=len(entries))
        elif stop:
            log.log("orchestrator", "P5", f"Automatic repair stopped: {stop} — {sum(g['count'] for g in left)} "
                    "failure(s) left for the developer", level="warning", kind="repair_round", stopped=stop)
        if not (left and not stop):
            summary = _kill_survivors(state, summary)
        return {**updates, "test_summary": summary, "test_next": "tests_repair" if left and not stop else "test_gate"}

    def _correct_wrong_ticket_tests(state: EnvState, root: Path, entry: dict, corrected: list[str], log) -> bool:
        """The RepairAgent says a ticket's locked test (a bug's regression test, a code ticket's request test) is
        itself wrong: the TestAgent writes it once more from the ticket and that reason, now with the changed app's
        routes and pages in view; then the repair loop goes on. Once per test. Departure board CR-006 and
        tic-tac-toe CR-009 (2026-12-12): the request test fetched live data, or looked for the word "blue" in the
        visible text of a colour change; the RepairAgent could only change the code, so no right fix could pass."""
        store, done = ArtefactStore(state["project_root"]), False
        for g in entry.get("groups") or []:
            if g.get("classification") != "WRONG_REGRESSION_TEST" or deps.tests is None:
                continue
            model = store.load()
            for tid in g.get("tests") or []:
                cid = next((c for c, t in model.changes.items() if t.regression_test == tid), None)
                if cid is None or tid in corrected:
                    continue
                if _rewrite_ticket_test(state, root, model, cid, tid, f"An earlier test of this ticket was wrong: "
                                        f"{g.get('explanation', '')}"):
                    corrected.append(tid)  # once per test that was written again; a failed call is tried next round
                    log.log(deps.tests.name, "P5", f"{cid}: {tid} was wrong ({g.get('explanation', '')[:200]}) — "
                            "written once more by the TestAgent", kind="repair_round")
                    done = True
        return done

    def _rewrite_ticket_test(state: EnvState, root: Path, model, cid: str, tid: str, why: str) -> bool:
        """The TestAgent writes a ticket's locked test once more from the ticket and `why`, with the app's current
        routes and pages in view; its trace and file stay."""
        t, path = model.changes[cid], _regression_path(root, cid)
        if not path.is_file():
            return False
        src = path.read_text(encoding="utf-8")
        report = (f"{t.text}\n\n{why}\nWrite it again so it checks exactly what the ticket asks for, through the "
                  f"app's real public interface (its pages and routes below).\nThe earlier test was:\n{src[-3000:]}")
        try:
            reg = _with_retry(state, deps, f"correct {tid}", lambda: deps.tests.regression(
                model, cid, report, t.evidence, _requirement_of(model, t), api=web_api(root / CODE_DIR),
                pages=_pages(state, _routes_in(t.text))), agent=deps.tests.name, phase="P5")
        except StepFailed:
            return False
        new = replace_test_body(add_imports(src, reg.imports), tid, reg.body) if reg.body.strip() else None
        if new is None:
            return False
        path.write_text(new, encoding="utf-8")
        return True

    def _follow_the_design(state: EnvState, store: ArtefactStore, log) -> list[str]:
        """A ticket's locked test that imports what the changed code no longer has is written again before any
        repair sees it: the test follows the design, never the code the design changed (room booking rerun
        2026-12-12, CR-005: the repair re-created a StudyRoomService the refinement had split)."""
        root, model, done = Path(state["project_root"]), store.load(), []
        for cid, t in sorted(model.changes.items()):
            tid, path = t.regression_test, _regression_path(root, cid)
            if not tid or tid not in model.tests or not path.is_file():
                continue
            gone = stale_imports(path, root / CODE_DIR)
            if gone and _rewrite_ticket_test(state, root, model, cid, tid,
                                             f"The design changed: the code no longer has {', '.join(gone)}, "
                                             "which the earlier test imported."):
                log.log(deps.tests.name, "P5", f"{cid}: {tid} imported {', '.join(gone)}, which the changed design "
                        "no longer has — written again against the current code", kind="item_changed")
                done.append(tid)
        return done

    def _rewrite_tests(state: EnvState, store: ArtefactStore, rid: "str | list[str]", feedback: str = ""):
        """Replace the tests of some requirements in ONE call: new TST elements and modules; the others keep
        theirs."""
        log, model = deps.events(state["run_id"]), store.load()
        rids = [rid] if isinstance(rid, str) else list(rid)
        plan = {k: v for k, v in project_test_plan(model, state["project_root"]).items() if k in rids}
        pages = _pages(state)
        existing = existing_tests_text(Path(state["project_root"]) / TEST_DIR, {requirement_module(r) for r in rids})
        build = _with_retry(state, deps, f"tests {rid}", lambda: deps.tests.generate(model, plan, feedback, pages=pages,
                                                                                     existing=existing),
                            agent=deps.tests.name, phase="P5")
        old = [tid for tid, t in model.tests.items() if set(rids) & set(t.verifies)
               and getattr(t, "level", "") != "regression"]  # a bug's regression test stays
        build.patch.ops = [ModelOp(op="unlink", kind="trace", id=t.source, reason="tests rewritten",
                                   fields={"target": t.target, "type": t.type})
                           for t in model.traces if t.source in old] + \
                          [ModelOp(op="remove", kind="test_case", id=tid, reason="tests rewritten") for tid in old] + \
                          build.patch.ops
        for w in build.warnings:
            log.log(deps.tests.name, "P5", w, level="warning")
        applied = store.apply(build.patch)
        files = write_test_files(build, applied.resolved, store.load())
        for r in rids:
            module = Path(state["project_root"]) / TEST_DIR / requirement_module(r)
            content = next((c for rel, c in files.items() if rel.endswith(requirement_module(r))), None)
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
        redo = sorted({r for r in suspect if r in modules and requirement_changed(suspect[r])} |
                      {m for m, rid in modules.items() if rid in plan and not (root / m).exists()})
        kept = sorted(r for r in suspect if r not in redo)
        if kept:
            log.log("orchestrator", "P5", f"Kept the tests of {len(kept)} module(s): neither their requirements nor the "
                    "classes they call changed — they run again, and what fails goes to the RepairAgent")
        for rel in kept:
            notes[rel] = "re-run: " + suspect.pop(rel).removeprefix("suspect: ")
            approvals.pop(rel, None)  # still reviewed again: the design under it changed
        if redo:
            log.log(deps.tests.name, "P5", "Rewriting the tests of " + ", ".join(modules[r] for r in redo)
                    + " in one call", kind="item_changed")
            build = _rewrite_tests(state, store, [modules[r] for r in redo])
            summary["tokens"] = summary.get("tokens", 0) + build.tokens
        for rel in redo:
            why = suspect.get(rel, "new requirement").removeprefix("suspect: ")
            notes[rel], _ = f"rewritten: {why}", suspect.pop(rel, None)
            tickets.add_marks(store, state.get("ticket"), {f"{TEST_DIR}/{rel}": "changed"})
            approvals.pop(rel, None)
        for tid in _follow_the_design(state, store, log):
            notes[f"{REGRESSION_DIR}/{tid}"] = "rewritten: it imported what the changed design no longer has"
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
                    f"the code of each of {len(passing)} passing requirement(s)", kind="check")
            strength = check_strength(root, model, passing, deps.seeded_faults)
            for r in rows:
                if r["id"] in strength:
                    r["strength"] = strength[r["id"]]
            caught, total = (sum(s[k] for s in strength.values()) for k in ("caught", "total"))
            weak = [rid for rid, s in strength.items() if s["caught"] < s["total"]]
            log.log("orchestrator", "P5", f"Test strength: {caught} of {total} seeded fault(s) caught" +
                    (f"; faults survived in {', '.join(weak)}" if weak else ""), kind="check")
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
        can_repair = bool(summary.get("failures")) and not summary.get("blocked") and deps.repair is not None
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

    def _static_checks(store: ArtefactStore, root: Path, run) -> list[Check]:
        """P6 (ADR 0035): the deployed code against the design and the requirements, deterministically. Design and
        code must agree on every traced element (blocking); unsafe code blocks (NFR-02); a requirement without a
        passing test is reported (some cannot be tested automatically)."""
        model, code_root = store.load(), root / CODE_DIR
        out = []
        if code_root.exists():
            drift = [f for f in detect_drift(model, deps.code.adapter.extract_structure(code_root))
                     if f.kind in ("missing_in_code", "signature", "stale_trace")]
            out.append(Check("design and code agree", not drift, "every designed class, operation and signature is "
                             "in the code" if not drift else "; ".join(f.message for f in drift[:5])))
            files = {p.relative_to(code_root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                     for p in code_root.rglob("*.py") if "__pycache__" not in p.parts}
            bad = [p for p in code_problems(files) if "undefined name" not in p]
            out.append(Check("no unsafe code", not bad, "no eval/exec, shell or written-in secrets" if not bad
                             else "; ".join(bad[:5])))
        passed = {c.tst for c in run.cases if c.tst and c.outcome == "passed"}
        covered = {r for tid, t in model.tests.items() if tid in passed for r in t.verifies}
        missing = sorted(set(model.requirements) - covered)
        out.append(Check("every requirement has a passing test", not missing,
                         f"all {len(model.requirements)} requirement(s)" if not missing else
                         f"no passing test for {', '.join(missing)}", blocking=False))
        return out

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
                smoke.checks += _static_checks(store, root, run)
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
        if undone and series:
            series[-1]["note"] = undone
        stop = None if smoke.ok else "no RepairAgent in this run" if deps.repair is None else \
            next((e["waits"] for e in series[-1:] if e.get("waits")), None) or \
            repair_stop(deployment_failures(groups), series, REPAIR_ROUNDS) or (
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
            [*(["repair"] if deps.repair is not None and app_fails else []), "retry",
             "reject", "change_earlier"]
        reply = interrupt({"gate": "P6", "phase": "P6", **state.get("deploy_summary", {}),
                           "repairs": state.get("repairs") or [], "repair_rounds": state.get("repair_rounds") or 0,
                           "max_repair_rounds": REPAIR_ROUNDS,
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

    def _upstream(store: ArtefactStore, why: str, gaps: list[tuple[str, str]], source: str, phase: str, log,
                  raised_by: str | None = None) -> str | None:
        """A code change or fix that needs what the design does not allow (a public method the class diagram lacks, a
        changed designed signature): the code stays as designed and the design changes first, through a design
        ticket that goes the normal way (P2 review, P3 critique, code, tests, deployment). ADR 0035."""
        if not gaps:
            return None
        model = store.load()
        owner = {deps.code.adapter.module_of(model, c): c for c in model.classes} if deps.code else {}
        gaps = [(e or owner.get(p.split(":", 1)[0].strip(), ""), p) for e, p in gaps]
        text = (f"{why} needs changes the design does not allow yet:\n" + "\n".join(f"- {e}: {p}" for e, p in gaps)
                + "\nChange the design so this becomes possible (or say why it should be done differently).")
        same = next((k for k, t in model.changes.items() if t.state in tickets.OPEN_STATES and t.kind == "design"
                     and t.text == text), None)
        if same:
            return same
        cid = tickets.open_ticket(store, "design", text, None, source=source,
                                  evidence=f"raised by {raised_by}" if raised_by else "",
                                  seeds=sorted({e for e, _ in gaps if e in model.classes}))
        log.log("orchestrator", phase, f"Opened {cid}: the change goes upstream — {why} needs a design change",
                kind="ticket_opened")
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
            for k in ("stopped", "note"):
                if e.get(k):
                    row += f"\n  {e[k]}"
            if e.get("reverted"):
                row += f"\n  put back (made more tests fail): {', '.join(e['reverted'])}"
            if e.get("refusals"):
                row += "\n  refused by the system: " + "; ".join(e["refusals"])[:600]
            rows.append(row)
        return "\n".join(rows)

    def _follow_up(state: EnvState, phase: str, rnd: int, todo: list[dict], report, entry: dict,
                   history: list[dict], protected: dict, groups: list[dict]) -> object:
        """Spec D2, the small version (in place; the round's snapshot stays the undo point): run every test after
        the round's files are written. A predicted test that did not pass, or a test that passed before and fails
        now, is a miss; the misses go back to the RepairAgent with their evidence, at most MAX_FOLLOW_UPS times.
        Then the round is judged as before. A fix that waits for the design or the environment is not followed up."""
        root, log = Path(state["project_root"]), deps.events(state["run_id"])
        entry["follow_ups"], entry["missed"] = 0, []
        if report.design_gaps or any(r.kind == "environment_fault" for r in report.remaining) or not report.changed:
            return report
        # every test that failed before the round, also those waiting for the developer (not in `todo`): they are not
        # "broken by this round" (review 2026-12-11)
        failing_before = {x for g in [*groups, *todo] for x in g.get("tests") or []}
        predicted = set(report.predicts)
        for _ in range(MAX_FOLLOW_UPS):
            outcomes = {c.tst: c.outcome for c in run_tests(root).cases if c.tst}
            missed = [{"test": x, "predicted": "pass", "actual": outcomes.get(x, "did not run")}
                      for x in sorted(predicted) if outcomes.get(x) != "passed"]
            missed += [{"test": x, "predicted": "pass (it passed before this round)", "actual": o}
                       for x, o in sorted(outcomes.items())
                       if o in ("failed", "error") and x not in failing_before and x not in predicted]
            if not missed:
                break
            packs = evidence_pack(root, [{"key": m["test"], "tests": [m["test"]], "count": 1,
                                          "failure": f"{m['test']} was predicted to {m['predicted']}; it {m['actual']}"}
                                         for m in missed])
            for m, g in zip(missed, packs):
                m["evidence"] = g.get("evidence", "")
            log.log("orchestrator", phase, f"Round {rnd}: {len(missed)} test(s) did not do what the repair said "
                    f"({', '.join(m['test'] for m in missed[:8])}) — one follow-up call", kind="repair_round", round=rnd)
            try:
                fu = _with_retry(state, deps, f"repair round {rnd} follow-up", lambda: deps.repair.follow_up(
                    store_model(state), root, missed, phase, ToolContext(root), _round_history(history)),
                    agent=deps.repair.name, phase=phase)
            except StepFailed:
                break
            for rel, data in protected.items():  # the regression test stays the bug's definition here too
                (root / rel).write_bytes(data)
            entry["follow_ups"] += 1
            entry["missed"] = list(dict.fromkeys([*entry["missed"], *(m["test"] for m in missed)]))
            f = fu.value
            report = report.model_copy(update={
                "summary": f"{report.summary} · follow-up {entry['follow_ups']}: {f.summary}".strip(" ·"),
                "changed": [*report.changed, *f.changed], "remaining": [*report.remaining, *f.remaining],
                "design_gaps": [*report.design_gaps, *f.design_gaps], "refusals": [*report.refusals, *f.refusals]})
            log.log(deps.repair.name, phase, f"Follow-up {entry['follow_ups']}: {f.summary}",
                    tokens=fu.prompt_tokens + fu.completion_tokens, cached=fu.cached)
            if f.design_gaps or not f.changed:
                break
            predicted = set(f.predicts) or {m["test"] for m in missed}
        return report

    def store_model(state: EnvState):
        return ArtefactStore(state["project_root"]).load()

    def _repair_round(state: EnvState, phase: str, groups: list[dict], series: list[dict],
                     history: list[dict] | None = None, protect: set[str] = frozenset()) -> tuple[dict, EnvState]:
        """One repair round (ADR 0026, ADR 0035): ONE RepairAgent call that sees every failure, the whole code and
        the whole tests, and returns the files it changes. Code then checks what it did: a test it removed without
        setting it aside comes back; what it reports as a design conflict or an unclear requirement becomes a ticket
        for the developer, as in ADR 0026. `protect`: test files it may not change (a bug's regression test)."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        model, root = store.load(), Path(state["project_root"])
        rnd = len(series) + 1
        given_up = {g["key"] for e in series for g in e["groups"] if g.get("needs_developer")}
        todo = [g for g in groups if g["key"] not in given_up]
        # spec D1: the agent gets what each failing test really did, gathered before it is asked (the app's own
        # P6 checks are not tests: they keep their check output)
        todo = [g for g in todo if g.get("key") == "deployment"] + evidence_pack(
            root, [g for g in todo if g.get("key") != "deployment"])
        entry = {"round": rnd, "before": _signature(groups), "groups": [], "changed": [], "tickets": [],
                 "design_tickets": [], "stopped": None, "set_aside": []}
        history = [*(history or []), *[e for e in series if e not in (history or [])]]
        tests_before, aside_before = test_ids_in_files(root), set(set_aside(root))
        protected = {rel: (root / rel).read_bytes() for rel in protect if (root / rel).is_file()}
        cap = TEST_REPAIR_ROUNDS if phase == "P5" else REPAIR_ROUNDS
        log.log(deps.repair.name, phase, f"Repair round {rnd} of {cap}: one call over {len(todo)} failure "
                "group(s) with every file in view", kind="repair_round", round=rnd)
        output = "\n".join((g.get("output") or g["failure"]) for g in todo)[-6000:]
        try:
            res = _with_retry(state, deps, f"repair round {rnd}", lambda: deps.repair.repair(
                model, root, todo, phase, ToolContext(root, run_output={"p6" if phase == "P6" else "tests": output}),
                _round_history(history)), agent=deps.repair.name, phase=phase)
        except StepFailed as f:
            # only an exhausted budget stops; a provider that did not answer costs this round, not the loop
            # (tic-tac-toe 2026-12-12: ReadTimeouts for 15 minutes ended the repair with all three rounds unused)
            key = "stopped" if f.gate.get("reason") == "budget_exhausted" else "note"
            entry[key] = (f"the LLM budget is exhausted ({f.gate['message']})" if key == "stopped"
                          else f"the repair call failed: {f.gate['message']}")
            log.log("orchestrator", phase, entry[key], level="warning", kind="repair_round", round=rnd)
            return entry, {}
        report = res.value
        # the follow-ups first, so every guard below also covers what they wrote (review 2026-12-11: a follow-up
        # could delete a failing test past the restore)
        report = _follow_up(state, phase, rnd, todo, report, entry, history, protected, groups)
        for rel, data in protected.items():  # the regression test is the bug's definition: never rewritten
            if (root / rel).read_bytes() != data:
                (root / rel).write_bytes(data)
                # its reason is kept: if the test still fails it goes to the TestAgent as "this test is wrong"
                entry["regression_edit"] = next((c.why for c in report.changed if c.file.strip().lstrip("/") == rel
                                                 and c.why), "") or report.summary or "it changed the test"
                log.log("orchestrator", phase, f"{rel} is the regression test of the bug — the change to it was put "
                        f"back; its reason: {entry['regression_edit'][:200]}", level="warning")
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
        gap_ticket = _upstream(store, f"The repair in {phase}", [(g.element, g.problem) for g in report.design_gaps],
                               "repair_agent", phase, log, raised_by=state.get("ticket"))
        if gap_ticket:
            # the file whose fix needs a design change is not written in part: half of it broke a passing test
            # (club lending run 15). Only that file goes back; the round's other fixes stay (departure board and
            # room booking 2026-12-12: one new attribute threw away every good fix of the round). A round that is
            # worse for it is undone as a whole below, like any round.
            entry["design_tickets"].append(gap_ticket)
            gap_files = sorted({f"{CODE_DIR}/{deps.repair.adapter.module_of(model, g.element)}"
                                for g in report.design_gaps if g.element in model.classes})
            if len(gap_files) < len({g.element for g in report.design_gaps}):
                undo_code(root)  # a gap without a known file: nothing of the fix stays
                changed = {}
            else:
                undo_files(root, gap_files)
                changed = {f: w for f, w in changed.items() if f not in gap_files}
            entry["waits"] = (f"the fix needs a design change first ({gap_ticket}) — "
                              + (f"{', '.join(gap_files)} not written" if changed else "its code was not written"))
            log.log("orchestrator", phase, entry["waits"], level="warning", kind="repair_round", round=rnd)
        left_by_test = {t: r for r in report.remaining for t in r.tests}
        left_untested: list = []
        entry["refusals"] = list(report.refusals)
        shown = failures_text(todo, limit=30_000)  # exactly what the agent was given
        for r in report.remaining:  # what the agent may not or could not change: tickets, as in ADR 0026
            if r.kind == "environment_fault":
                if environment_fault_accepted(r, shown):
                    fault = {"file": r.file, "reason": r.reason, "evidence": r.evidence}
                    entry["environment_fault"] = fault
                    entry["waits"] = f"environment problem in {r.file}: {r.reason}"
                    out = root / ".env-run" / "environment-faults.jsonl"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with out.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps({"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                             "phase": phase, "round": rnd, **fault}) + "\n")
                    log.log(deps.repair.name, phase, entry["waits"], level="warning", kind="environment_fault",
                            round=rnd)
                else:
                    why = ("it names a file the agent may change" if agent_may_write(r.file) else
                           "its evidence is not in the failures it was shown")
                    unsolved = r.model_copy(update={"kind": "unsolved",
                                                    "reason": f"environment fault not accepted ({why}): {r.reason}"})
                    for t in r.tests:
                        left_by_test[t] = unsolved
                continue
            if r.kind == "spec_ambiguity":
                rid = next((x for t in r.tests if t in model.tests for x in model.tests[t].verifies
                            if x in model.requirements), next((x for x in r.elements if x in model.requirements), None))
                cid = next((k for k, t in store.load().changes.items() if t.state in tickets.OPEN_STATES
                            and t.kind == "requirement" and t.text == r.reason), None) or tickets.open_ticket(
                    store, "requirement", r.reason, rid, source="repair_agent", evidence=output[-2000:])
                entry["tickets"].append(cid)
                log.log(deps.repair.name, phase, f"Opened {cid}: {r.reason}", kind="ticket_opened")
            elif r.kind == "design_conflict":
                # no target: a class ID is not a diagram; the change goes over the whole design, seeded by the
                # classes the agent named (a class ID as target ended as "Unknown target", ADR 0035)
                cid = next((k for k, t in store.load().changes.items() if t.state in tickets.OPEN_STATES
                            and t.kind == "design" and t.text == r.reason), None) or tickets.open_ticket(
                    store, "design", r.reason, None, source="repair_agent", evidence=output[-2000:],
                    seeds=[x for x in r.elements if x in model.classes])
                entry["design_tickets"].append(cid)
                log.log(deps.repair.name, phase, f"Opened {cid}: {r.reason}", kind="ticket_opened")
            else:
                continue
            for t in r.tests:
                left_by_test[t] = r.model_copy(update={"reason": f"{r.reason} → ticket {cid}"})
            if not r.tests:  # about a check without tests (P6: the app does not start)
                left_untested.append(r.model_copy(update={"reason": f"{r.reason} → ticket {cid}"}))
        for g in todo:
            # a group without tests takes what was left without tests: else an unclear requirement behind a P6
            # check was never "for the developer", and the rounds asked the same question to the cap
            mine = [left_by_test[t] for t in g.get("tests") or [] if t in left_by_test] or (
                left_untested if not g.get("tests") else [])
            ge = {"key": g["key"], "rid": g.get("rid"), "tests": g.get("tests", []), "frames": [], "file": "",
                  "fix": "", "classification": "REPAIR", "explanation": report.summary or "",
                  "action": "changed " + ", ".join(sorted(changed)) if changed else "nothing changed"}
            if mine:
                r = mine[0]
                ge.update(classification=r.kind.upper(), explanation=r.reason,
                          needs_developer=r.kind in ("design_conflict", "spec_ambiguity", "environment_fault"),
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

    def _drift(state: EnvState) -> list[dict]:
        return drift_rows(state["project_root"], deps.code.adapter)

    def p7_gate(state: EnvState) -> EnvState:
        """After a deployment that runs: the ticket queue, and the drift between design and code with the two
        directions to repair it (ENV-64). Pure interrupt node."""
        store = ArtefactStore(state["project_root"])
        reply = interrupt({"gate": "P7", "phase": "P7", "tickets": tickets.rows(store),
                           "deploy": state.get("deploy_summary") or {}, "earlier": _earlier(state, True),
                           "notice": state.get("p7_notice") or "", "drift": _drift(state),
                           "options": ["open_ticket", "work_ticket", "reject_ticket", "undo_ticket", "repair_drift", "retriage", "keep_kind",
                                       "accept_suggestion", "dismiss_suggestion"]})
        return {"review_action": reply, "outcome": "", "p7_notice": ""}

    def _repair_drift(state: EnvState, store: ArtefactStore, direction: str) -> EnvState:
        """ENV-64: the developer chooses the direction. design_from_code: one design ticket — the DesignAgent takes
        over what the code does; code_from_design: one code ticket — the CodeAgent follows the design.
        Both go the normal ticket way (review gates, tests, deployment)."""
        log, drift = deps.events(state["run_id"]), _drift(state)
        if not drift:
            return {"review_action": None, "p7_next": "p7_gate", "p7_notice": "Design and code agree: no drift."}
        if direction == "design_from_code":
            model = store.load()
            owner = {deps.code.adapter.module_of(model, c): c for c in model.classes} if deps.code else {}
            seeds = sorted({owner[d["file"]] for d in drift if d.get("file") in owner})
            # only the differences, only their classes: tic-tac-toe 2026-12-12, one hand-written method made the
            # DesignAgent change 24 elements in 5 views and marked 10 code files for re-checking
            text = ("Bring the design in line with the code (drift found in P7). Add or change exactly these "
                    "members in the class diagram, with the signatures the code has, and nothing else:\n"
                    + "\n".join(f"- {d['message']}" for d in drift))
            cid = tickets.open_ticket(store, "design", text, seeds=seeds or None, source="drift")
            log.log("developer", "P7", f"Drift: the design follows the code — {cid} ({len(drift)} difference(s))",
                    kind="ticket_opened")
            return {"review_action": None, "ticket": cid, "p7_next": "design_ticket"}
        files = sorted({d["file"] for d in drift if d.get("file")})
        cid = tickets.open_ticket(store, "code", "Bring the code in line with the design (drift found in P7):\n"
                                  + "\n".join(f"- {d['message']}" for d in drift),
                                  target=files[0] if len(files) == 1 else None)
        log.log("developer", "P7", f"Drift: the code follows the design — {cid} ({len(drift)} difference(s))",
                kind="ticket_opened")
        done = _work_code_ticket(state, store, cid, store.load().changes[cid], "P7", request_test=False)
        if done is None:
            return {"review_action": None, "p7_next": "p7_gate"}
        return {**done, "p7_next": "code_gate"}

    def p7_apply(state: EnvState) -> EnvState:
        """Open, reject or start working on a ticket. Requirement and design tickets are change requests on
        their target (ADR 0014); code tickets are one change of the app with the ticket as the request; bug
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
            chosen = None if kind == "auto" else kind
            triage = _triage(state, store, text, chosen, "P7")  # every ticket gets a second opinion (ADR 0035)
            seeds: list[str] = []
            suggestion = None
            if triage:
                found, t_target, seeds, why = triage
                if chosen is None:
                    kind, target = found, target or t_target
                elif found != chosen:  # the developer decides: shown on the ticket, never applied silently
                    suggestion = (found, why)
            elif kind == "auto":
                kind = "requirement"
            if kind == "design" and target and target not in {i["key"] for i in p2_items(
                    store.load(), state.get("design_generated") or [])}:
                target = None  # a design ticket's target is a diagram; anything else: over the whole design
            cid = tickets.open_ticket(store, kind, text, target, seeds=seeds or None)
            if suggestion:
                tickets.set_state(store, cid, "open", f"the ChangeAnalyst thinks this is a {suggestion[0]} change",
                                  suggested_kind=suggestion[0], suggestion=suggestion[1])
            log.log("developer", "P7", f"Opened {cid} ({kind}): {text[:100]}", kind="ticket_opened")
            return {"review_action": None, "p7_next": "p7_gate"}
        if action == "repair_drift":
            return _repair_drift(state, store, fields.get("direction") or "code_from_design")
        cid = act.get("item") or fields.get("ticket")
        if action in ("accept_suggestion", "dismiss_suggestion"):  # spec D9
            t = store.load().changes.get(cid or "")
            if t is None or t.state != "suggested":
                log.log("orchestrator", "P7", f"{cid} is not a suggestion", level="warning")
                return {"review_action": None, "p7_next": "p7_gate"}
            accept = action == "accept_suggestion"
            tickets.set_state(store, cid, "open" if accept else "rejected",
                              "accepted by the developer" if accept else "dismissed by the developer")
            log.log("developer", "P7", f"{'Accepted' if accept else 'Dismissed'} the suggestion {cid}",
                    kind="ticket_status")
            return {"review_action": None, "p7_next": "p7_gate"}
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
        if action in ("retriage", "keep_kind"):
            new = (fields.get("kind") or t.suggested_kind or t.kind) if action == "retriage" else t.kind
            if new not in ("requirement", "design", "code", "bug"):
                new = t.kind
            note = f"re-triaged as {new} by the developer" if new != t.kind else f"kept as {t.kind} by the developer"
            tickets.set_state(store, cid, t.state, note, kind=new, suggested_kind=None, suggestion="",
                              target=None if new != t.kind else t.target)
            log.log("developer", "P7", f"{cid}: {note}", kind="ticket_status")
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
            agent, model, state["description"], request, answered),
            agent=agent.name, phase="P7")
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
            exit_ = {} if _retriaged(t) or not state.get("deploy_commit") else {
                "suggested_kind": "bug", "suggestion": "no requirement needs to change — the requirements may already "
                f"say this, so the app not doing it would be a bug: {cs.reason or ''}"[:500]}
            tickets.set_state(store, cid, "open", "the assessment found no requirement to change: " + (cs.reason or "—"),
                              **exit_)
            return {"ticket_next": state.get("ticket_origin") or "p7_gate", "ticket": None}
        try:
            applied = store.apply(patch)
        except PatchError as e:  # an invalid change set never stops the run (live run 2026-12-05): it goes back
            tickets.set_state(store, cid, "open", f"the change set could not be applied: {e}")
            log.log("orchestrator", "P1", f"{cid}: the change set could not be applied ({e}) — the ticket stays open; "
                    "ask again or describe the change differently", level="error")
            return {"ticket_next": state.get("ticket_origin") or "p7_gate", "ticket": None}
        marks = {applied.resolved.get(k, k): v for k, v in marks.items()}
        rule_marks = {k: v for k, v in marks.items() if k.startswith("BR-")}  # rules: no requirement checks
        marks = {k: v for k, v in marks.items() if k not in rule_marks}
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
        left = store.load().requirements
        marks = {k: ("removed" if v != "removed" and k not in left else v) for k, v in marks.items()}
        marks.update(rule_marks)
        counts = {k: list(marks.values()).count(k) for k in ("changed", "new", "removed")}
        tickets.set_state(store, cid, "fixing", f"change set: {counts['changed']} changed, {counts['new']} new, "
                          f"{counts['removed']} removed" + (f"; fundamental — {cs.reason}" if cs.fundamental else ""),
                          seeds=[x for x in seeds if x in store.load().requirements or x in store.load().rules],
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

    def _repair(state: EnvState, store: ArtefactStore, label: str, attempt: int = 1) -> list[tuple[str, object]]:
        """The open consistency findings, fixed in ONE call over the whole design; the agent says for each whose
        fault it is (design / requirement / check). A later attempt is told these survived its earlier ones."""
        open_ = _findings(store.load(), state.get("design_generated") or [])
        if not open_:
            return []
        request = ((f"Attempt {attempt} of {FIX_ROUNDS}: these findings are STILL open after your earlier attempt(s) "
                    "— the design as it is now is below; change what the message names. " if attempt > 1 else "")
                   + "Fix these consistency findings, each only if the design is at fault; for each one say in "
                   "\"verdicts\" whose fault it is (design / requirement / check) and why, with \"finding\" = "
                   "the key in brackets:\n" + "\n".join(f"- [{f.key}] {f.message}" for f in open_))
        done = _revise_design(state, store, request, f"{label} — consistency")
        return [("design", done)] if done and done.changes else []

    def _design_change_set(state: EnvState, store: ArtefactStore, view: str | None, request: str,
                           origin_changes: list, label: str) -> dict:
        """Record a design change as a design ticket with marks and an impact summary (ADR 0017). The change itself
        is one call over the whole design, so every view it needed is already changed; a design ticket without a
        target makes that call here. Requirements are never edited here."""
        if view is None and not origin_changes:
            done = _revise_design(state, store, request, label)
            origin_changes = list(done.changes) if done else []
        return _record_change_set(state, store, view, request, origin_changes, label, "", [])

    def _record_change_set(state, store, view, request, origin_changes, label, reason, revised) -> dict:
        log, generated = deps.events(state["run_id"]), state.get("design_generated") or []
        marks: dict[str, str] = {}
        for c in origin_changes:  # a class added by one view and placed by a later one stays "new"
            if c.kind != "trace" and marks.get(c.id) not in ("new", "removed"):
                marks[c.id] = {"add": "new", "remove": "removed"}.get(c.op, "changed")
        placed: dict[str, str] = {}
        for c in [*origin_changes, *(x for _, applied in revised for x in applied.changes)]:
            moved = {(x or {}).get("component") for x in (c.before, c.after)} if c.kind == "design_class" else set()
            for k in moved - {None} if len(moved) > 1 else ():  # a class placed in a component: the component
                placed.setdefault(k, "changed")  # diagram changed, but not the component's other classes
        upd: dict = {}
        reached = {i["view"] for i in p2_items(store.load(), generated) if set(i["ids"]) & (set(marks) | set(placed))}
        if not state.get("ticket") and reached <= {view}:
            return upd  # a change that stays inside its own view: no change set to record
        cid = state.get("ticket") or tickets.open_ticket(store, "design", request, target=view, source="developer")
        if not state.get("ticket"):
            tickets.set_state(store, cid, "fixing", f"design change set from {VIEW_TITLES.get(view, 'a ticket')}")
        tickets.add_marks(store, cid, {**{k: v for k, v in placed.items() if k not in marks}, **marks})
        notes, conflicts = dict(state.get("review_notes") or {}), dict(state.get("design_conflicts") or {})
        for v, applied in revised:
            for i in _view_items(store, generated, v, applied):
                notes[i["key"]] = f"{cid} · updated for: {request[:100]}"
        changed_ids = {k for k in marks if k in owners_of(store.load())}
        # the assessment has just looked at every view: within the design nothing more is suspect; the closure
        # still reaches the code files and test modules
        design_ids = {x for i in p2_items(store.load(), generated) for x in i["ids"]}
        # drift_sync: only the drift repair itself leaves code and tests alone; room booking rerun 2026-12-12
        # (CR-008): refinement changed two signatures inside the drift ticket, P4 updated 0 files and stopped on drift
        prop = _propagate({**state, "ticket": cid, "review_notes": notes}, store, changed_ids, f"{cid}", design_ids,
                          drift_sync=label == cid)
        total = len(set(owners_of(store.load()).values()))
        views = {v for v, _ in revised} | ({view} if view else set()) | {  # the views the one call changed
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

    def _design_scope(store: ArtefactStore, generated: list[str], cid: str | None) -> list[str]:
        """The design elements a ticket changed and their direct neighbours: what a P3 round after a change
        reviews. Empty: the ticket did not change the design."""
        model = store.load()
        t = model.changes.get(cid or "")
        if t is None:
            return []
        items = p2_items(model, generated)
        design_ids = {x for i in items for x in i["ids"]}
        changed = {x for x in t.marks if x in design_ids}
        if not changed:
            return []
        # neighbours: the classes a changed class is associated with, and the elements of the small diagrams
        # (sequences, state machines) it appears in — the overview diagrams hold everything and would scope nothing
        near = {e for a in model.associations.values() if {a.source, a.target} & changed for e in (a.source, a.target)}
        near |= {x for i in items if i["key"].startswith(("sequence:", "state:")) and set(i["ids"]) & changed
                 for x in i["ids"]}
        return sorted(changed | near)

    def critique(state: EnvState) -> EnvState:
        """P3, ADR 0020 / ADR 0035: the DesignCritic reviews the design whenever it changed — whatever kind of ticket
        changed it. A new design is reviewed whole once; every later round (after applied findings, or for a ticket
        that changed the design) only reviews what changed and what shares a diagram with it. A scoped round that
        finds nothing ends refinement on its own; at most MAX_P3_ROUNDS rounds, then the developer decides."""
        log, store = deps.events(state["run_id"]), ArtefactStore(state["project_root"])
        generated = state.get("design_generated") or []
        upd: dict = {}
        cid, rnd = state.get("ticket"), (state.get("p3_round") or 0) + 1
        if state.get("p3_ticket"):  # the ticked findings were applied and approved in P2
            pt = state["p3_ticket"]
            scope = _design_scope(store, generated, pt)
            upd["p3_ticket"] = None
            if state.get("p3_own") and pt in store.load().changes:  # opened by P3 itself: done once approved
                tickets.set_state(store, pt, "closed", "applied in P3 and approved in P2")
                upd.update(ticket=None, ticket_stage="", code_suspect={}, test_suspect={})
            if rnd > MAX_P3_ROUNDS or not scope:
                log.log(deps.critic.name, "P3", f"{pt}: the applied findings were approved in P2 — refinement done",
                        kind="phase_approved")
                return {**upd, "p3_done": True, "p3_next": _after_p3()}
        elif not state.get("p3_done"):
            scope = []  # a new design: the whole of it
        elif cid and state.get("p3_for") != cid:
            scope = _design_scope(store, generated, cid)
            if not scope:  # the ticket did not change the design: nothing to refine
                return {"p3_next": _after_p3()}
            rnd = 1
            upd["p3_for"] = cid
        else:
            return {"p3_next": _after_p3()}
        model = store.load()
        rules = [f for f in _findings(model, generated) if not scope or set(f.ids) & set(scope)]
        log.log(deps.critic.name, "P3", f"Critique round {rnd} of {MAX_P3_ROUNDS}: {len(rules)} rule finding(s); the "
                "critic reviews " + (f"what changed ({len(scope)} element(s))" if scope else "the whole design"),
                kind="phase_started")
        decided = set(state.get("p3_decided") or [])
        found, warnings, r = _with_retry(state, deps, "critique the design", lambda: deps.critic.critique(
            model, [f"{f.rule} {'+'.join(f.ids)}: {f.message}" for f in rules], scope or None, decided),
            agent=deps.critic.name, phase="P3")
        for w in warnings:
            log.log(deps.critic.name, "P3", w, level="warning")
        items = [{"source": "rules", "rule": f.rule, "kind": "inconsistency" if not f.rule.startswith("COV-REQ") else
                  "uncovered_requirement", "view": FIXED_IN.get(f.rule, ""), "elements": list(f.ids),
                  "requirements": [i for i in f.ids if i in model.requirements], "why": f"{f.rule}: {f.message}",
                  "suggestion": ""} for f in rules]
        items += [{"source": "critic", **f.model_dump()} for f in found]
        for it in [i for i in items if i["source"] == "rules" and finding_key(i) in decided]:
            log.log(deps.critic.name, "P3", f"already decided: {finding_key(it)}")
        items = [i for i in items if i["source"] != "rules" or finding_key(i) not in decided]
        for n, it in enumerate(items, 1):
            it["key"] = f"F{n}"
        log.log(deps.critic.name, "P3", f"{len(items)} finding(s) in round {rnd}"
                + (": " + "; ".join(f"{i['key']} {i['kind']}" for i in items) if items else " — the design looks sound"),
                tokens=r.prompt_tokens + r.completion_tokens, cached=r.cached, kind="critique")
        # a finding that does not affect the app (diagram notation, layout, naming taste) is a note, never a reason
        # for another round: refinement ends when nothing else is left (tic-tac-toe 2026-12-11: every refinement ran
        # into its cap, round 3 asking for include/extend arrows and getters)
        notes = [i for i in items if i["source"] == "critic" and not i.get("affects_app", True)]
        for i in notes:
            log.log(deps.critic.name, "P3", f"Note, diagram only ({i['kind']}): {i['why']}")
        if scope and not items or items and len(notes) == len(items):
            return {**upd, "p3_round": rnd, "p3_findings": [], "p3_done": True, "p3_next": _after_p3()}
        return {**upd, "phase": "P3", "p3_round": rnd, "p3_findings": items, "p3_notice": "", "p3_next": "gate"}

    def p3_gate(state: EnvState) -> EnvState:
        """P3 gate: the findings of this round; tick some and apply them, or approve the design as it is."""
        reply = interrupt({"gate": "P3", "phase": "P3", "round": state.get("p3_round") or 1, "max_rounds": MAX_P3_ROUNDS,
                           "findings": state.get("p3_findings") or [], "notice": state.get("p3_notice") or "",
                           "options": ["apply", "approve", "reject", *(["change_earlier"] if deps.change else [])]})
        action = reply.get("action")
        if action == "reject":
            return {"outcome": "rejected", "p3_next": "rejected"}
        if action == "change_earlier":  # ask for a change: the ChangeAnalyst decides where it starts (ADR 0030)
            return {"review_action": {**reply, "origin": "p3_gate"}, "p3_next": "change_request"}
        if action == "apply":
            return {"review_action": reply, "p3_next": "apply"}
        deps.events(state["run_id"]).log("developer", "P3", f"Design approved after {state.get('p3_round') or 1} "
                                         "critique round(s)", kind="phase_approved")
        dismissed = [finding_key(f) for f in state.get("p3_findings") or []]  # shown and not applied (spec D8)
        return {"p3_done": True, "review_action": None, "p3_next": _after_p3(),
                "p3_decided": list(dict.fromkeys([*(state.get("p3_decided") or []), *dismissed]))}

    def p3_apply(state: EnvState) -> EnvState:
        """Apply the ticked findings in ONE call over the whole design (IDs survive by name), recorded as one design
        ticket; P2 reviews the changed diagrams, then refinement is done."""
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
        store = ArtefactStore(state["project_root"])
        own = not state.get("ticket")  # during a ticket the findings are part of it; otherwise P3 records its own
        cid = state.get("ticket") or tickets.open_ticket(store, "design", request, source="developer")
        tickets.set_state(store, cid, "fixing", f"P3 round {state.get('p3_round') or 1}: findings {keys}")
        st = {**state, "ticket": cid}
        if not own:  # inside a ticket refinement polishes what the ticket changed, it does not redesign the app
            request += ("\nThis refinement is part of ticket " + cid + ": keep every existing class with its name; "
                        "change or add only what these findings ask for, and remove or rename a class only if a "
                        "finding names it.")
        before = store.load()
        done = _revise_design(st, store, request, f"{cid} (P3 {keys})")
        changes = list(done.changes) if done else []
        gone = unnamed_class_removals(changes, picked) + unnamed_member_removals(before, store.load(), picked)
        if not own and gone:
            # departure board 2026-12-12: three rounds in a line-filter ticket removed four classes and renamed the
            # clock; the code update could not follow and P4 stopped. Undone, then once more with the list.
            store.reset(("model",))
            log.log("orchestrator", "P3", f"{cid}: the update removed or renamed {', '.join(gone)}, which no finding "
                    "names — undone, asked once more to keep them", level="warning")
            done = _revise_design(st, store, request + "\nYour previous answer removed or renamed " + ", ".join(gone)
                                  + ": keep these classes and members exactly as they are.", f"{cid} (P3 {keys}, again)")
            changes = list(done.changes) if done else []
            if unnamed_class_removals(changes, picked) or unnamed_member_removals(before, store.load(), picked):
                store.reset(("model",))
                log.log("orchestrator", "P3", f"{cid}: the update still removed what no finding names — left out",
                        level="warning")
                changes = []
            tickets.set_state(store, cid, "fixing", f"P3 round {state.get('p3_round') or 1}: findings {keys}")
        upd = _record_change_set(st, store, None, request, changes, f"{cid} (P3 {keys})", "", []) if changes else {}
        if not changes and not upd.get("code_suspect") and not (upd.get("review_notes") or {}):
            if own:
                tickets.set_state(store, cid, "rejected", "the DesignAgent changed nothing for these findings")
            return {"review_action": None, "p3_next": "gate",
                    "p3_notice": "The DesignAgent changed nothing for these findings — say in the comment what to "
                                 "change and apply again, or approve the design."}
        upd["p3_decided"] = list(dict.fromkeys([*(state.get("p3_decided") or []), *(finding_key(f) for f in picked)]))
        return {**upd, "ticket": cid, "phase": "P2", "p3_ticket": cid, "p3_own": own, "review_action": None,
                "design_next": "", "outcome": "", "p3_next": "design_gate"}

    def design_ticket(state: EnvState) -> EnvState:
        """A P7 design ticket without a target (ADR 0017): the DesignAgent decides which views change, as a design
        change set over the whole design; the developer reviews the marked diagrams in P2 and goes forward."""
        store, cid = ArtefactStore(state["project_root"]), state["ticket"]
        t = store.load().changes[cid]
        tickets.set_state(store, cid, "fixing", "design change set over the whole design")
        upd = _design_change_set(state, store, None, t.text, [], cid)
        if not store.load().changes[cid].impact:  # nothing changed: no empty P2 review (live run 2026-12-03)
            why = (upd.get("design_reason") or "no view needs to change").strip()
            exit_ = {} if _retriaged(t) else {"suggested_kind": "code", "suggestion": "the design needs no change "
                                              f"for it — maybe only the code does: {why}"[:500]}
            tickets.set_state(store, cid, "open", f"the DesignAgent changed nothing: {why}", **exit_)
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
        """A fundamental change (ADR 0016): ONE call rebuilds the design so it fits the changed requirements (IDs
        survive by name); what it changes is marked and propagated to code and tests."""
        log, cid = deps.events(state["run_id"]), state["ticket"]
        t = store.load().changes[cid]
        if not any(i["status"] == "suspect" for i in p2_items(store.load(), state.get("design_generated") or [])):
            return {}
        changed = "\n".join(requirement_text(store.load(), r) for r in t.seeds if r in store.load().requirements)
        log.log(deps.design.name, "P2", f"Rebuilding the design for {cid}", kind="item_changed")
        done = _revise_design(state, store, f"Requirement change {cid}: {t.text}\nThe changed requirements:\n"
                              f"{changed}\nRebuild the design so it fits them.", f"{cid} rebuild")
        if not done or not done.changes:
            return {}
        tickets.add_marks(store, cid, {c.id: {"add": "new", "remove": "removed"}.get(c.op, "changed")
                                       for c in done.changes if c.kind != "trace"})
        design_ids = {x for i in p2_items(store.load(), state.get("design_generated") or []) for x in i["ids"]}
        return _propagate(state, store, {c.id for c in done.changes if c.kind != "trace"}, f"{cid} rebuild",
                          design_ids)  # the rebuild was the whole design: only code and tests are left suspect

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

    def _retriaged(t) -> bool:
        """A ticket re-routes at most once: after the developer decided its kind, no path suggests another."""
        return any(h.note.startswith(("re-triaged", "kept as")) for h in t.history)

    def _not_reproduced(store: ArtefactStore, root: Path, cid: str, tid: str, case, output: str, log) -> EnvState:
        """The regression test passes (or does not run): it and its TestCase go, the ticket goes back with a
        request for detail — no fix is attempted on a guess."""
        _drop_regression(store, root, cid, tid, "did not reproduce the bug")
        why = "the regression test passes on the current code" if case else \
            "the regression test did not run:\n" + output.strip()[-1500:]
        t = store.load().changes[cid]
        if case is not None and not _retriaged(t):
            # the app does what the test checks: maybe the report asks for behaviour no requirement states — a
            # wrong-kind exit, confirmed by the developer (ADR 0035)
            tickets.set_state(store, cid, "open", f"{why} — not reproduced", suggested_kind="requirement",
                              suggestion="the app already does what a test of the report checks; if the report asks "
                              "for behaviour no requirement states, it is a requirement change")
        else:
            tickets.set_state(store, cid, "cannot_reproduce", f"{why}\n— describe the steps and the expected result")
        log.log("orchestrator", "P7", f"{cid} could not be reproduced: {why}", level="warning", kind="ticket_status")
        return {"bug_next": "p7_gate", "phase": "P7", "ticket": None}

    def _dropped_imports_hint(warnings: list[str]) -> str:
        """The imports the system dropped, told to the next attempt: the agent cannot see that its import vanished
        and wrote the same one again (departure board 2026-12-12, http.server twice)."""
        gone = [w for w in warnings if "not allowed in tests" in w]
        return ("" if not gone else "\nThese imports were DROPPED, so their names were undefined: " + "; ".join(gone)
                + ". Do not use them again. Allowed: the standard library except network clients (http.server and "
                "socketserver are allowed for a local stand-in), app.*, pytest and fastapi.testclient. To see what "
                "the app sends to an external service, replace the function that sends it with monkeypatch.")

    def bug_reproduce(state: EnvState) -> EnvState:
        """Write ONE regression test from the bug report and run it. Red = reproduced → fix. Green = the bug is
        not reproduced → back to the developer, and no fix is attempted on a guess."""
        log, store, cid = deps.events(state["run_id"]), ArtefactStore(state["project_root"]), state["ticket"]
        model, root = store.load(), Path(state["project_root"])
        t = model.changes[cid]
        log.log(deps.tests.name, "P7", f"Reproducing {cid}: writing a regression test", kind="ticket_status")
        for old_cid, old_tid in regressions_to_drop(model, keep=MAX_REGRESSION_TESTS - 1):
            _drop_regression(store, root, old_cid, old_tid, "the regression suite keeps the newest "
                             f"{MAX_REGRESSION_TESTS} tests")
            log.log("orchestrator", "P7", f"Let {old_tid} of the closed {old_cid} go: the regression suite keeps the "
                    f"newest {MAX_REGRESSION_TESTS}", kind="ticket_status")
        evidence, pages = t.evidence, _pages(state, _routes_in(t.text))
        for attempt in (1, 2, 3):  # up to 3 rounds, like every loop (ADR 0037)
            reg = _with_retry(state, deps, f"reproduce {cid}", lambda: deps.tests.regression(
                store.load(), cid, t.text, evidence, _requirement_of(model, t), api=web_api(root / CODE_DIR),
                pages=pages),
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
            early = fails_before_bug_check(path.read_text(encoding="utf-8"), path.name, run.output, case.message)
            if early is None:
                break
            _drop_regression(store, root, cid, tid, "failed before its bug check")
            log.log("orchestrator", "P7", f"{cid}: {tid} failed before its bug check, so it reproduced nothing — "
                    f"{early}", level="warning", kind="ticket_status")
            if attempt == 3:
                tickets.set_state(store, cid, "cannot_reproduce", f"the regression test failed before its bug check "
                                  f"three times: {early}\n— describe the steps and the expected result")
                return {"bug_next": "p7_gate", "phase": "P7", "ticket": None}
            evidence = (t.evidence + "\n\n" if t.evidence else "") + (
                "Your previous test failed BEFORE the bug check, so it reproduced nothing:\n" + early +
                "\nFix the steps (allowed values, the right routes, data created first) so the test reaches the "
                "bug check." + _dropped_imports_hint(reg.warnings))
        tickets.set_state(store, cid, "reproduced", f"{tid} fails: {case.message[:200]}", regression_test=tid,
                          evidence=(t.evidence + "\n\n" if t.evidence else "") + case.message[:2000])
        log.log("orchestrator", "P7", f"{cid} reproduced: {tid} fails on the current code", kind="ticket_status",
                tokens=reg.llm.prompt_tokens + reg.llm.completion_tokens, cached=reg.llm.cached)
        return {"bug_next": "bug_fix", "fix_rounds": 0, "phase": "P7"}

    def _agent_bug_fix(state: EnvState, store: ArtefactStore, cid: str, t, tid: str, rnd: int, before: dict) -> EnvState:
        """A reproduced bug fixed by the RepairAgent (ADR 0028): it sees the failing regression test and every file,
        changes the code and runs the tests itself; the regression test itself stays as written."""
        log, root = deps.events(state["run_id"]), Path(state["project_root"])
        reg = next((rel for x, rel in test_ids_in_files(root).items() if x == tid), None)
        save_before_repair(root)
        group = {"key": cid, "rid": None, "tests": [tid], "count": 1, "regression": True,
                 "failure": f"{cid}: {t.text}\nThe regression test {tid} reproduces it and fails:\n{t.evidence}\n"
                            "(If this regression test itself checks something the requirement and the bug report do "
                            "not say, do not change it: report it as wrong_regression_test.)"}
        group["output"] = group["failure"]  # the agent is shown the output: it must carry the hint too
        entry, _ = _repair_round(state, "P7", [group], [], [], protect={reg} if reg else set())
        close_round(root)
        wrong = next((g for g in entry["groups"] if g.get("classification") == "WRONG_REGRESSION_TEST"), None)
        if not wrong and reg and entry.get("regression_edit") and next(
                (c.outcome for c in run_tests(root, paths=[reg]).cases if c.tst == tid), None) != "passed":
            # room booking film, CR-002: it changed the test's too-short password and said why; putting the change
            # back and dropping the reason made two right fixes fail. Its edit is its report that the test is wrong.
            wrong = {"explanation": entry["regression_edit"]}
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
            undo_code(root)  # the fix waits for the decision upstream: the code stays as deployed
            first = (entry["design_tickets"] + entry["tickets"])[0]
            opened = ", ".join(entry["design_tickets"] + entry["tickets"])
            tickets.set_state(store, cid, "open", f"waiting for {opened}: the fix needs a change upstream first — "
                              f"{entry.get('summary') or ''}"[:600], blocked_by=first)
            log.log("orchestrator", "P7", f"{cid} waits for {opened}; it is picked up again when {first} is deployed",
                    kind="ticket_status")
            return {"bug_next": "p7_gate", "ticket": None,
                    "p7_notice": f"{cid} needs a change upstream first: work {opened}, then {cid} comes back."}
        why = f"{tid} still fails" if after.get(tid) != "passed" else f"the fix broke {', '.join(broke)}" if broke \
            else "nothing in the code changed"
        if broke or after.get(tid) != "passed":
            undo_repair(root)  # a fix that did not work never stays in the code
        log.log("orchestrator", "P7", f"Fix attempt {rnd} for {cid} did not work: {why}", level="warning",
                kind="ticket_status")
        if rnd >= MAX_FIX_ROUNDS:
            tickets.set_state(store, cid, "reproduced", f"{MAX_FIX_ROUNDS} fix attempts did not work: {why} — the "
                              "code is back to the deployed version")
            return {"bug_next": "p7_gate", "fix_rounds": rnd, "ticket": None}
        return {"bug_next": "bug_fix", "fix_rounds": rnd}

    def bug_fix(state: EnvState) -> EnvState:
        """Fix a reproduced bug: one RepairAgent round with the failing regression test, the whole code and the
        whole tests in view; then the regression test must pass and every test that passed before must still pass.
        The developer then reviews the changed files in P4 and the change goes forward to a deployment."""
        store, cid = ArtefactStore(state["project_root"]), state["ticket"]
        model, root = store.load(), Path(state["project_root"])
        t, rnd = model.changes[cid], (state.get("fix_rounds") or 0) + 1
        before = {c.tst: c.outcome for c in run_tests(root).cases if c.tst}
        tickets.set_state(store, cid, "fixing", f"fix attempt {rnd} of {MAX_FIX_ROUNDS}")
        return _agent_bug_fix(state, store, cid, t, t.regression_test, rnd, before)

    def _correct_regression(state: EnvState, store: ArtefactStore, root: Path, cid: str, analysis, log) -> EnvState:
        """The RepairAgent says the regression test itself is wrong: the TestAgent writes it again from the bug report
        and that reason, still without seeing the code, and it must fail again on the current code — then the fix
        goes on.
        Once per ticket; it is not a fix attempt. Kaffeekasse run 2026-12-04: the test built its own TestClient,
        the app's database never existed, and two right fixes were thrown away because the test could not pass."""
        model = store.load()
        t, path = model.changes[cid], _regression_path(root, cid)
        tid = t.regression_test
        src = path.read_text(encoding="utf-8")
        report = (f"{t.text}\n\nAn earlier regression test for this bug was wrong: {analysis.explanation}\n"
                  f"{analysis.fix}\nThe wrong test was:\n{src[-3000:]}")
        reg = _with_retry(state, deps, f"correct {tid}", lambda: deps.tests.regression(
            model, cid, report, t.evidence, _requirement_of(model, t), api=web_api(root / CODE_DIR),
            pages=_pages(state, _routes_in(t.text))),
            agent=deps.tests.name, phase="P7")
        for w in reg.warnings:
            log.log(deps.tests.name, "P7", w, level="warning")
        new = replace_test_body(add_imports(src, reg.imports), tid, reg.body) if reg.body.strip() else None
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
        for cid, t in store.load().changes.items():  # what waited for a closed ticket comes back (ADR 0035)
            if t.blocked_by in done and t.state in tickets.OPEN_STATES:
                tickets.set_state(store, cid, "reproduced" if t.regression_test else "open",
                                  f"{t.blocked_by} is deployed: work this again", blocked_by=None)
                log.log("orchestrator", "P7", f"{cid} is back in the queue: {t.blocked_by} is deployed",
                        kind="ticket_status")
        if done:  # an upstream ticket a closed ticket raised and nothing waits for: solved without it (ADR 0035)
            closed = list(done)
            waiting = {t.blocked_by for t in store.load().changes.values()
                       if t.blocked_by and t.state in tickets.OPEN_STATES}
            for cid, t in store.load().changes.items():
                if t.kind == "design" and t.state == "open" and cid not in waiting \
                        and (t.evidence or "").removeprefix("raised by ") in closed:
                    # departure board 2026-12-12: CR-004 was opened when a repair needed a design change; the next
                    # round solved it without one, the ticket stayed open and asked for work nobody needed
                    by = t.evidence.removeprefix("raised by ")
                    tickets.set_state(store, cid, "rejected", f"closed by the system: {by} deployed and passing "
                                      "without this design change, so nothing waits for it")
                    log.log("orchestrator", "P7", f"{cid} is no longer needed: {by} went through without it",
                            kind="ticket_status")
                    done.append(cid)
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
