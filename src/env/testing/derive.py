"""Test plan (A16) derived deterministically from the approved model — no LLM decides *what* is tested.

The plan comes from requirements AND design (ADR 0025), each planned case with its oracle quoted verbatim, so the
expected value comes from the requirement or the design and not from the code (oracle problem, testing lecture):

- per acceptance criterion: the acceptance case; a *boundary* case when it names a quantity or a limit; a
  *negative* case when it promises an outcome (that outcome must not happen for invalid input);
- per business rule of the requirement (derived from it, or carried by an operation that realises it): a
  *negative* case (the rule violated) and, if the rule is a comparison, a *boundary* case;
- per operation of a design class (interfaces skipped): a *unit* happy-path case and one per referenced rule;
- per sequence diagram: one *scenario* case per path (main path, or each branch of its `alt` fragments);
- for a web app (FastAPI routes found in the code): one *system* case per use case flow through the HTTP API.

Every case belongs to ONE requirement (its test module, `04-tests/test_req_NNN.py`); design elements reach a
requirement through the trace links. A requirement nothing reaches is listed in `TestPlan.untested`.
The TestAgent only fills in how to exercise the interface; it never sees the implementation.
"""

# implements: ENV-40

import re
from dataclasses import dataclass
from pathlib import Path

from env.artefacts.model import DesignClass, Operation, ProjectModel, SequenceDiagram

from .webapi import web_api

# which prompt writes a case (env.agents.test): the case kinds
ACCEPTANCE, UNIT, SCENARIO, SYSTEM = "acceptance", "unit", "scenario", "system"
QUANTITY = re.compile(r"\d|\b(at most|at least|maximum|minimum|max|min|up to|within|more than|less than|fewer than|"
                      r"exceeds?|limit|longer than|shorter than)\b|[<>≤≥]", re.I)
REJECTION = re.compile(r"\b(reject\w*|refuse\w*|error\w*|invalid|denied|den(y|ies)|not|no|never|fails?|"
                       r"cannot|can't|unchanged|warn\w*|prevent\w*|block\w*)\b", re.I)
COMPARISON = re.compile(r"[<>≤≥]|\d|\b(at most|at least|before|after|more than|less than|maximum|minimum)\b", re.I)


@dataclass(frozen=True)
class PlannedCase:
    requirement: str  # REQ-… — the test module the case is written into
    oracle_ref: str  # AC-/BR-/OP-/SEQ-/UC- the expected values come from
    oracle_quote: str  # the oracle, verbatim
    technique: str = "acceptance"  # acceptance | boundary | negative | happy path | scenario | system
    kind: str = ACCEPTANCE  # which prompt writes it: acceptance | unit | scenario | system
    level: str = "unit"  # TestCase.level: unit | scenario | integration
    focus: str = ""  # what this particular case must check, beyond the oracle
    refs: tuple[str, ...] = ()  # further model elements the case verifies (OP-, BR-, SEQ-, UC-)
    context: str = ""  # system cases: the HTTP API they may call


