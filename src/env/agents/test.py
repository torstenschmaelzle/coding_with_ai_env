"""TestAgent (P5): turns planned test cases into pytest code — without ever seeing the implementation.

Oracle firewall (ADR 0008): the agent gets the requirement, the planned cases with their quoted oracle (an
acceptance criterion, business rule, operation contract, sequence path or use case flow — env.testing.derive)
and the *interface rendered from the design* (`PythonAdapter.scaffold`: signatures and docstrings, every
body `raise NotImplementedError`); system cases also get the web app's routes (env.testing.webapi). It never
reads `03-code/`, so expected values come from the requirement and design, not from what the code does.
One call per requirement and case kind (prompts test.cases / test.unit / test.scenario / test.system), at
most CHUNK cases each, run in parallel (ADR 0025); the tests of a requirement stay in its one module.
Domain-shaped output (ADR 0013): per planned case a function body; code adds names, IDs and markers.
"""

# implements: ENV-40, NFR-01

import ast
import os
from concurrent.futures import as_completed
import builtins
import re
from dataclasses import dataclass, field, replace

from pydantic import BaseModel

from env.adapters.python import PythonAdapter, dedent_body, docstring
from env.artefacts.model import ProjectModel
from env.artefacts.ops import ModelOp, ModelPatch
from env.llm.client import LLMClient, LLMResult
from env.llm.usage import ScopedPool
from env.testing.derive import ACCEPTANCE, SCENARIO, SYSTEM, UNIT, PlannedCase, TestPlan
from env.testing.edit import checks_something, drop_contradicted_asserts, never_none

from .prompts import load_prompt

PROMPTS = {ACCEPTANCE: "test.cases", UNIT: "test.unit", SCENARIO: "test.scenario", SYSTEM: "test.system"}
CHUNK = 8  # planned cases per call: keeps each answer small enough to stay complete and valid

# Tests run in a subprocess without secrets (env.testing.runner), so ordinary stdlib test tooling is fine.
_STD = (r"datetime|decimal|enum|pathlib|json|re|uuid|dataclasses|typing|os|sys|io|contextlib|tempfile|shutil|subprocess|"
        r"inspect|math|collections|itertools|functools|string|textwrap|importlib|"
        # room booking 2026-12-05: tests using random/time/sqlite3 were dropped, their planned cases left untested
        r"random|time|sqlite3|csv|html|hashlib|base64|copy|operator|calendar|zoneinfo|statistics|fractions|secrets")
_MOD = rf"(app(\.[a-z_][a-z0-9_]*)*|{_STD}|pytest)( as [A-Za-z_]\w*)?"  # `import app.x as y` is harmless too
ALLOWED_IMPORT = re.compile(rf"^(from (app(\.[a-z_][a-z0-9_]*)*|{_STD}|unittest\.mock|fastapi\.testclient) "
                            rf"import [\w, ()*]+|import {_MOD}(, {_MOD})*)$")
# a double of an application class (room booking 2026-12-05: Mock(spec=Booking) expecting one particular method)
DOUBLES = re.compile(r"\b(Mock|MagicMock|NonCallableMock|create_autospec)\(|\bpatch\.object\(|\bpatch\([\"']app\.(?!clock)")
# the time is set on app.clock only (every app's single time source); a patch of `now` on a service object or a
# module that imported it reaches nothing (room booking 2026-12-05: monkeypatch.setattr(room_service, "now", …))
CLOCK_PATCH = re.compile(r"""monkeypatch\.setattr\(\s*(?:(?!clock\s*,)[\w.]+\s*,\s*["'](now|today)["']"""
                         r"""|["']app\.[\w.]+\.(now|today)["'])""")


def use_test_clock(body: str) -> tuple[str, bool]:
    """Point every patch of `now`/`today` at `app.clock`. Returns (body, changed)."""
    new = CLOCK_PATCH.sub(lambda m: f'monkeypatch.setattr(clock, "{m.group(1) or m.group(2)}"', body)
    return new, new != body


