"""CodeAgent (P4): writes the whole app in ONE call, and every change to it in one call (ADR 0035).

The call sees everything: requirements with their acceptance criteria and rules, use cases, the main sequence, the
deployment, every interface and the skeleton of every designed file. The design is the contract on names: each class
file it returns is merged into its skeleton (`merge_class_file`), so class names, signatures and `# trace:` comments
come from the design. Code then checks the result (design names, designed routes, templates and paths); only if it
finds something do up to FIX_ROUNDS more calls get the problems still open, with the current files.
"""

# implements: ENV-30, ENV-31

import ast
import copy
import re
import sys
import textwrap
from dataclasses import dataclass, field

from pydantic import BaseModel

from env.adapters.python import ALLOWED_THIRD_PARTY, GLUE_PATHS, PythonAdapter, dedent_body, enum_member, ident, pascal, snake
from env.artefacts.model import DesignClass, ProjectModel
from env.deploy.render import command_problem, default_command
from env.llm.client import LLMClient, LLMResult

from env.testing.static import code_problems

FIX_ROUNDS = 3  # fix calls while the checks still find problems (the pipeline's one rule, NFR-06)

from .prompts import load_prompt, playbook

CHANGE = ("This is a CHANGE of the existing app. The current files are below. Return only the files you change, each "
          "COMPLETE, and keep everything that works exactly as it is.\n\n")


NEW_MODULE = re.compile(r"^app/[a-z0-9_]+(/[a-z0-9_]+)*\.py$")


class GlueFile(BaseModel):
    path: str
    content: str


class AppFiles(BaseModel):
    kind: str = ""  # cli | web; empty in a change that keeps it
    files: list[GlueFile] = []
    dependencies: list[str] = []
    run: str = ""
    port: int | None = None
    health: str | None = None
    smoke_input: list[str] = []  # one scripted CLI session, typed in by the P6 check before the input ends


@dataclass
class CodeResult:
    files: dict[str, str]
    warnings: list[str] = field(default_factory=list)
    tokens: int = 0
    cached: bool = True
    entry: AppFiles | None = None
    changed: list[str] = field(default_factory=list)  # in a change: the files the answer wrote
    design_gaps: list[str] = field(default_factory=list)  # what the change needed that the design does not allow


def _import_ok(line: str) -> str | None:
    """Return the top-level module of a safe import line, or None if the line is not acceptable."""
    try:
        node = ast.parse(line.strip()).body
    except SyntaxError:
        return None
    if len(node) != 1 or not isinstance(node[0], (ast.Import, ast.ImportFrom)):
        return None
    n = node[0]
    mod = (n.module if isinstance(n, ast.ImportFrom) else n.names[0].name) or ""
    top = mod.split(".")[0]
    return top if top == "app" or top in sys.stdlib_module_names or top in ALLOWED_THIRD_PARTY else None


