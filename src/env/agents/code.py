"""CodeAgent (P4): fills method bodies into the deterministic skeleton, one class per call (plan §2.1).

The LLM never writes signatures, class headers or trace comments — those come from the design via
`PythonAdapter.scaffold` — so "classes in the class diagram appear in the code" holds by construction.
Per class it returns runtime imports and method bodies (ADR 0013: domain-shaped draft, code applies it).
A separate `entrypoint` call writes the glue the design does not model (CLI / web app, dependencies),
restricted to an allowlist of paths and traced to the components.
"""

# implements: ENV-30, ENV-31

import ast
import copy
import os
import re
import sys
import textwrap
from dataclasses import dataclass, field

from pydantic import BaseModel

from env.adapters.python import ALLOWED_THIRD_PARTY, GLUE_PATHS, PythonAdapter, dedent_body, enum_member, ident, pascal, snake

CHANGE = ("This is a CHANGE of existing code: the skeleton below is the CURRENT code of the class, with its working "
          "method bodies. Return the whole file with only the changes the request needs; keep every method that "
          "works exactly as it is.\n\n")
ROUTES_MISSING = ("The entry point does not serve these routes of the design. Add each one exactly (method and path), "
                  "calling its controller operation:\n")
RULES_BROKEN = ("Your file broke these rules of the design. Return the WHOLE file again with them fixed (a helper the "
                "design does not have must be private, `_name`):\n")
from env.artefacts.model import DesignClass, ProjectModel
from env.deploy.render import command_problem, default_command
from env.llm.client import LLMClient, LLMResult
from env.llm.usage import ScopedPool

from .prompts import load_prompt

class MethodBody(BaseModel):
    name: str
    body: str
    signature: str = ""  # only for a method the skeleton does not have: its `def` header


class ClassCode(BaseModel):
    source: str = ""  # the whole class file (prompt v8); `imports` + `methods` is the older body-by-body answer
    imports: list[str] = []
    methods: list[MethodBody] = []
    notes: str = ""


class GlueFile(BaseModel):
    path: str
    content: str


class EntrypointCode(BaseModel):
    kind: str  # cli | web
    files: list[GlueFile]
    dependencies: list[str] = []
    run: str
    port: int | None = None
    health: str | None = None
    smoke_input: list[str] = []  # one scripted CLI session, typed in by the P6 check before the input ends


@dataclass
class CodeResult:
    files: dict[str, str]
    warnings: list[str] = field(default_factory=list)
    tokens: int = 0
    cached: bool = True
    entry: EntrypointCode | None = None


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


def class_context(model: ProjectModel, cid: str) -> str:
    """What one class needs to know: its design, the rules and requirements it serves, how it is called."""
    c: DesignClass = model.classes[cid]
    out = [f"Class {cid} {c.name} <<{c.stereotype or 'class'}>>: {c.description}"]
    rules = {r for o in c.operations for r in o.rule_refs}
    reqs = {t.target for t in model.traces if t.source in {cid, *(o.id for o in c.operations)} and t.target in model.requirements}
    if reqs:
        out.append("Requirements it implements (acceptance criteria are the expected behaviour):")
        for rid in sorted(reqs):
            r = model.requirements[rid]
            out.append(f"- {rid} {r.name}: {r.description}")
            out += [f"    {a.id}: given {a.given}; when {a.when}; then {a.then}" for a in r.acceptance]
    if rules:
        out.append("Business rules it enforces:")
        out += [f"- {b} {model.rules[b].name}: {model.rules[b].condition}" for b in sorted(rules) if b in model.rules]
    calls = []
    ops = {o.id: (cl.name, o.name) for cl in model.classes.values() for o in cl.operations}
    for s in model.sequences.values():
        parts = {p.id: p.ref for p in s.participants}
        names = {p.id: (model.classes.get(p.ref) or model.actors.get(p.ref) or model.components.get(p.ref)).name
                 for p in s.participants if (model.classes.get(p.ref) or model.actors.get(p.ref) or model.components.get(p.ref))}
        if cid not in parts.values():
            continue
        calls.append(f"Sequence {s.name}:")
        for m in s.messages:
            op = ops.get(m.op_ref)
            label = f"{op[0]}.{op[1]}({m.args})" if op else (m.args or m.kind)
            guard = f" [{m.alt_guard}]" if m.alt_guard else ""
            calls.append(f"  {names.get(m.source, '?')} -> {names.get(m.target, '?')}: {label}{guard}")
    out += calls
    if c.realises_concept in model.concepts:
        out.append(f"Realises domain concept {model.concepts[c.realises_concept].name}.")
    return "\n".join(out)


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