FIXTURES = ("tmp_path", "tmp_path_factory", "monkeypatch", "capsys", "capfd", "caplog", "client", "other_client")


class DTest(BaseModel):
    case: int  # index into the planned cases of this requirement
    name: str  # short snake_case description
    body: str  # the statements of the test function (arrange / act / assert)


class TestDraft(BaseModel):
    imports: list[str] = []
    tests: list[DTest]


class DAllTest(DTest):
    requirement: str  # REQ-… whose planned case this test is


class AllTestsDraft(BaseModel):
    imports: list[str] = []
    tests: list[DAllTest]


@dataclass
class TestBuild:
    patch: ModelPatch
    # handle of each TestCase -> (function name suffix, body, imports), written once IDs are known
    functions: dict[str, tuple[str, str]] = field(default_factory=dict)
    imports: dict[str, list[str]] = field(default_factory=dict)  # requirement -> imports
    module_of: dict[str, str] = field(default_factory=dict)  # handle -> requirement
    fixtures: dict[str, list[str]] = field(default_factory=dict)  # handle -> pytest fixtures the body uses
    warnings: list[str] = field(default_factory=list)
    tokens: int = 0
    cached: bool = True


def interface(model: ProjectModel) -> str:
    """The design as Python stubs — what the tests may call. No implementation, by construction."""
    files = PythonAdapter().scaffold(model)
    return "\n\n".join(f"# --- {path}\n{src}" for path, src in sorted(files.items()) if src.strip())


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "case"


def _bound(tree: ast.AST) -> set[str]:
    """Names a body binds itself (assignments, loops, with/except targets, imports, nested defs, parameters)."""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            out.add(n.name)
    return out


def import_line(text: str) -> str:
    """An import line; a bare module name ("re", as the LLM sometimes answers) means `import re`."""
    text = text.strip()
    return f"import {text}" if re.fullmatch(r"[A-Za-z_][\w.]*", text) else text


def merge_imports(module: list[str], lines: list[str]) -> tuple[list[str], list[str]]:
    """Add one call's import lines to its module's header (in place). A line that binds a name another header line
    already binds differently (`import datetime` vs `from datetime import datetime`) would shadow it for every test
    of the module; it is returned as a *local* import for the tests of this call instead.
    Returns (lines added to the header, local lines)."""
    added, local = [], []
    for line in dict.fromkeys(lines):
        if line in module:
            continue
        if imported_names([line]) & imported_names(module):
            local.append(line)
        else:
            module.append(line)
            added.append(line)
    return added, local


def imported_names(imports: list[str]) -> set[str]:
    """The names a module's import lines bind."""
    out: set[str] = set()
    for line in imports:
        try:
            out |= _bound(ast.parse(line))
        except SyntaxError:
            continue
    return out


def check_names(body: str, imports: list[str]) -> tuple[list[str], list[str]]:
    """(import lines to add, names still undefined) for a test body, given the module's imports, the pytest fixtures
    and the builtins. A stdlib module used as `name.attr` gets its `import name` (live to-do run: `NameError: name
    'inspect' is not defined`); any other unknown name cannot be guessed and is returned as undefined."""
    tree = ast.parse(f"def f():\n{body}\n")
    known = _bound(tree) | imported_names(imports) | set(FIXTURES) | set(dir(builtins)) | {"pytest"}
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    as_module = {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    add, undefined = [], []
    for name in sorted(used - known):
        if name in as_module and ALLOWED_IMPORT.match(f"import {name}"):
            add.append(f"import {name}")
        else:
            undefined.append(name)
    return add, undefined


def _indent(body: str) -> str:
    lines = dedent_body(body).splitlines()
    # the LLM may or may not indent; normalise to 4 spaces relative to the least indented line
    pad = min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0)
    return "\n".join("    " + l[pad:] if l.strip() else "" for l in lines)