def constructor(source: str, class_name: str) -> str | None:
    """The real constructor of a skeleton class: dataclass fields or `__init__` parameters, with defaults."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        init = next((n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
        if init is not None:
            args = init.args.args[1:]
            defaults = [None] * (len(args) - len(init.args.defaults)) + list(init.args.defaults)
            parts = [f"{a.arg}: {ast.unparse(a.annotation) if a.annotation else 'Any'}"
                     + (f" = {ast.unparse(d)}" if d is not None else "") for a, d in zip(args, defaults)]
            return f"{class_name}({', '.join(parts)})"
        if any("dataclass" in ast.unparse(d) for d in node.decorator_list):
            parts = [f"{n.target.id}: {ast.unparse(n.annotation)}" + (" = <default>" if n.value is not None else "")
                     for n in node.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)]
            return f"{class_name}({', '.join(parts)})"
        return f"{class_name}()"
    return None


def interfaces(model: ProjectModel, adapter: PythonAdapter) -> str:
    """Signatures of every class (import path, constructor, members), so bodies call what really exists.
    The constructor is read from the generated skeleton: a live run showed bodies calling `TaskList()` when
    the dataclass required two arguments, because the constructor was not visible (2026-11-16)."""
    sources = adapter.scaffold(model)
    out = []
    for eid, e in sorted(model.enums.items()):
        out.append(f"from {adapter.import_of(model, eid)} import {pascal(e.name)}  # enum members: "
                   + ", ".join(f'{enum_member(lit)} = "{lit}"' for lit in e.literals)
                   + " (use the member name in code, show the value; parsing accepts both)")
    for cid, c in sorted(model.classes.items()):
        name = pascal(c.name)  # exactly the names the skeleton uses
        out.append(f"from {adapter.import_of(model, cid)} import {name}  # <<{c.stereotype or 'class'}>>")
        ctor = constructor(sources.get(adapter.module_of(model, cid), ""), name)
        if ctor:
            out.append(f"    constructor: {ctor}")
        out += [f"    {name}.{a.name}: {a.type.name}{'[]' if a.type.collection == 'list' else ''}" for a in c.attributes]
        for o in c.operations:
            params = ", ".join(f"{p.name}: {p.type.name}" for p in o.params)
            ret = o.returns.name if o.returns else "None"
            route = f"  [route: {o.route}]" if o.route else ""
            out.append(f"    {name}.{o.name}({params}) -> {ret}{' [static]' if o.static else ''}{route}")
    return "\n".join(out)


def missing_routes(model: ProjectModel, files: dict[str, str]) -> list[str]:
    """The designed routes (ADR 0032) the entry point does not serve, as "METHOD /path → Class.operation"."""
    from env.consistency.rules import route_key
    from env.testing.webapi import _routes
    served = set()
    for rel, text in files.items():
        if rel == "app/main.py" or (rel.startswith("app/web/") and rel.endswith(".py")):
            try:
                lines, _ = _routes(ast.parse(text))
            except SyntaxError:
                continue
            served |= {route_key(" ".join(line.split()[:2])) for line in lines}
    return [f"{o.route.strip()} → {pascal(c.name)}.{o.name}" for _, c in sorted(model.classes.items())
            for o in c.operations if o.route and route_key(o.route) and route_key(o.route) not in served]


class CodeAgent:
    name = "CodeAgent"
    phase = "P4"

    def __init__(self, llm: LLMClient, adapter: PythonAdapter | None = None):
        self.llm = llm
        self.adapter = adapter or PythonAdapter()

    def generate(self, model: ProjectModel, feedback: str = "", log=None) -> CodeResult:
        """The whole app from the design. Room booking 2026-12-06: one call per class plus an entry point call wrote
        classes that did not fit together; with everything in one call the app worked."""
        base = self.adapter.scaffold(model)
        out = CodeResult(files=dict(base))
        self._write(model, base, out, feedback, change=False, log=log)
        return out

    def change(self, model: ProjectModel, current: dict[str, str], request: str, log=None) -> CodeResult:
        """A change of the existing app (a ticket, a review comment, a changed design): one call with the current
        files; only the files it returns change. `current`: the app's files as they are (paths under 03-code/)."""
        base = self.adapter.scaffold(model)
        current, restructured = dict(current), []
        owner = {self.adapter.module_of(model, cid): cid for cid in model.classes}
        for rel, cid in owner.items():  # the design's structure is applied by code, not left to the model:
            if rel in current:  # new fields, changed signatures, moved methods; bodies and helpers stay
                merged, _ = merge_class_file(self.adapter, model, cid, base[rel], current[rel], complete=False,
                                             constructor=self._constructor)
                if merged != current[rel]:
                    current[rel] = merged
                    restructured.append(rel)
        out = CodeResult(files=dict(current), changed=restructured)
        shown = {p: c for p, c in current.items() if p.endswith((".py", ".html", ".css", ".js"))}
        note = CHANGE + "\n\n".join(f"--- {rel} ---\n{text}" for rel, text in sorted(shown.items())) \
            + "\n\n--- the request ---\n" + request
        self._write(model, base, out, note, change=True, log=log)
        return out

    def _write(self, model: ProjectModel, base: dict[str, str], out: CodeResult, feedback: str, change: bool,
               log=None) -> None:
        r = self._ask(model, base, feedback)
        out.tokens += r.prompt_tokens + r.completion_tokens
        out.cached = r.cached
        problems = self._apply(model, out, base, r.value, change)
        if log:
            log(f"{'Changed' if change else 'Whole app written'} in one call: {len(r.value.files)} file(s)", r)
        problems += [f"designed route {x} is not served" for x in missing_routes(model, out.files)]
        problems += self.adapter.asset_problems(out.files)
        problems += code_problems(out.files)  # undefined names, unsafe code (ADR 0035)
        left, first = problems, len(problems)
        for attempt in range(1, FIX_ROUNDS + 1):  # each fix sees the current files: what earlier ones changed
            if not left:
                break
            current = {p: c for p, c in out.files.items() if p.endswith((".py", ".html", ".css", ".js"))}
            note = (CHANGE + (f"Attempt {attempt} of {FIX_ROUNDS}: these problems are STILL there after your earlier "
                              "fix(es) — the files below are as they are now.\n" if attempt > 1 else "")
                    + "The app has these problems; fix them:\n" + "\n".join(f"- {p}" for p in left)
                    + "\n\n" + "\n\n".join(f"--- {rel} ---\n{text}" for rel, text in sorted(current.items())))
            fix = self._ask(model, base, note)
            out.tokens += fix.prompt_tokens + fix.completion_tokens
            out.cached = out.cached and fix.cached
            left = self._apply(model, out, base, fix.value, change=True)
            left += [f"designed route {x} is not served" for x in missing_routes(model, out.files)]
            left += self.adapter.asset_problems(out.files)
            left += code_problems(out.files)
            if log:
                log(f"Fix {attempt} of {FIX_ROUNDS}: {first} problem(s) found, {len(left)} still open", fix)
        out.warnings += [f"{p} — still open" for p in dict.fromkeys(left) if not is_design_gap(p)]
        out.design_gaps = [p for p in dict.fromkeys(left) if is_design_gap(p)]

    def _ask(self, model: ProjectModel, skeletons: dict[str, str], feedback: str) -> LLMResult:
        return self.llm.call(self.name, load_prompt("code.all"), {
            "description": model.meta.name, "requirements": requirements_context(model),
            "use_cases": use_case_context(model), "sequences": sequence_context(model),
            "deployment": deployment_context(model), "interfaces": interfaces(model, self.adapter),
            "skeletons": "\n\n".join(f"--- {rel} ---\n{text}" for rel, text in sorted(skeletons.items())
                                      if rel.endswith(".py")),
            "feedback": feedback or "(none)", "playbook": playbook()}, AppFiles, phase=self.phase)

    def _apply(self, model: ProjectModel, out: CodeResult, base: dict[str, str], answer: AppFiles,
               change: bool) -> list[str]:
        """Put one answer's files into `out`: a designed module is merged into its skeleton (or, in a change, into its
        current code), glue goes where glue may go. Returns the problems found."""
        owner = {self.adapter.module_of(model, cid): cid for cid in model.classes}
        problems: list[str] = []
        written = set()
        for f in answer.files:
            rel = f.path.strip().lstrip("/").removeprefix("03-code/")
            content = f.content if f.content.endswith("\n") else f.content + "\n"
            if rel in owner:
                start = out.files.get(rel, base[rel]) if change else base[rel]
                source, found = merge_class_file(self.adapter, model, owner[rel], start, content,
                                                 complete=not change, constructor=self._constructor)
                out.files[rel] = self.adapter.modernise_template_calls(source)
                problems += [f"{rel}: {p}" for p in found]
            elif rel in base:
                continue  # generated by the environment (app/clock.py, enums): never overwritten
            elif GLUE_PATHS.match(rel):
                out.files[rel] = self.adapter.modernise_template_calls(content) if rel.endswith(".py") else content
            elif NEW_MODULE.match(rel):
                # room booking CR-007: `app/db.py` was dropped and nothing imported; a module no class owns is
                # written and named, so the design can catch up (it shows as drift)
                out.files[rel] = self.adapter.modernise_template_calls(content)
                out.warnings.append(f"module {rel} is not in the design (written; shown as drift)")
            else:
                out.warnings.append(f"file {rel!r} is outside the allowed paths, dropped")
                continue
            written.add(rel)
        out.changed = sorted(set(out.changed) | written)
        if not change:
            problems += [f"{rel}: the file is missing — write it with every designed method"
                         for rel, cid in sorted(owner.items()) if model.classes[cid].operations
                         and model.classes[cid].stereotype != "interface" and rel not in written]
        deps = [d for d in answer.dependencies if re.split(r"[<>=\[ ]", d)[0].lower() in ALLOWED_THIRD_PARTY]
        out.warnings += [f"dependency {d!r} not allowed, dropped" for d in answer.dependencies if d not in deps]
        if deps or not change:
            out.files["requirements.txt"] = "".join(f"{d}\n" for d in deps)
        if answer.run or not change:  # a change that names no start command keeps the app's
            problem = command_problem(answer.run)
            if problem:
                answer.run = default_command(answer.kind or "web", answer.port)
                out.warnings.append(f"entry point: {problem} — using `{answer.run}`")
            out.entry = answer
        return problems

    def _constructor(self, source: str, cls: str, body: str, c: DesignClass) -> str:
        """The skeleton's `__init__` with a new body — e.g. build a collaborator nobody passed in. Each attribute
        keeps its `# trace: ATT-…` (drift detection and design ↔ code navigation need it): a trace the model left
        out goes back on the first top-level `self.<attr> = …`, and an attribute the body never sets is set from its
        parameter first. Live run 2026-12-02: rejecting such bodies put back `self.x = x` (None) — 66 tests failed."""
        lines = dedent_body(body).splitlines()
        try:
            tree = ast.parse("\n".join(lines))
        except SyntaxError as e:
            raise ValueError(f"__init__ is not valid Python: {e.msg}") from None
        prepend = []
        for a in c.attributes:
            tag, name = f"# trace: {a.id}", ident(a.name)
            if tag not in source or tag in body:
                continue
            first = next((n for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign)) and any(
                isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self" and t.attr == name
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))), None)
            if first is not None:
                lines[first.lineno - 1] += f"  {tag}"
            else:
                prepend.append(f"self.{name} = {name}  {tag}")
        return self.adapter.replace_body(source, f"{cls}.__init__", "\n".join(prepend + lines))


