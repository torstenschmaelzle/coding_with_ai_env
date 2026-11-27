"""TestAgent (P5): turns planned test cases into pytest code — without ever seeing the implementation.

Oracle firewall (ADR 0008): the agent gets the requirement, the quoted acceptance criterion (the oracle)
and the *interface rendered from the design* (`PythonAdapter.scaffold`: signatures and docstrings, every
body `raise NotImplementedError`). It never reads `03-code/`, so expected values come from the
requirement, not from what the code happens to do. One call per requirement, run in parallel.
Domain-shaped output (ADR 0013): per planned case a function body; code adds names, IDs and markers.
"""

# implements: ENV-40, NFR-01

import ast
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from pydantic import BaseModel

from env.adapters.python import PythonAdapter, docstring
from env.artefacts.model import ProjectModel
from env.artefacts.ops import ModelOp, ModelPatch
from env.llm.client import LLMClient, LLMResult
from env.testing.derive import PlannedCase

from .prompts import load_prompt

# Tests run in a subprocess without secrets (env.testing.runner), so ordinary stdlib test tooling is fine.
_STD = r"datetime|decimal|enum|pathlib|json|re|uuid|dataclasses|typing|os|sys|io|contextlib|tempfile|shutil|subprocess"
ALLOWED_IMPORT = re.compile(rf"^(from (app(\.[a-z_][a-z0-9_]*)*|{_STD}|unittest\.mock|fastapi\.testclient) "
                            rf"import [\w, ()*]+|import ({_STD}|pytest)(, ({_STD}|pytest))*)$")
FIXTURES = ("tmp_path", "tmp_path_factory", "monkeypatch", "capsys", "capfd", "caplog")


class DTest(BaseModel):
    case: int  # index into the planned cases of this requirement
    name: str  # short snake_case description
    body: str  # the statements of the test function (arrange / act / assert)


class TestDraft(BaseModel):
    imports: list[str] = []
    tests: list[DTest]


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


def _indent(body: str) -> str:
    lines = body.strip("\n").splitlines()
    # the LLM may or may not indent; normalise to 4 spaces relative to the least indented line
    pad = min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0)
    return "\n".join("    " + l[pad:] if l.strip() else "" for l in lines)


