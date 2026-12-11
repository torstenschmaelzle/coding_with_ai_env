"""Test strength per requirement: seed small faults into the code a requirement traces to and run that requirement's
tests (W4 #3). A fault the tests catch shows they check the behaviour; a fault that survives shows a gap — green tests
alone did not (Number Guess run: green tests on a broken program).

Deterministic, no LLM. The code of a requirement = the functions marked `# trace: OP-xxx` of the operations that
realise it or carry a rule derived from it. Faults are classic mutation operators on the AST: a comparison flipped
(`<` ↔ `<=`, `==` ↔ `!=`, `in` ↔ `not in`), `and` ↔ `or`, a `not` removed, an integer constant +1, `True` ↔ `False`.
Each fault runs in a throw-away copy of the project, with only that requirement's test module.
"""

# implements: ENV-43, ENV-44

import ast
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from env.artefacts.model import ProjectModel

from .runner import CODE_DIR, TEST_DIR, run_tests

TRACE_OP = re.compile(r"#\s*trace:\s*(OP-\d+)")
FLIP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
        ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
KIND_ORDER = ("compare", "boolop", "not", "constant")  # the faults most likely to matter come first


@dataclass(frozen=True)
class Fault:
    file: str  # relative to 03-code
    op: str  # the operation (function) it was seeded in
    site: int  # index into _sites() of the module: re-found by walking the same tree the same way
    kind: str
    line: int
    before: str
    after: str

    @property
    def label(self) -> str:
        return f"{self.file}:{self.line} ({self.op}): {self.before} → {self.after}"


def operations_of(model: ProjectModel, rid: str) -> list[str]:
    """The operations that realise `rid`, or carry a business rule derived from it."""
    ops = {t.source for t in model.traces if t.target == rid and t.type == "realises" and t.source.startswith("OP-")}
    rules = {t.source for t in model.traces if t.target == rid and t.type == "derives"}
    for cls in model.classes.values():
        ops |= {o.id for o in cls.operations if set(o.rule_refs) & rules}
    return sorted(ops)


def _functions(source: str) -> dict[str, tuple[int, int]]:
    """OP-ID -> line range of the function whose header (`def` line or wrapped signature) carries `# trace: OP-…`."""
    lines, out = source.splitlines(), {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # any header line: a wrapped signature carries the trace on its closing `) -> X:` line
            header = lines[node.lineno - 1:max(node.lineno, node.body[0].lineno - 1)]
            m = next((m for ln in header if (m := TRACE_OP.search(ln))), None)
            if m:
                out[m.group(1)] = (node.lineno, node.end_lineno or node.lineno)
    return out


def _sites(tree: ast.AST) -> list[tuple[ast.AST, str, int]]:
    """(node, kind, which operator) — a chained comparison `0 < h <= 2` gives one site per operator."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            out += [(node, "compare", i) for i, op in enumerate(node.ops) if type(op) in FLIP]
        elif isinstance(node, ast.BoolOp):
            out.append((node, "boolop", 0))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            out.append((node, "not", 0))
        elif isinstance(node, ast.Constant) and type(node.value) in (int, bool):
            out.append((node, "constant", 0))
    return out


def _mutated(node: ast.AST, kind: str, i: int = 0) -> ast.AST:
    if kind == "compare":
        ops = list(node.ops)
        ops[i] = FLIP[type(ops[i])]()
        return ast.Compare(node.left, ops, node.comparators)
    if kind == "boolop":
        return ast.BoolOp(ast.Or() if isinstance(node.op, ast.And) else ast.And(), node.values)
    if kind == "not":
        return node.operand
    return ast.Constant(not node.value if isinstance(node.value, bool) else node.value + 1)


def faults_for(code_root: Path, ops: list[str], limit: int) -> list[Fault]:
    """Up to `limit` faults, spread over the operations' functions (round robin), the likelier kinds first."""
    per_op: dict[str, list[Fault]] = {}
    for path in sorted(code_root.rglob("*.py")):
        rel = path.relative_to(code_root).as_posix()
        source = path.read_text(encoding="utf-8")
        try:
            funcs = _functions(source)
        except SyntaxError:
            continue
        wanted = {op: span for op, span in funcs.items() if op in ops}
        if not wanted:
            continue
        for n, (node, kind, i) in enumerate(_sites(ast.parse(source))):
            op = next((o for o, (a, b) in wanted.items() if a < node.lineno <= b), None)  # body, not the def line
            if op:
                per_op.setdefault(op, []).append(Fault(rel, op, n, kind, node.lineno, ast.unparse(node),
                                                       ast.unparse(_mutated(node, kind, i))))
    for faults in per_op.values():
        faults.sort(key=lambda f: (KIND_ORDER.index(f.kind), f.line))
    picked: list[Fault] = []
    while len(picked) < limit and any(per_op.values()):
        for op in sorted(per_op):
            if per_op[op] and len(picked) < limit:
                picked.append(per_op[op].pop(0))
    return picked


def apply_fault(source: str, fault: Fault) -> str:
    tree = ast.parse(source)
    node, kind, i = _sites(tree)[fault.site]
    new = _mutated(node, kind, i)

    class Swap(ast.NodeTransformer):
        def generic_visit(self, n):
            return new if n is node else super().generic_visit(n)

    return ast.unparse(ast.fix_missing_locations(Swap().visit(tree)))


def _caught(project_root: Path, fault: Fault, module: str, timeout: int) -> bool:
    with tempfile.TemporaryDirectory(prefix="env-fault-") as tmp:
        copy = Path(tmp)
        ignore = shutil.ignore_patterns("__pycache__", ".env-run")
        shutil.copytree(project_root / CODE_DIR, copy / CODE_DIR, ignore=ignore)
        shutil.copytree(project_root / TEST_DIR, copy / TEST_DIR, ignore=ignore)
        target = copy / CODE_DIR / fault.file
        target.write_text(apply_fault(target.read_text(encoding="utf-8"), fault), encoding="utf-8")
        run = run_tests(copy, paths=[f"{TEST_DIR}/{module}"], timeout=timeout)
        return run.timed_out or any(c.outcome in ("failed", "error") for c in run.cases)


def check_strength(project_root: Path | str, model: ProjectModel, modules: dict[str, str], per_requirement: int = 4,
                  workers: int = 4, timeout: int = 30) -> dict[str, dict]:
    """REQ -> {"caught": n, "total": m, "faults": [{label, caught}]} for the requirements in `modules` (REQ -> its
    test module, relative to 04-tests). Call it only for requirements whose tests pass on the unchanged code."""
    root = Path(project_root).resolve()
    jobs = [(rid, f) for rid in modules
            for f in faults_for(root / CODE_DIR, operations_of(model, rid), per_requirement)]
    with ThreadPoolExecutor(max_workers=workers) as pool:  # each job is its own pytest process
        caught = list(pool.map(lambda j: _caught(root, j[1], modules[j[0]], timeout), jobs))
    out = {rid: {"caught": 0, "total": 0, "faults": []} for rid in modules}
    for (rid, f), hit in zip(jobs, caught):
        out[rid]["total"] += 1
        out[rid]["caught"] += hit
        out[rid]["faults"].append({"label": f.label, "caught": hit, "fault": asdict(f)})
    return out