def _header(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """`def name(params) -> type` of a method, without its body and decorators."""
    stub = copy.copy(fn)
    stub.body, stub.decorator_list = [ast.Pass()], []
    return ast.unparse(ast.fix_missing_locations(stub)).splitlines()[0].rstrip(":")


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    a = fn.args
    names = [x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs]]
    return names + ([f"*{a.vararg.arg}"] if a.vararg else []) + ([f"**{a.kwarg.arg}"] if a.kwarg else [])


def _body_text(text: str, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """The statements of `fn` as written (comments kept), without its docstring."""
    stmts = fn.body
    if len(stmts) > 1 and isinstance(stmts[0], ast.Expr) and isinstance(getattr(stmts[0], "value", None), ast.Constant) \
            and isinstance(stmts[0].value.value, str):
        stmts = stmts[1:]
    lines = text.splitlines()
    return textwrap.dedent("\n".join(lines[stmts[0].lineno - 1:fn.end_lineno]))


def _public(name: str) -> bool:
    return not name.startswith("_")


# merge problems that mean "the design does not allow this" (not a bad import or broken syntax): a fix or change
# that needs them goes upstream as a design ticket instead of drifting away from the design (ADR 0035)
DESIGN_GAP_MARKS = ("not in the class diagram", "keep the designed signature", "is not in the design")


def is_design_gap(problem: str) -> bool:
    return any(m in problem for m in DESIGN_GAP_MARKS)


def _is_docstring(n: ast.AST) -> bool:
    return isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)