class TestAgent:
    name = "TestAgent"
    phase = "P5"

    def __init__(self, llm: LLMClient, workers: int = 4):
        self.llm = llm
        self.workers = workers

    def _one(self, model: ProjectModel, rid: str, cases: list[PlannedCase], iface: str,
             feedback: str) -> LLMResult[TestDraft]:
        r = model.requirements[rid]
        planned = "\n".join(f"{i}: [{c.oracle_ref}] {c.oracle_quote}" for i, c in enumerate(cases))
        rules = "\n".join(f"- {bid} {b.name}: {b.condition}" for bid, b in model.rules.items()) or "(none)"
        return self.llm.call(self.name, load_prompt("test.cases"), {
            "requirement": f"{rid} {r.name}: {r.description}", "cases": planned, "rules": rules,
            "interface": iface, "feedback": feedback or "(none)"}, TestDraft, phase=self.phase)

    def generate(self, model: ProjectModel, plan: dict[str, list[PlannedCase]], feedback: str = "",
                 progress=None) -> TestBuild:
        iface = interface(model)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {rid: pool.submit(self._one, model, rid, cases, iface, feedback) for rid, cases in plan.items()}
        ops: list[ModelOp] = []
        b = TestBuild(ModelPatch(agent=self.name, phase=self.phase, ops=[]))
        for rid, fut in futures.items():
            res = fut.result()
            b.tokens += res.prompt_tokens + res.completion_tokens
            b.cached = b.cached and res.cached
            if progress:
                progress(f"{rid}: {len(res.value.tests)} test(s) written", res)
            imports = []
            for imp in dict.fromkeys(i.strip() for i in res.value.imports):
                if ALLOWED_IMPORT.match(imp):
                    imports.append(imp)
                else:
                    b.warnings.append(f"{rid}: import {imp!r} not allowed in tests — dropped")
            b.imports[rid] = imports
            seen: set[int] = set()
            for n, t in enumerate(res.value.tests):
                if not 0 <= t.case < len(plan[rid]) or t.case in seen:
                    b.warnings.append(f"{rid}: test {t.name!r} refers to unknown/duplicate planned case {t.case}")
                    continue
                body = _indent(t.body)
                try:
                    ast.parse(f"def f():\n{body}\n")
                except SyntaxError as e:
                    b.warnings.append(f"{rid}: test {t.name!r} is not valid Python ({e.msg}, line {e.lineno}) — dropped")
                    continue
                if "03-code" in body or "open(" in body and "app/" in body:
                    b.warnings.append(f"{rid}: test {t.name!r} reads the implementation — dropped (oracle firewall)")
                    continue
                used = {n.id for n in ast.walk(ast.parse(f"def f():\n{body}\n")) if isinstance(n, ast.Name)}
                seen.add(t.case)
                c = plan[rid][t.case]
                h = f"$tst_{_slug(rid)}_{t.case}"
                ops.append(ModelOp(op="add", kind="test_case", id=h, reason=f"verifies {c.oracle_ref}", fields={
                    "name": t.name, "verifies": [rid, c.oracle_ref], "level": "unit", "technique": c.technique,
                    "oracle_ref": c.oracle_ref, "oracle_quote": c.oracle_quote}))
                ops.append(ModelOp(op="link", kind="trace", id=h, reason=f"tests {rid}",
                                   fields={"target": rid, "type": "verifies", "origin": "llm"}))
                b.functions[h] = (_slug(t.name), body)
                b.fixtures[h] = [f for f in FIXTURES if f in used]  # e.g. tmp_path: requested as a parameter
                b.module_of[h] = rid
            missing = len(plan[rid]) - len(seen)
            if missing:
                b.warnings.append(f"{rid}: {missing} planned case(s) without a test")
        b.patch = ModelPatch(agent=self.name, phase=self.phase, ops=ops, provenance="REPLAY" if b.cached else "LIVE",
                             summary=f"{len(b.functions)} test(s) for {len(plan)} requirement(s)")
        return b


    def regression(self, model: ProjectModel, ticket_id: str, text: str, evidence: str,
                   rid: str | None) -> "Regression":
        """ONE test that reproduces a reported bug: it must fail now and pass after the fix (ADR 0015)."""
        from env.agents.requirements import requirement_text
        r = self.llm.call(self.name, load_prompt("test.regression"), {
            "ticket": f"{ticket_id}: {text}", "evidence": evidence[-2500:] or "(none)",
            "requirement": requirement_text(model, rid) if rid else "(not linked to a requirement)",
            "interface": interface(model)}, RegressionDraft, phase="P7")
        unique = list(dict.fromkeys(i.strip() for i in r.value.imports))
        imports = [i for i in unique if ALLOWED_IMPORT.match(i)]
        warnings = [f"import {i!r} not allowed in tests — dropped" for i in unique if not ALLOWED_IMPORT.match(i)]
        body = _indent(r.value.body)
        ast.parse(f"def f():\n{body}\n")  # a syntax error is an LLM error the caller reports
        fields = {"name": f"{ticket_id}: {r.value.name}"[:120], "verifies": [rid] if rid else [], "level": "regression",
                  "technique": f"reproduces {ticket_id}", "oracle_quote": text[:300]}
        patch = ModelPatch(agent=self.name, phase="P7", summary=f"regression test for {ticket_id}", ops=[
            ModelOp(op="add", kind="test_case", id="$reg", reason=f"reproduces {ticket_id}", fields=fields)])
        if rid:
            patch.ops.append(ModelOp(op="link", kind="trace", id="$reg", reason=f"regression test for {rid}",
                                     fields={"target": rid, "type": "verifies", "origin": "llm"}))
        return Regression(patch, _slug(r.value.name), body, imports, warnings, r)


CONFTEST = '''"""Generated by the environment (P5). Tests run from the project root with 03-code on PYTHONPATH."""
import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "trace(id): the TestCase (TST-…) this test implements")


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path, monkeypatch):
    """Files the application writes (JSON, SQLite …) land in a fresh folder per test."""
    monkeypatch.chdir(tmp_path)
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
        head = [docstring(f"Tests for {rid} {r.name} — generated by the TestAgent from the acceptance criteria."),
                "", "import pytest", *build.imports.get(rid, []), "", ""]
        files[f"04-tests/{requirement_module(rid)}"] = "\n".join(head) + "\n\n".join(funcs)
    return files


# ---------------------------------------------------------------- reproduce-first (ADR 0015)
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
    return "\n".join([docstring(f"Regression test for {ticket_id} — written to reproduce the bug before it was fixed."),
                      "", "import pytest", *imports, "", "",
                      f'@pytest.mark.trace("{tid}")', f"def test_tst{num}_{slug}():", docstring(f"{tid}: reproduces {ticket_id}.", "    "),
                      body, ""])