class TestPlan(dict[str, list[PlannedCase]]):
    """Requirement ID → planned cases, plus the requirements nothing could be planned for."""

    __test__ = False  # not a pytest class

    def __init__(self, *args, untested: list[str] | None = None, **kw):
        super().__init__(*args, **kw)
        self.untested = untested or []

    def by_kind(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for cases in self.values():
            for c in cases:
                out[c.technique] = out.get(c.technique, 0) + 1
        return out

    def summary(self) -> str:
        kinds = ", ".join(f"{n} {k}" for k, n in sorted(self.by_kind().items(), key=lambda kv: -kv[1]))
        return f"{sum(map(len, self.values()))} case(s) for {len(self)} requirement(s)" + (f" ({kinds})" if kinds else "")


def _criterion(a) -> str:
    return f"Given {a.given}, when {a.when}, then {a.then}"


def _signature(cls: DesignClass, op: Operation) -> str:
    params = ", ".join(f"{p.name}: {p.type.name}" for p in op.params)
    ret = f" -> {op.returns.name}{'[]' if op.returns.collection == 'list' else ''}" if op.returns else ""
    return f"{cls.name}.{op.name}({params}){ret}"


class _Traces:
    """Which requirements a design element reaches through the trace links (ordered, most direct first)."""

    def __init__(self, model: ProjectModel):
        self.m = model
        self.up: dict[str, list[str]] = {}
        for t in model.traces:
            self.up.setdefault(t.source, []).append(t.target)

    def reqs(self, *ids: str) -> list[str]:
        out = [t for i in ids for t in self.up.get(i, []) if t in self.m.requirements]
        return list(dict.fromkeys(out))

    def rules_of(self, rid: str) -> list[str]:
        derived = [t.source for t in self.m.traces if t.target == rid and t.type == "derives" and t.source in self.m.rules]
        # a rule no requirement derives counts for the requirements of the operations that enforce it
        carried = [b for c in self.m.classes.values() for o in c.operations if rid in self.reqs(o.id)
                   for b in o.rule_refs if b in self.m.rules and not self.reqs(b)]
        return list(dict.fromkeys(derived + carried))

    def of_use_case(self, uid: str) -> list[str]:
        return self.reqs(uid)

    def of_sequence(self, seq: SequenceDiagram) -> list[str]:
        ops = [m.op_ref for m in seq.messages if m.op_ref]
        via_ops = [r for o in ops for r in self.of_operation(o)]
        return list(dict.fromkeys(self.reqs(seq.id) + self.of_use_case(seq.use_case) + via_ops))

    def of_operation(self, op_id: str) -> list[str]:
        cls, op = self.owner(op_id)
        if op is None:
            return []
        rules = [r for b in op.rule_refs for r in self.reqs(b)]
        concept = self.reqs(cls.realises_concept) if cls.realises_concept else []
        return list(dict.fromkeys(self.reqs(op_id) + rules + self.reqs(cls.id) + concept))

    def owner(self, op_id: str) -> tuple[DesignClass | None, Operation | None]:
        for c in self.m.classes.values():
            for o in c.operations:
                if o.id == op_id:
                    return c, o
        return None, None


def _pick(candidates: list[str], preferred: list[str] = ()) -> str | None:
    """The owning requirement: the one a referenced rule derives from, else the most directly traced one."""
    return next(iter(preferred), candidates[0] if candidates else None)


def _requirement_cases(model: ProjectModel, tr: _Traces, rid: str) -> list[PlannedCase]:
    """Acceptance cases first (in criterion order), then boundaries, then negatives — a stable index per criterion."""
    r = model.requirements[rid]
    acc = [PlannedCase(rid, a.id, _criterion(a)) for a in r.acceptance]
    boundary, negative = [], []
    for a in r.acceptance:
        text = _criterion(a)
        if QUANTITY.search(f"{a.given} {a.when} {a.then}"):
            boundary.append(PlannedCase(rid, a.id, text, "boundary", focus=(
                "Boundary values of this criterion: the value exactly at the limit it names and the next valid value "
                "beyond it, which breaks no other rule (on 30-minute slots: 2 h 30 min, not 2 h 1 min) "
                "(or the smallest / empty input); assert which side is accepted and which is not.")))
        if not REJECTION.search(a.then):
            negative.append(PlannedCase(rid, a.id, text, "negative", focus=(
                "Negative case: the same action when the precondition (Given) does not hold or the input is invalid "
                "(empty, unknown, out of range): the promised outcome must NOT happen — expect a rejection or an "
                "unchanged state.")))
    for bid in tr.rules_of(rid):
        b = model.rules[bid]
        quote = f"{bid} {b.name}: {b.condition}"
        negative.append(PlannedCase(rid, bid, quote, "negative", refs=(bid,), focus=(
            "Violate this business rule: the operation that enforces it must reject the input (exception or "
            "falsy / error result) and change nothing.")))
        if COMPARISON.search(b.condition):
            boundary.append(PlannedCase(rid, bid, quote, "boundary", refs=(bid,), focus=(
                "Boundary of this business rule: the value exactly at its limit (allowed or not, as the condition "
                "says) and the next valid value beyond it, which breaks no other rule.")))
    return acc + boundary + negative


def _unit_cases(model: ProjectModel, tr: _Traces) -> list[PlannedCase]:
    out = []
    for cid, cls in model.classes.items():
        if cls.stereotype == "interface":
            continue
        for op in cls.operations:
            if op.abstract:
                continue
            reqs = tr.of_operation(op.id)
            rid = _pick(reqs)
            if rid is None:
                continue
            sig = _signature(cls, op)
            r = model.requirements[rid]
            out.append(PlannedCase(rid, op.id, f"{sig} — realises {rid} {r.name}: {r.description}", "happy path", UNIT,
                                   "unit", refs=(op.id, cid), focus=(
                                       f"Unit test of {sig}: construct {cls.name} with valid values, call it with valid "
                                       "arguments, assert the return value and the object's state afterwards.")))
            for bid in op.rule_refs:
                if bid not in model.rules:
                    continue
                b = model.rules[bid]
                owner = _pick(reqs, tr.reqs(bid))
                out.append(PlannedCase(owner, bid, f"{bid} {b.name}: {b.condition}", "negative", UNIT, "unit",
                                       refs=(op.id, cid, bid), focus=(
                                           f"Unit test of {sig} with arguments that violate {bid}: it must reject them "
                                           "(exception or falsy / error result) and change nothing.")))
    return out


FAILURE = re.compile(r"error|invalid|corrupt|fail|exception|denied|reject|not found|unknown|too (long|large|many)")
# not "missing": a missing data file is often the normal start (an empty list), not a failure — an error type on
# the branch still marks it (live run 2026-12-03, SEQ-004)
NO_FAILURE = re.compile(r"^(no|without) (error|errors|failure|problem)s?$")
HANDLER = re.compile(r"^(error|errors|failure|failed|exception)$")  # the reaction to a failure, not a condition


def _fails(guard: str, msgs: list) -> bool:
    """Whether a branch is the failure branch of its fragment: its guard says so ([corrupt], [invalid], [not found]
    — but not [no error]), or it answers with an error type."""
    g = guard.lower().strip("[] ")
    if NO_FAILURE.match(g):
        return False
    return bool(FAILURE.search(g)) or any(m.kind == "return" and re.search(r"(Error|Exception)\b", m.args or "")
                                          for m in msgs)


def _paths(seq: SequenceDiagram) -> list[tuple[str, list]]:
    """(branch label, messages) — the main path, or one path per guard of each `alt` fragment, the other fragments
    filled in so the path can happen. Two kinds of fragment: a CONDITION ([valid]/[invalid], [found]/[not found],
    [valid]/[corrupt]) and a HANDLER ([no error]/[error]: the reaction to a failure elsewhere). Conditions fail one
    at a time, the others taking their normal branch; a handler follows: it takes its failure branch exactly when
    a condition failed. Live run 2026-12-03: every other fragment took its FIRST branch, so `file [corrupt]` was
    combined with `render [no error]` — a test that expects a corrupt file to show no error. Paths that come out
    the same are planned once."""
    groups: dict[str, list[str]] = {}
    for m in seq.messages:
        if m.alt_group:
            guards = groups.setdefault(m.alt_group, [])
            if (m.alt_guard or "else") not in guards:
                guards.append(m.alt_guard or "else")
    if not groups:
        return [("main path", list(seq.messages))]
    branch = {(g, guard): [m for m in seq.messages if m.alt_group == g and (m.alt_guard or "else") == guard]
              for g, guards in groups.items() for guard in guards}
    fails = {k: _fails(k[1], msgs) for k, msgs in branch.items()}
    handler = {g for g, guards in groups.items()
               if any(fails[(g, x)] and HANDLER.match(x.lower().strip("[] ")) for x in guards)}

    def normal(g: str) -> str:
        return next((x for x in groups[g] if not fails[(g, x)]), groups[g][0])

    def failing(g: str) -> str:
        return next((x for x in groups[g] if fails[(g, x)]), groups[g][0])

    out: dict[tuple, tuple[str, list]] = {}  # the messages of a path -> (its label, the messages)
    for g, guards in groups.items():
        for guard in guards:
            failed = fails[(g, guard)]
            cause = g if failed and g not in handler else None
            if failed and g in handler:  # an error page needs a failed condition: the first one there is
                cause = next((o for o in groups if o not in handler and any(fails[(o, x)] for x in groups[o])), None)
            pick = {o: (guard if o == g else failing(o) if o == cause or (o in handler and cause) else normal(o))
                    for o in groups}
            msgs = [m for m in seq.messages if not m.alt_group or (m.alt_guard or "else") == pick[m.alt_group]]
            out.setdefault(tuple(m.id for m in msgs), (" + ".join(f"{k} {v}" for k, v in pick.items()), msgs))
    return list(out.values())


def _message_text(model: ProjectModel, seq: SequenceDiagram, tr: _Traces, msgs) -> str:
    names = {}
    for p in seq.participants:
        el = model.actors.get(p.ref) or model.classes.get(p.ref) or model.components.get(p.ref)
        names[p.id] = el.name if el else p.ref
    lines = []
    for n, m in enumerate(msgs, 1):
        cls, op = tr.owner(m.op_ref) if m.op_ref else (None, None)
        call = f"{cls.name}.{op.name}({m.args})" if op else (m.args or m.kind)
        guard = f" {m.alt_guard}" if m.alt_guard else ""
        rule = f" (rule {m.rule_ref}: {model.rules[m.rule_ref].condition})" if m.rule_ref in model.rules else ""
        lines.append(f"{n}.{guard} {names.get(m.source, m.source)} → {names.get(m.target, m.target)}: "
                     f"{m.kind} {call}{rule}")
    return "; ".join(lines)


def _scenario_cases(model: ProjectModel, tr: _Traces) -> list[PlannedCase]:
    out = []
    for sid, seq in model.sequences.items():
        reqs = tr.of_sequence(seq)
        if not reqs:
            continue
        uc = model.use_cases.get(seq.use_case)
        for label, msgs in _paths(seq):
            rules = [m.rule_ref for m in msgs if m.rule_ref]
            rid = _pick(reqs, [r for b in rules for r in tr.reqs(b)]) if label != "main path" else reqs[0]
            title = f"{sid} {seq.name} ({uc.name if uc else seq.use_case}, {seq.scenario}, {label})"
            out.append(PlannedCase(rid, sid, f"{title}: {_message_text(model, seq, tr, msgs)}", "scenario", SCENARIO,
                                   "scenario", refs=tuple(dict.fromkeys([sid, seq.use_case, *(m.op_ref for m in msgs
                                                                                              if m.op_ref)])),
                                   focus=(f"Follow this scenario ({label}) step by step through the classes' public "
                                          "operations, in the order of the messages; assert the result of every call "
                                          "and the final state the scenario implies.")))
    return out


def _system_cases(model: ProjectModel, tr: _Traces, web_api: str) -> list[PlannedCase]:
    out = []
    for uid, uc in model.use_cases.items():
        reqs = tr.of_use_case(uid)
        if not reqs:
            continue
        flows = [("main flow", uc.main_flow), *[(f"alternative flow '{k}'", v) for k, v in uc.alt_flows.items()]]
        for label, steps in flows:
            rules = [s.rule_ref for s in steps if s.rule_ref]
            rid = _pick(reqs, [r for b in rules for r in tr.reqs(b)]) if label != "main flow" else reqs[0]
            text = " / ".join(s.text for s in steps) or uc.description
            post = f" Post-condition: {uc.post}." if uc.post and label == "main flow" else ""
            out.append(PlannedCase(rid, uid, f"{uid} {uc.name}, {label}: {text}.{post}", "system", SYSTEM,
                                   "integration", refs=(uid,), context=web_api, focus=(
                                       f"System test of the use case {uc.name} ({label}) through the running web API: "
                                       "use the `client` fixture (a fresh FastAPI TestClient), send the requests a user "
                                       "would, assert status codes and the JSON the next request returns.")))
    return out


TESTS_PER_REQ = 3  # cases for a requirement WITHOUT acceptance criteria (ADR 0035)


def capped(cases: list[PlannedCase], cap: int) -> list[PlannedCase]:
    """One case per acceptance criterion, all of them, plus one end-to-end system case (through the web app a user
    uses) when there is one — room booking 2026-12-05 passed 137 class-level tests while no page could book a room.
    Boundary, negative, unit and scenario cases only for a requirement without criteria, up to `cap`: the
    test-volume experiment of 2026-12-11 (every derived case, 192 tests) gave 11 % wrong tests, most of them
    negative cases whose outcome no requirement states, and added 1.5 % line coverage; the cap of three per
    requirement had left 9 of 35 criteria untested."""
    acs = [c for c in cases if c.technique == "acceptance"]
    reserved = [c for c in cases if c.kind == SYSTEM][:1] if cap > 1 or acs else []
    if acs:
        keep = acs + reserved
    else:
        keep = reserved + [c for c in cases if c not in reserved][:max(0, cap - len(reserved))]
    return [c for c in cases if c in keep]


def derive_test_plan(model: ProjectModel, scope: set[str] | None = None, web_api: str = "",
                     cap: int = TESTS_PER_REQ) -> TestPlan:
    """Requirement ID → planned cases (requirement cases first, then unit, scenario, system).

    `web_api`: the HTTP routes of the generated web app (`env.testing.webapi.web_api`); empty for a CLI app, so no
    system cases are planned. Requirements without any case are listed in `.untested` (shown as untested)."""
    tr = _Traces(model)
    plan = TestPlan()
    for rid in model.requirements:
        plan[rid] = _requirement_cases(model, tr, rid)
    for c in _unit_cases(model, tr) + _scenario_cases(model, tr) + (_system_cases(model, tr, web_api) if web_api else []):
        plan[c.requirement].append(c)
    if cap > 0:  # 0: every derived case (what the derivation can find, before the pipeline's cap)
        for rid, cases in plan.items():
            plan[rid] = capped(cases, cap)
    untested = [rid for rid, cases in plan.items() if not cases]
    out = TestPlan({rid: cases for rid, cases in plan.items() if cases and (scope is None or rid in scope)},
                   untested=[rid for rid in untested if scope is None or rid in scope])
    return out


def project_test_plan(model: ProjectModel, project_root: Path | str, scope: set[str] | None = None) -> TestPlan:
    """The plan for a generated project: system cases only when its code is a web app (FastAPI routes found)."""
    return derive_test_plan(model, scope, web_api(Path(project_root) / "03-code"))