def _methods(source: str, cls: str) -> set[str]:
    """The method names `cls` has in `source` (none if it does not parse)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
    return {f.name for f in (node.body if node else []) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}


class CodeAgent:
    name = "CodeAgent"
    phase = "P4"

    def __init__(self, llm: LLMClient, adapter: PythonAdapter | None = None, workers: int = 4,
                 one_call: bool | None = None):
        self.llm = llm
        self.adapter = adapter or PythonAdapter()
        self.workers = workers
        # lean mode (default): the whole app in ONE call that sees everything (ADR 0034); otherwise one per class
        self.one_call = os.environ.get("ENV_LEAN", "1") == "1" if one_call is None else one_call

    def _ask(self, model: ProjectModel, cid: str, skeleton: str, feedback: str) -> LLMResult:
        return self.llm.call(self.name, load_prompt("code.class"), {
            "context": class_context(model, cid), "interfaces": interfaces(model, self.adapter),
            "skeleton": skeleton, "feedback": feedback or "(none)"}, ClassCode, phase=self.phase)

    def fill_class(self, model: ProjectModel, cid: str, skeleton: str, feedback: str = "",
                   change: bool = False) -> tuple[str, list[str], LLMResult]:
        c = model.classes[cid]
        result = self._ask(model, cid, skeleton, feedback)
        if result.value.source.strip():
            # The model wrote the whole file as plain Python; the parser holds it to the design. What breaks a rule
            # goes back once with every problem named; what is still wrong after that is dropped and said.
            source, problems = merge_class_file(self.adapter, model, cid, skeleton, result.value.source,
                                                complete=not change, constructor=self._constructor)
            if problems:
                again = self._ask(model, cid, skeleton, (feedback + "\n\n" if feedback else "") + RULES_BROKEN
                                  + "\n".join(f"- {p}" for p in problems) + "\n\nYour file was:\n" + result.value.source)
                again.prompt_tokens += result.prompt_tokens
                again.completion_tokens += result.completion_tokens
                result = again
                if result.value.source.strip():
                    source, problems = merge_class_file(self.adapter, model, cid, skeleton, result.value.source,
                                                        complete=not change, constructor=self._constructor)
            return (self.adapter.modernise_template_calls(source),
                    [f"{c.name}: {p} — left out" for p in problems], result)
        source, warnings = skeleton, []
        imports = []
        for line in result.value.imports:
            if _import_ok(line):
                imports.append(line.strip())
            else:
                warnings.append(f"{c.name}: import not allowed and dropped: {line.strip()[:80]}")
        imports = [i for i in imports if i not in source.splitlines()]  # a change starts from code that has them
        if imports:
            lines = source.splitlines()
            at = next(i for i, l in enumerate(lines) if l.startswith("from typing import TYPE_CHECKING")) + 1
            source = "\n".join(lines[:at] + imports + lines[at:]) + "\n"
        cls = pascal(c.name)  # the class name the skeleton uses
        designed = {snake(o.name) for o in c.operations}
        for m in result.value.methods:
            raw = m.name.split(".")[-1].split("(")[0].strip()
            name = raw if raw.startswith("__") else snake(raw)
            try:
                if name in designed:
                    source = self.adapter.replace_body(source, f"{cls}.{name}", m.body)
                elif raw != "__init__" and raw in _methods(source, cls):
                    # a helper the current code already has (e.g. `_main_page`, which renders the page every
                    # operation returns). Kaffeekasse run 2026-12-04: the fix of a bug ticket was in such a helper,
                    # was ignored as "not an operation of the design", and both fix attempts changed nothing.
                    source = self.adapter.replace_body(source, f"{cls}.{raw}", m.body)
                elif name == "__init__":
                    source = self._constructor(source, cls, m.body, c)
                elif m.signature:
                    # A fix may need a method the class diagram lacks (to-do run 2026-12-01: dropping it left the
                    # app broken through every repair round). It is written; a public one is drift, and the
                    # orchestrator turns drift into a design ticket, so the diagram catches up (code → design).
                    source = self.adapter.add_method(source, cls, m.signature, m.body)
                    if not name.startswith("_"):
                        warnings.append(f"{c.name}.{name}: added, but not in the class diagram — the design must "
                                        "be updated")
                else:
                    warnings.append(f"{c.name}.{m.name}: not an operation of the design and no signature given, ignored")
            except (SyntaxError, KeyError, ValueError) as e:
                warnings.append(f"{c.name}.{name}: body not usable ({type(e).__name__}: {e}), left as it was")
        return self.adapter.modernise_template_calls(source), warnings, result

    def change_class(self, model: ProjectModel, cid: str, current: str, request: str) -> tuple[str, list[str], LLMResult]:
        """Change EXISTING code (a repair, a change request, a ticket): the current source is the starting point and
        only the methods the answer returns are replaced. Live run 2026-12-03: repairs started from the empty
        design skeleton, so the CodeAgent never saw the code it fixed and rewrote every method — 25–30 passing
        tests broke each round and every round was put back."""
        return self.fill_class(model, cid, current, CHANGE + request, change=True)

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

    def generate(self, model: ProjectModel, feedback: str = "", log=None) -> CodeResult:
        if self.one_call:
            return self.generate_all(model, feedback, log)
        files = self.adapter.scaffold(model)
        out = CodeResult(files=dict(files))
        todo = [cid for cid, c in sorted(model.classes.items()) if c.operations and c.stereotype != "interface"]

        def one(cid: str):
            path = self.adapter.module_of(model, cid)
            return cid, path, self.fill_class(model, cid, files[path], feedback)

        with ScopedPool(max_workers=self.workers) as pool:
            for cid, path, (source, warnings, r) in pool.map(one, todo):
                out.files[path] = source
                out.warnings += warnings
                out.tokens += r.prompt_tokens + r.completion_tokens
                out.cached = out.cached and r.cached
                if log:
                    log(f"{model.classes[cid].name}: {len(r.value.methods)} method(s) implemented", r)
        entry = self.entrypoint(model, out, feedback)
        missing = missing_routes(model, out.files)
        if missing:  # the designed API is not optional: name what is missing once, then report what still is
            entry = self.entrypoint(model, out, (feedback + "\n" if feedback else "") + ROUTES_MISSING
                                    + "\n".join(f"- {r}" for r in missing), current={p: c for p, c in out.files.items()
                                             if GLUE_PATHS.match(p) and p not in files})
            out.warnings += [f"entry point: designed route {r} is not served" for r in missing_routes(model, out.files)]
        if log:
            log(f"Entry point ({entry.value.kind}): run with `{entry.value.run}`", entry)
        self._repair_assets(model, out, feedback)  # its warnings are logged with the others
        return out

    def _ask_all(self, model: ProjectModel, skeletons: dict[str, str], feedback: str) -> LLMResult:
        return self.llm.call(self.name, load_prompt("code.all"), {
            "description": model.meta.name, "requirements": requirements_context(model),
            "use_cases": use_case_context(model), "sequences": sequence_context(model),
            "deployment": deployment_context(model), "interfaces": interfaces(model, self.adapter),
            "skeletons": "\n\n".join(f"--- {rel} ---\n{text}" for rel, text in sorted(skeletons.items())
                                      if rel.endswith(".py")),
            "feedback": feedback or "(none)"}, EntrypointCode, phase=self.phase)

    def _apply_all(self, model: ProjectModel, out: CodeResult, base: dict[str, str], entry: EntrypointCode,
                   change: bool) -> list[str]:
        """Put the files of one whole-app answer into `out`: a designed module is merged into its skeleton (the design
        keeps names, signatures and traces), glue goes where glue may go. Returns the problems found."""
        owner = {self.adapter.module_of(model, cid): cid for cid in model.classes}
        problems: list[str] = []
        for f in entry.files:
            rel = f.path.strip().lstrip("/").removeprefix("03-code/")
            content = f.content if f.content.endswith("\n") else f.content + "\n"
            if rel in owner:
                source, found = merge_class_file(self.adapter, model, owner[rel], out.files.get(rel, base[rel])
                                                 if change else base[rel], content, complete=not change,
                                                 constructor=self._constructor)
                out.files[rel] = self.adapter.modernise_template_calls(source)
                problems += [f"{rel}: {p}" for p in found]
            elif rel in base:
                continue  # generated by the environment (app/clock.py, enums): never overwritten
            elif GLUE_PATHS.match(rel):
                out.files[rel] = self.adapter.modernise_template_calls(content) if rel.endswith(".py") else content
            else:
                out.warnings.append(f"file {rel!r} is outside the allowed paths, dropped")
        if not change:
            problems += [f"{rel}: the file is missing — write it with every designed method"
                         for rel, cid in sorted(owner.items()) if model.classes[cid].operations
                         and model.classes[cid].stereotype != "interface" and rel not in {
                             f.path.strip().lstrip("/") for f in entry.files}]
        deps = [d for d in entry.dependencies if re.split(r"[<>=\[ ]", d)[0].lower() in ALLOWED_THIRD_PARTY]
        out.warnings += [f"dependency {d!r} not allowed, dropped" for d in entry.dependencies if d not in deps]
        if deps or not change:
            out.files["requirements.txt"] = "".join(f"{d}\n" for d in deps)
        problem = command_problem(entry.run)
        if problem:
            entry.run = default_command(entry.kind, entry.port)
            out.warnings.append(f"entry point: {problem} — using `{entry.run}`")
        out.entry = entry
        return problems

    def generate_all(self, model: ProjectModel, feedback: str = "", log=None) -> CodeResult:
        """The whole app in ONE call with everything in view (requirements, design, skeletons); then the deterministic
        checks — design names, designed routes, templates and paths — and, only if they find something, ONE more call
        that gets the problems and the current files. Room booking 2026-12-06: one call per class plus an entry point
        call wrote classes that did not fit together; the app needed many repair rounds."""
        base = self.adapter.scaffold(model)
        out = CodeResult(files=dict(base))
        r = self._ask_all(model, base, feedback)
        out.tokens += r.prompt_tokens + r.completion_tokens
        out.cached = r.cached
        problems = self._apply_all(model, out, base, r.value, change=False)
        if log:
            log(f"Whole app written in one call: {len(r.value.files)} file(s), run with `{r.value.run}`", r)
        problems += [f"designed route {x} is not served" for x in missing_routes(model, out.files)]
        problems += self.adapter.asset_problems(out.files)
        if problems:
            current = {p: c for p, c in out.files.items() if p != "requirements.txt" and p not in base or p in {
                self.adapter.module_of(model, cid) for cid in model.classes}}
            note = ("This is a CHANGE: the app you wrote has these problems. Return only the files you change, each "
                    "COMPLETE:\n" + "\n".join(f"- {p}" for p in problems) + "\n\nThe current files:\n"
                    + "\n\n".join(f"--- {rel} ---\n{text}" for rel, text in sorted(current.items())))
            fix = self._ask_all(model, base, (feedback + "\n\n" if feedback else "") + note)
            out.tokens += fix.prompt_tokens + fix.completion_tokens
            out.cached = out.cached and fix.cached
            left = self._apply_all(model, out, base, fix.value, change=True)
            if not fix.value.files:
                out.entry = r.value
            left += [f"designed route {x} is not served" for x in missing_routes(model, out.files)]
            left += self.adapter.asset_problems(out.files)
            out.warnings += [f"{p} — still open" for p in dict.fromkeys(left)]
            if log:
                log(f"{len(problems)} problem(s) sent back once; {len(left)} still open", fix)
        return out

    def _repair_assets(self, model: ProjectModel, out: CodeResult, feedback: str) -> None:
        """Missing templates and working-directory paths are found statically and fixed before anyone runs the app:
        a class file gets its class rewritten, the rest (templates, glue) one more entry-point call."""
        problems = self.adapter.asset_problems(out.files)
        if not problems:
            return
        owner = {self.adapter.module_of(model, cid): cid for cid in model.classes}
        in_class = [p for p in problems if p.split(":", 1)[0] in owner and "template '" not in p]
        if in_class:
            for path in sorted({p.split(":", 1)[0] for p in in_class}):
                note = "\n".join(p for p in in_class if p.startswith(path + ":"))
                source, warnings, r = self.fill_class(model, owner[path], self.adapter.scaffold(model)[path],
                                                      f"{feedback}\nFix these problems:\n{note}".strip())
                out.files[path], out.warnings = source, out.warnings + warnings
                out.tokens += r.prompt_tokens + r.completion_tokens
        rest = [p for p in problems if p not in in_class]
        if rest:
            self.entrypoint(model, out, f"{feedback}\nThe app is not complete yet. Write the missing files (allowed "
                            "glue paths) and fix these problems:\n" + "\n".join(rest))
        left = set(self.adapter.asset_problems(out.files))
        for p in problems:
            out.warnings.append(f"{p} — {'still open' if p in left else 'repaired'}")

    def entrypoint(self, model: ProjectModel, out: CodeResult, feedback: str = "",
                   current: dict[str, str] | None = None) -> LLMResult:
        """The glue the design does not model (CLI or web entry point, dependencies), written into `out`.
        Also used on its own when the developer asks for a change to `app/main.py` (ADR 0014). With `current`
        (the glue files as they are) it is a change: it sees them, and what it does not return stays."""
        if current:
            feedback = ("This is a CHANGE of the existing entry point. The current files are below: change only what "
                        "the request needs and keep everything else exactly as it is (every route, function and "
                        "template that works). Return only the files you change, each one complete.\n\n"
                        + "\n\n".join(f"--- {rel} (current) ---\n{text}" for rel, text in sorted(current.items()))
                        + "\n\n--- the request ---\n" + feedback)
        entry = self.llm.call(self.name, load_prompt("code.entrypoint"), {
            "description": model.meta.name, "interfaces": interfaces(model, self.adapter),
            "deployment": deployment_context(model), "use_cases": use_case_context(model),
            "feedback": feedback or "(none)"}, EntrypointCode, phase=self.phase)
        out.tokens += entry.prompt_tokens + entry.completion_tokens
        out.cached = out.cached and entry.cached
        designed = set(self.adapter.scaffold(model))
        for f in entry.value.files:
            if GLUE_PATHS.match(f.path) and f.path not in designed:
                content = f.content if f.content.endswith("\n") else f.content + "\n"
                out.files[f.path] = self.adapter.modernise_template_calls(content) if f.path.endswith(".py") else content
            else:
                out.warnings.append(f"entry point: file {f.path!r} is outside the allowed glue paths or overwrites "
                                    "a designed module, dropped")
        deps = [d for d in entry.value.dependencies if re.split(r"[<>=\[ ]", d)[0].lower() in ALLOWED_THIRD_PARTY]
        out.warnings += [f"dependency {d!r} not allowed, dropped" for d in entry.value.dependencies if d not in deps]
        if deps or not current:  # a change that names no dependency keeps requirements.txt as it is
            out.files["requirements.txt"] = "".join(f"{d}\n" for d in deps)
        problem = command_problem(entry.value.run)
        if problem:  # P6 executes this command: only ever the generated app
            fallback = default_command(entry.value.kind, entry.value.port)
            out.warnings.append(f"entry point: {problem} — using `{fallback}`")
            entry.value.run = fallback
        out.entry = entry.value
        return entry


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
    klass = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
    if klass is None:
        return base, problems + [f"class {cls} is missing from the file"]
    seen = set()
    for item in klass.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = item.name
            seen.add(name)
            body = _body_text(text, item)
            try:
                if name == "__init__" and name not in have:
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
                    stub = copy.copy(item)
                    stub.body, stub.decorator_list = [ast.Pass()], []
                    header = ast.unparse(ast.fix_missing_locations(stub)).splitlines()[0].rstrip(":")
                    out = adapter.add_method(out, cls, header, body)
            except (SyntaxError, KeyError, ValueError) as e:
                problems.append(f"{name}: not usable ({type(e).__name__}: {e})")
        elif isinstance(item, (ast.AnnAssign, ast.Assign)):
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            new = [t.id for t in targets if isinstance(t, ast.Name) and t.id not in fields and _public(t.id)
                   and not t.id.isupper()]
            if new:
                problems.append(f"{cls}: field {', '.join(new)} is not in the class diagram (use a private _name)")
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
    merged = "\n".join(lines) + "\n"
    try:
        ast.parse(merged)
    except SyntaxError as e:  # never return broken code
        return out, problems + [f"imports or helpers did not fit ({e.msg})"]
    return merged, problems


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