def _with_field_default(source: str, cls: str, item: ast.AST, text: str) -> str:
    """A default the agent gave a designed field (`status: str = "open"`) replaces the current line, bare or with
    an older default; the trace comment stays. Tic-tac-toe 2026-12-12: a repair changed `cells` from
    `field(default_factory=list)` to the nine-cell factory four times, and the old default came back each time."""
    if not isinstance(item, ast.AnnAssign) or item.value is None or not isinstance(item.target, ast.Name) \
            or item.end_lineno != item.lineno:
        return source
    name = item.target.id
    written = text.splitlines()[item.lineno - 1].split("#")[0].rstrip()
    lines = source.splitlines()
    for k, line in enumerate(lines):
        m = re.match(rf"^(\s*){re.escape(name)}\s*:[^#]*?(\s*#.*)?$", line)
        if m:
            lines[k] = f"{m.group(1)}{written.strip()}{m.group(2) or ''}"
            return "\n".join(lines) + "\n"
    return source


def _with_class_lines(source: str, cls: str, lines: list[str]) -> str:
    """Put class-level statements (constants, private class fields) at the top of `cls`, after its docstring;
    one that is already there is not added again."""
    fresh = [x for x in lines if x.strip() not in source]
    if not fresh:
        return source
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef) and n.name == cls)
    first = node.body[0]
    doc = isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) \
        and isinstance(first.value.value, str)
    at = first.end_lineno if doc else first.lineno - 1
    out = source.splitlines()
    return "\n".join(out[:at] + [x for block in fresh for x in block.splitlines()] + out[at:]) + "\n"