class TestAgent:
    name = "TestAgent"
    phase = "P5"

    def __init__(self, llm: LLMClient, workers: int = 8, one_call: bool | None = None):
        self.llm = llm
        self.workers = workers
        # lean mode (default): every test in ONE call that sees all requirements (ADR 0034)
        self.one_call = os.environ.get("ENV_LEAN", "1") == "1" if one_call is None else one_call

    def _one(self, model: ProjectModel, rid: str, kind: str, cases: list[PlannedCase], iface: str,
             feedback: str) -> LLMResult[TestDraft]:
        r = model.requirements[rid]
        planned = "\n".join(f"{i}: ({c.technique}) [{c.oracle_ref}] {c.oracle_quote}"
                            + (f"\n   Check: {c.focus}" if c.focus else "") for i, c in enumerate(cases))
        rules = "\n".join(f"- {bid} {b.name}: {b.condition}" for bid, b in model.rules.items()) or "(none)"
        return self.llm.call(self.name, load_prompt(PROMPTS[kind]), {
            "requirement": f"{rid} {r.name}: {r.description}", "cases": planned, "rules": rules,
            "interface": iface, "feedback": feedback or "(none)", "api": cases[0].context or "(none)"},
            TestDraft, phase=self.phase)

    def _per_requirement(self, model, plan, iface, feedback, progress) -> list:
        jobs: list[tuple[str, str, list[int]]] = []  # (rid, kind, indices of its cases in the requirement's plan)
        for rid, cases in plan.items():
            for kind in PROMPTS:
                idx = [i for i, c in enumerate(cases) if c.kind == kind]
                jobs += [(rid, kind, idx[k:k + CHUNK]) for k in range(0, len(idx), CHUNK)]
        with ScopedPool(max_workers=self.workers) as pool:
            futures = [((rid, kind, idx), pool.submit(self._one, model, rid, kind, [plan[rid][i] for i in idx], iface,
                                                     feedback)) for rid, kind, idx in jobs]
            job_of = {fut: job for job, fut in futures}
            # report each call as it finishes: a live run (2026-12-02) showed nothing for 12 minutes, then 27 lines
            for n, fut in enumerate(as_completed(job_of), 1):
                if progress and not fut.exception():
                    (rid, kind, _), res = job_of[fut], fut.result()
                    progress(f"{rid}: {len(res.value.tests)} {kind} test(s) written ({n} of {len(jobs)} calls)", res)
        return [(job, fut.result()) for job, fut in futures]

    def _all(self, model, plan, iface, feedback, progress) -> list:
        """ONE call for every planned case of every requirement; split back per requirement so the checks below are
        the same as for per-requirement calls. Room booking 2026-12-06: 40 parallel calls wrote 137 tests that did
        not agree with each other on how to set the app up."""
        cases = []
        for rid, planned in plan.items():
            r = model.requirements.get(rid)
            cases.append(f"{rid} {r.name if r else ''}:")
            cases += [f"  {i}: ({c.technique}) [{c.oracle_ref}] {c.oracle_quote}" + (f"\n     Check: {c.focus}"
                                                                                       if c.focus else "")
                      for i, c in enumerate(planned)]
        api = next((c.context for planned in plan.values() for c in planned if c.context), "")
        rules = "\n".join(f"- {bid} {b.name}: {b.condition}" for bid, b in model.rules.items()) or "(none)"
        res = self.llm.call(self.name, load_prompt("test.all"), {
            "cases": "\n".join(cases), "rules": rules, "api": api or "(none)", "interface": iface,
            "feedback": feedback or "(none)"}, AllTestsDraft, phase=self.phase)
        if progress:
            progress(f"{len(res.value.tests)} test(s) for {len(plan)} requirement(s) written in one call", res)
        out, first = [], True
        for rid, planned in plan.items():
            mine = [DTest(case=t.case, name=t.name, body=t.body) for t in res.value.tests
                    if t.requirement.strip() == rid]
            part = replace(res, value=TestDraft(imports=res.value.imports, tests=mine),
                           prompt_tokens=res.prompt_tokens if first else 0,
                           completion_tokens=res.completion_tokens if first else 0)
            first = False
            out.append(((rid, "all", list(range(len(planned)))), part))
        known = set(plan)
        stray = [t.requirement for t in res.value.tests if t.requirement.strip() not in known]
        if stray and progress:
            progress(f"{len(stray)} test(s) named a requirement without planned cases ({', '.join(sorted(set(stray)))})"
                     " — ignored", replace(res, prompt_tokens=0, completion_tokens=0))
        return out

    def generate(self, model: ProjectModel, plan: dict[str, list[PlannedCase]], feedback: str = "",
                 progress=None) -> TestBuild:
        """One call per requirement and case kind (acceptance / unit / scenario / system), at most CHUNK cases
        each, all in parallel; the tests are grouped per requirement module whatever the kind."""
        iface = interface(model)
        if self.one_call and plan:
            results = self._all(model, plan, iface, feedback, progress)
        else:
            results = self._per_requirement(model, plan, iface, feedback, progress)
        ops: list[ModelOp] = []
        b = TestBuild(ModelPatch(agent=self.name, phase=self.phase, ops=[]))
        b.warnings += [f"{rid}: no test could be planned — no acceptance criterion, operation, scenario or use case "
                       "traces to it; shown as untested" for rid in (plan.untested if isinstance(plan, TestPlan) else [])]
        written: dict[str, set[int]] = {rid: set() for rid in plan}
        local_of: dict[tuple, list[str]] = {}  # imports that would shadow another call's: inside the tests
        not_none = never_none(model)  # an assertion that one of these is None contradicts the design
        for (rid, kind, idx), res in results:  # all imports first: a module's import lines serve all its tests
            b.tokens += res.prompt_tokens + res.completion_tokens
            b.cached = b.cached and res.cached
            imports, allowed = b.imports.setdefault(rid, []), []
            for imp in dict.fromkeys(import_line(i) for i in res.value.imports):
                if ALLOWED_IMPORT.match(imp):
                    allowed.append(imp)
                else:
                    b.warnings.append(f"{rid}: import {imp!r} not allowed in tests — dropped")
            local_of[(rid, kind, tuple(idx))] = merge_imports(imports, allowed)[1]
        for (rid, kind, idx), res in results:
            cases, imports = [plan[rid][i] for i in idx], b.imports[rid]
            local = local_of[(rid, kind, tuple(idx))]
            seen: set[int] = set()
            for t in res.value.tests:
                if not 0 <= t.case < len(cases) or t.case in seen:
                    b.warnings.append(f"{rid}: test {t.name!r} refers to unknown/duplicate planned case {t.case}")
                    continue
                body = "\n".join([*(f"    {line}" for line in local), _indent(t.body)])
                try:
                    ast.parse(f"def f():\n{body}\n")
                except SyntaxError as e:
                    b.warnings.append(f"{rid}: test {t.name!r} is not valid Python ({e.msg}, line {e.lineno}) — dropped")
                    continue
                if "03-code" in body or "open(" in body and "app/" in body:
                    b.warnings.append(f"{rid}: test {t.name!r} reads the implementation — dropped (oracle firewall)")
                    continue
                if DOUBLES.search(body):  # it prescribes the inside of the code: correct code fails it
                    b.warnings.append(f"{rid}: test {t.name!r} replaces an application class by a mock — dropped")
                    continue
                body, removed = drop_contradicted_asserts(body, not_none)
                if removed:  # no code can pass them: they contradict the design, not the app
                    gone = not checks_something(body)
                    b.warnings.append(f"{rid}: test {t.name!r} asserted {', '.join(removed)}, but the design types it "
                                      "as never None — " + ("nothing else is checked, the test is dropped" if gone
                                                            else "the assertion was removed"))
                    if gone:
                        continue
                body, timed = use_test_clock(body)
                if timed and "from app import clock" not in imports:
                    imports.append("from app import clock")
                add, undefined = check_names(body, imports)
                if undefined:  # it could only fail with a NameError: a broken test, not a finding about the app
                    b.warnings.append(f"{rid}: test {t.name!r} uses undefined name(s) {', '.join(undefined)} — dropped")
                    continue
                imports += [a for a in add if a not in imports]
                used = {n.id for n in ast.walk(ast.parse(f"def f():\n{body}\n")) if isinstance(n, ast.Name)}
                seen.add(t.case)
                n = idx[t.case]  # the case's index in the requirement's plan
                written[rid].add(n)
                c = cases[t.case]
                h = f"$tst_{_slug(rid)}_{n}"
                ops.append(ModelOp(op="add", kind="test_case", id=h, reason=f"verifies {c.oracle_ref}", fields={
                    "name": t.name, "verifies": list(dict.fromkeys([rid, c.oracle_ref, *c.refs])), "level": c.level,
                    "technique": c.technique, "oracle_ref": c.oracle_ref, "oracle_quote": c.oracle_quote}))
                ops.append(ModelOp(op="link", kind="trace", id=h, reason=f"tests {rid}",
                                   fields={"target": rid, "type": "verifies", "origin": "llm"}))
                b.functions[h] = (_slug(t.name), body)
                b.fixtures[h] = [f for f in FIXTURES if f in used]  # e.g. tmp_path: requested as a parameter
                b.module_of[h] = rid
        for rid, done in written.items():
            missing = len(plan[rid]) - len(done)
            if not done:
                b.warnings.append(f"{rid}: no test written for its {len(plan[rid])} planned case(s) — untested")
            elif missing:
                b.warnings.append(f"{rid}: {missing} planned case(s) without a test")
        # functions in plan order inside each module: acceptance, boundary, negative, unit, scenario, system
        order = {f"$tst_{_slug(rid)}_{i}": (rid, i) for rid, cases in plan.items() for i in range(len(cases))}
        b.functions = dict(sorted(b.functions.items(), key=lambda kv: order.get(kv[0], ("", 0))))
        b.patch = ModelPatch(agent=self.name, phase=self.phase, ops=ops, provenance="REPLAY" if b.cached else "LIVE",
                             summary=f"{len(b.functions)} test(s) for {len(plan)} requirement(s)")
        return b

    def fix_tests(self, model: ProjectModel, rid: str, source: str, tids: list[str],
                  instruction: str, api: str = "") -> "TestFix":
        """Change only the given tests of one module, as the FailureAnalyst says (P5 repair). Live run 2026-12-04
        (Jass-Tisch): a TEST_BUG (seat 0 where REQ-002 says seats 1–4) rewrote all tests of REQ-008 from scratch,
        the new ones had new mistakes and were put back, round after round. Still no implementation is shown:
        the analyst's instruction, the requirement and the interface decide."""
        from env.agents.requirements import requirement_text
        from env.testing.edit import traced_source
        tree = ast.parse(source)
        module_imports = [ast.unparse(n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        shown = {t: s for t in tids if (s := traced_source(source, t))}
        r = self.llm.call(self.name, load_prompt("test.fix"), {
            "instruction": instruction, "requirement": requirement_text(model, rid) if rid in model.requirements
            else "(none)", "imports": "\n".join(module_imports) or "(none)",
            "tests": "\n\n".join(shown.values()) or "(none)", "interface": interface(model),
            "api": api or "(none)"}, TestFixDraft,
            phase=self.phase)
        unique = list(dict.fromkeys(import_line(i) for i in r.value.imports))
        imports = [i for i in unique if ALLOWED_IMPORT.match(i)]
        out = TestFix(result=r, warnings=[f"import {i!r} not allowed in tests — dropped"
                                          for i in unique if not ALLOWED_IMPORT.match(i)])
        for t in r.value.tests:
            if t.id not in shown:
                out.warnings.append(f"{t.id}: not one of the tests to change — ignored")
                continue
            body = _indent(t.body)
            try:
                ast.parse(f"def f():\n{body}\n")
            except SyntaxError as e:
                out.warnings.append(f"{t.id}: the new body is not valid Python ({e.msg}) — kept as it was")
                continue
            if "03-code" in body or "pytest.skip" in body or not checks_something(body):
                out.warnings.append(f"{t.id}: the new body reads the implementation, skips or checks nothing — "
                                    "kept as it was")
                continue
            add, undefined = check_names(body, [*module_imports, *imports])
            if undefined:
                out.warnings.append(f"{t.id}: the new body uses undefined name(s) {', '.join(undefined)} — kept as it was")
                continue
            imports += [a for a in add if a not in imports]
            out.bodies[t.id] = body
        out.imports = imports
        return out

    def regression(self, model: ProjectModel, ticket_id: str, text: str, evidence: str,
                   rid: str | None, api: str = "") -> "Regression":
        """ONE test that reproduces a reported bug: it must fail now and pass after the fix (ADR 0015). `api`: the
        web app's routes, as the P5 system tests get them (Kaffeekasse run 2026-12-04: without them the test
        posted to a guessed `/tick`, got a 404, and no fix of the real bug could make it pass)."""
        from env.agents.requirements import requirement_text
        r = self.llm.call(self.name, load_prompt("test.regression"), {
            "ticket": f"{ticket_id}: {text}", "evidence": evidence[-2500:] or "(none)",
            "requirement": requirement_text(model, rid) if rid else "(not linked to a requirement)",
            "interface": interface(model), "api": api or "(none)"}, RegressionDraft, phase="P7")
        unique = list(dict.fromkeys(import_line(i) for i in r.value.imports))
        imports = [i for i in unique if ALLOWED_IMPORT.match(i)]
        warnings = [f"import {i!r} not allowed in tests — dropped" for i in unique if not ALLOWED_IMPORT.match(i)]
        body = _indent(r.value.body)
        ast.parse(f"def f():\n{body}\n")  # a syntax error is an LLM error the caller reports
        add, undefined = check_names(body, imports)
        imports += add
        warnings += [f"the regression test uses undefined name(s) {', '.join(undefined)}: a NameError is not a "
                     "reproduction"] if undefined else []
        if "TestClient(" in body:  # Kaffeekasse run 2026-12-04: "no such table: member" — the app never started
            warnings.append("the regression test builds its own TestClient: the app's startup (its database) does "
                            "not run that way — the `client` fixture does")
        fields = {"name": f"{ticket_id}: {r.value.name}"[:120], "verifies": [rid] if rid else [], "level": "regression",
                  "technique": f"reproduces {ticket_id}", "oracle_quote": text[:300]}
        patch = ModelPatch(agent=self.name, phase="P7", summary=f"regression test for {ticket_id}", ops=[
            ModelOp(op="add", kind="test_case", id="$reg", reason=f"reproduces {ticket_id}", fields=fields)])
        if rid:
            patch.ops.append(ModelOp(op="link", kind="trace", id="$reg", reason=f"regression test for {rid}",
                                     fields={"target": rid, "type": "verifies", "origin": "llm"}))
        return Regression(patch, _slug(r.value.name), body, imports, warnings, r)


CONFTEST = '''"""Generated by the environment (P5). Tests run from the project root with 03-code on PYTHONPATH."""
from pathlib import Path

import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "trace(id): the TestCase (TST-…) this test implements")


def pytest_assertrepr_compare(op, left, right):
    """`"message" in page` failed: show what the page SAYS. pytest cuts a long HTML string after its <head>, so the
    message the app did show was never seen (room booking 2026-12-05: four repair rounds changed a correct message;
    the page said the time was not on a 30-minute slot)."""
    if op in ("in", "not in") and isinstance(left, str) and isinstance(right, str) and "<" in right:
        import html, re
        text = re.sub(r"(?s)<(script|style)[^>]*>.*?</\\1>|<[^>]+>", " ", right)
        text = re.sub(r"\\s+", " ", html.unescape(text)).strip()
        return [f"{left!r} {op} the page", f"the page's visible text: {text[:2000]}"]


CODE = Path(__file__).resolve().parent.parent / "03-code"


def _files():
    return {p: p.read_bytes() for p in CODE.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path, monkeypatch):
    """Files the application writes (JSON, SQLite …) land in a fresh folder per test; a file it writes next to
    its own modules (app/data/…) is put back as it was afterwards, so no test sees what another one left."""
    monkeypatch.chdir(tmp_path)
    before = _files()
    yield
    after = _files()
    for p in after.keys() - before.keys():
        p.unlink()
    for p, data in before.items():
        if after.get(p) != data:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)


@pytest.fixture
def client():
    """System tests: a TestClient on a freshly imported `app.main:app`, so no state leaks between tests."""
    import importlib
    import sys
    # app.clock stays: a test imported it before this fixture ran, and its patch must reach the fresh app
    # (room booking 2026-12-06: the test set 2025-06-01, the re-imported app read the real clock — "in the past")
    for name in [m for m in sys.modules if (m == "app" or m.startswith("app.")) and m != "app.clock"]:
        del sys.modules[name]
    from fastapi.testclient import TestClient
    with TestClient(importlib.import_module("app.main").app) as c:
        yield c


@pytest.fixture
def other_client(client):
    """A second browser on the SAME running app (its own cookies): another user at the same time."""
    from fastapi.testclient import TestClient
    with TestClient(client.app) as c:
        yield c
'''


def requirement_module(rid: str) -> str:
    """The test module of one requirement, relative to `04-tests/`."""
    return f"test_{rid.lower().replace('-', '_')}.py"



def write_test_files(build: TestBuild, resolved: dict[str, str], model: ProjectModel) -> dict[str, str]:
    """Test modules (one per requirement) with real TST IDs in names and markers."""
    per_req: dict[str, list[str]] = {}
    for h, (slug, body) in build.functions.items():
        tid = resolved[h]
        num = tid.split("-")[1]
        tc = model.tests.get(tid)
        doc = tc.oracle_quote if tc else ""
        per_req.setdefault(build.module_of[h], []).append(
            f'@pytest.mark.trace("{tid}")\ndef test_tst{num}_{slug}({", ".join(build.fixtures.get(h, []))}):\n'
            + docstring(f"{tid}: {doc}", "    ") + f"\n{body}\n")
    files = {"04-tests/conftest.py": CONFTEST}
    for rid, funcs in per_req.items():
        r = model.requirements[rid]
        head = [docstring(f"Tests for {rid} {r.name} — generated by the TestAgent from its acceptance criteria, "
                          "business rules and the design (operations, sequence scenarios, use cases)."),
                "", "import pytest", *build.imports.get(rid, []), "", ""]
        files[f"04-tests/{requirement_module(rid)}"] = "\n".join(head) + "\n\n".join(funcs)
    return files


# ---------------------------------------------------------------- reproduce-first (ADR 0015)
class DTestFix(BaseModel):
    id: str  # the TestCase id, e.g. "TST-091"
    body: str


class TestFixDraft(BaseModel):
    imports: list[str] = []
    tests: list[DTestFix]


@dataclass
class TestFix:
    result: LLMResult
    bodies: dict[str, str] = field(default_factory=dict)  # TST id -> new body (indented)
    imports: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class RegressionDraft(BaseModel):
    name: str
    imports: list[str] = []
    body: str


@dataclass
class Regression:
    patch: ModelPatch  # adds the TestCase (level "regression") that verifies the requirement
    name: str
    body: str
    imports: list[str]
    warnings: list[str]
    llm: LLMResult


def regression_file(tid: str, slug: str, ticket_id: str, body: str, imports: list[str]) -> str:
    """The regression test module: one test, named after its TST- ID so the runner maps the result."""
    num = tid.split("-")[1]
    try:  # the conftest fixtures the body uses are requested as parameters, like in every generated test
        used = {n.id for n in ast.walk(ast.parse(f"def f():\n{body}\n")) if isinstance(n, ast.Name)}
    except SyntaxError:
        used = set()
    params = ", ".join(f for f in FIXTURES if f in used)
    return "\n".join([docstring(f"Regression test for {ticket_id} — written to reproduce the bug before it was fixed."),
                      "", "import pytest", *imports, "", "",
                      f'@pytest.mark.trace("{tid}")', f"def test_tst{num}_{slug}({params}):", docstring(f"{tid}: reproduces {ticket_id}.", "    "),
                      body, ""])