def merge_class_file(adapter: PythonAdapter, model: ProjectModel, cid: str, base: str, text: str, complete: bool,
                     constructor) -> tuple[str, list[str]]:
    """Put a class file the model wrote freely into `base` (the design skeleton, or the current code for a change).

    The design keeps the structure: class header, fields, every designed signature and its `# trace:` comment come
    from `base`; the file gives the method bodies, private helper methods, private module helpers and constants,
    and imports. Returns the merged source and the problems: public members the design does not have, imports not
    allowed, a designed signature changed, a designed method missing (only when `complete`)."""
    c = model.classes[cid]
    cls = pascal(c.name)
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return base, [f"the file is not valid Python ({e.msg}, line {e.lineno})"]
    problems: list[str] = []
    out = base
    base_tree = ast.parse(base)
    base_cls = next((n for n in base_tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
    have = {n.name: n for n in (base_cls.body if base_cls else [])
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    fields = {n.target.id for n in (base_cls.body if base_cls else [])
              if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
    designed = {snake(o.name) for o in c.operations}
    imports, helpers = [], []
    for n in tree.body:
        seg = ast.get_source_segment(text, n) or ""
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            if isinstance(n, ast.ImportFrom) and n.module == "__future__":
                continue
            if _import_ok(seg):
                imports.append(seg.strip())
            else:
                problems.append(f"import not allowed: `{seg.strip()[:80]}` (only app.*, the standard library and "
                                "the platform's packages)")
        elif isinstance(n, ast.ClassDef):
            if n.name != cls:
                problems.append(f"class {n.name} is not in the design of this file (only {cls} belongs here)")
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _public(n.name):
                problems.append(f"module function {n.name} is not in the design: make it private (_{n.name})")
            else:
                helpers.append("\n".join(text.splitlines()[(n.decorator_list[0].lineno if n.decorator_list
                                                             else n.lineno) - 1:n.end_lineno]))
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if names and all(not _public(x) or x.isupper() for x in names):
                helpers.append(seg)
            else:
                problems.append(f"module variable {', '.join(names) or '?'} is not in the design: make it a constant "
                                "(UPPER_CASE) or private (_name)")
        elif not _is_docstring(n):  # try/if blocks, calls…: kept as written, never dropped
            helpers.append("\n".join(text.splitlines()[n.lineno - 1:n.end_lineno]))
    klass = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
    if klass is None:
        return base, problems + [f"class {cls} is missing from the file"]
    class_lines: list[str] = []
    seen = set()
    for item in klass.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = item.name
            seen.add(name)
            body = _body_text(text, item)
            try:
                if name == "__init__" and name not in have:
                    # no constructor in the file yet (a class without designed attributes): add the one written,
                    # trace tags restored by `constructor` once it exists — club lending run 16: refusing it left
                    # SessionStore without its dict and lock, 42 tests failed and every repair round was refused
                    out = adapter.add_method(out, cls, _header(item), "pass")
                    out = constructor(out, cls, body, c)
                elif name in have:
                    if _params(item) != _params(have[name]) and name != "__init__":
                        problems.append(f"{name}: keep the designed signature ({', '.join(_params(have[name]))}); "
                                        f"the file has ({', '.join(_params(item))})")
                        continue
                    if name == "__init__":
                        out = constructor(out, cls, body, c)
                    else:
                        out = adapter.replace_body(out, f"{cls}.{name}", body)
                elif _public(name) and not (name.startswith("__") and name.endswith("__")):
                    problems.append(f"{cls}.{name} is public but not in the class diagram: make it private "
                                    f"(_{name}) or leave it out")
                elif item.decorator_list:
                    problems.append(f"{cls}.{name}: an added method may not have decorators")
                else:
                    out = adapter.add_method(out, cls, _header(item), body)
            except (SyntaxError, KeyError, ValueError) as e:
                problems.append(f"{name}: not usable ({type(e).__name__}: {e})")
        elif isinstance(item, (ast.AnnAssign, ast.Assign)):
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            new = [t.id for t in targets if isinstance(t, ast.Name) and t.id not in fields and _public(t.id)
                   and not t.id.isupper()]
            if new:
                problems.append(f"{cls}: field {', '.join(new)} is not in the class diagram (use a private _name)")
            elif any(isinstance(t, ast.Name) and t.id in fields for t in targets):
                out = _with_field_default(out, cls, item, text)
            else:
                # a class constant or private class field: allowed, so it must be kept. Room booking film: the
                # merge took only the methods, PageRenderer.TIME_SLOTS vanished and the app did not import.
                class_lines.append("\n".join(text.splitlines()[item.lineno - 1:item.end_lineno]))
        elif not _is_docstring(item):  # nested classes, if blocks…: kept as written, never dropped
            class_lines.append("\n".join(text.splitlines()[item.lineno - 1:item.end_lineno]))
    out = _with_class_lines(out, cls, class_lines)
    if complete:
        for name in sorted(designed - seen):
            if name in have:
                problems.append(f"method {name} is missing: implement every method of the design")
    lines = out.splitlines()
    new_imports = [i for i in dict.fromkeys(imports) if i not in lines]
    if new_imports:
        at = next((k for k, line in enumerate(lines) if line.startswith("from typing import TYPE_CHECKING")), None)
        at = at + 1 if at is not None else next(
            (k for k, line in enumerate(lines) if line.startswith(("import ", "from "))), 0)
        lines = lines[:at] + new_imports + lines[at:]
    fresh = [h for h in helpers if h.strip() and h.strip() not in "\n".join(lines)]
    if fresh:
        cls_node = next(n for n in ast.parse("\n".join(lines)).body if isinstance(n, ast.ClassDef) and n.name == cls)
        at = (cls_node.decorator_list[0].lineno if cls_node.decorator_list else cls_node.lineno) - 1
        lines = lines[:at] + [*(x for h in fresh for x in (*h.splitlines(), "", "")), *lines[at:]]
    merged = _without_stale_imports("\n".join(lines) + "\n", imports)
    try:
        ast.parse(merged)
    except SyntaxError as e:  # never return broken code
        return out, problems + [f"imports or helpers did not fit ({e.msg})"]
    return merged, problems + _lost(tree, klass, merged, problems)


def _without_stale_imports(source: str, written: list[str]) -> str:
    """Drop a module-level `from app.… import X` the agent did not write and nothing in the file uses any more.

    In a change the merge starts from the current file, so its imports stayed even when the agent's answer left one
    out. Room booking 2026-12-12 (CR-006, StudyRoomService split in two): the agent's controller imported only the
    two new services, the merged file kept `from app.study_room_service import StudyRoomService`, the class no
    longer existed and the app could not import, however often the agent was asked."""
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
    except SyntaxError:  # the caller's own syntax check reports it ("imports or helpers did not fit")
        return source
    keep = set(written)
    drop: set[int] = set()
    rest = "\n".join(line for line in lines if not line.lstrip().startswith(("import ", "from ")))

    def used(n) -> bool:
        return any(re.search(rf"\b{re.escape(a.asname or a.name)}\b", rest) for a in n.names)

    def stale(n) -> bool:  # an `app.` import the agent did not write and nothing in the file uses
        return ((n.module or "").split(".")[0] == "app"
                and (ast.get_source_segment(source, n) or "").strip() not in keep and not used(n))

    runtime: set[str] = set()
    for n in tree.body:  # module level: these run
        if isinstance(n, ast.ImportFrom) and stale(n):
            drop.update(range(n.lineno - 1, n.end_lineno))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            runtime |= {a.asname or a.name.split(".")[0] for a in n.names}
    # each name is imported once: a type-only import repeats nothing imported already and is used somewhere, and a
    # block left without one goes (tic-tac-toe rerun 2026-12-13, CR-007: the merge kept the current file's header,
    # so an import clean-up the agent wrote never reached the code)
    seen = set(runtime)
    for n in tree.body:
        if not (isinstance(n, ast.If) and getattr(n.test, "id", getattr(n.test, "attr", None)) == "TYPE_CHECKING"
                and not n.orelse and all(isinstance(b, (ast.Import, ast.ImportFrom, ast.Pass)) for b in n.body)):
            continue
        left = 0
        for b in n.body:
            names = {a.asname or a.name.split(".")[0] for a in getattr(b, "names", [])}
            if isinstance(b, ast.Pass) or names <= seen or (isinstance(b, ast.ImportFrom) and stale(b)):
                drop.update(range(b.lineno - 1, b.end_lineno))
            else:
                seen |= names
                left += 1
        if not left:
            drop.update(range(n.lineno - 1, n.end_lineno))
    if not drop:
        return source
    out = "\n".join(line for k, line in enumerate(lines) if k not in drop)
    return re.sub(r"\n{4,}", "\n\n\n", out) + "\n"


def _defined(nodes) -> set[str]:
    names = set()
    for n in nodes:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            names |= {t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    return names


def _lost(tree: ast.Module, klass: ast.ClassDef, merged: str, problems: list[str]) -> list[str]:
    """The safety net: every name the agent's file defines is in the merged file or named in a refusal. Anything
    else was lost by the merge itself — reported, so nothing the agent wrote can vanish without a word."""
    gone = [name for name in sorted(_defined(tree.body) | _defined(klass.body))
            if not re.search(rf"\b{re.escape(name)}\b", merged) and not any(name in p for p in problems)]
    return [f"{name} was lost in the merge (a merge bug, reported so nothing disappears silently)" for name in gone]


def deployment_context(model: ProjectModel) -> str:
    out = []
    for cid, c in model.components.items():
        classes = [cl.name for cl in model.classes.values() if cl.component == cid]
        out.append(f"Component {cid} {c.name}{' (external)' if c.external else ''}: {', '.join(classes) or '-'}")
    for nid, n in model.nodes.items():
        out.append(f"Node {nid} {n.name} [{n.kind}] image={n.image} ports={n.ports} health={n.healthcheck}")
    for p in model.comm_paths.values():
        out.append(f"Path {p.a} -- {p.b}: {p.protocol} {p.port or ''}")
    return "\n".join(out) or "(no deployment view)"


def requirements_context(model: ProjectModel) -> str:
    rows = []
    for rid, r in model.requirements.items():
        rows.append(f"{rid} {r.name}" + (f": {r.description}" if r.description else ""))
        rows += [f"  {a.id}: given {a.given}; when {a.when}; then {a.then}" for a in r.acceptance]
    rows += [f"{bid} (rule) {b.name}: {b.condition}" for bid, b in model.rules.items()]
    return "\n".join(rows) or "(none)"


def sequence_context(model: ProjectModel) -> str:
    ops = {o.id: (cl.name, o.name) for cl in model.classes.values() for o in cl.operations}
    out = []
    for s in model.sequences.values():
        names = {p.id: e.name for p in s.participants
                 if (e := model.classes.get(p.ref) or model.actors.get(p.ref) or model.components.get(p.ref))}
        out.append(f"Sequence {s.name}:")
        for m in s.messages:
            op = ops.get(m.op_ref)
            label = f"{op[0]}.{op[1]}({m.args})" if op else (m.args or m.kind)
            out.append(f"  {names.get(m.source, '?')} -> {names.get(m.target, '?')}: {label}"
                       + (f" [{m.alt_guard}]" if m.alt_guard else ""))
    return "\n".join(out) or "(none)"


def use_case_context(model: ProjectModel) -> str:
    return "\n".join(f"- {uid} {u.name} (actor {model.actors[u.primary_actor].name if u.primary_actor in model.actors else '?'}): "
                     + " / ".join(s.text for s in u.main_flow) for uid, u in model.use_cases.items())
