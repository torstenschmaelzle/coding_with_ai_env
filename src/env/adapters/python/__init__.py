"""Python adapter: skeleton from the design class diagram, `ast`-based structure extraction, body patching.

`scaffold` makes the design/code alignment structural (P4, C5): every design class becomes a module
`app/<snake_name>.py`, every attribute a field, every operation a method with the exact signature and a
`# trace: OP-…` comment. The CodeAgent later only replaces method bodies, so signatures cannot drift.
Type hints use `from __future__ import annotations` + `TYPE_CHECKING` imports, so entity classes may
reference each other without circular imports.
"""

# implements: ENV-30, ENV-31, ENV-32

import ast
import keyword
import os
import re
import subprocess
import sys
import textwrap
from collections import Counter
from pathlib import Path

from env.adapters.base import CheckResult, CodeStructure, CodeSymbol, PlatformConflict
from env.adapters.python.platform import ALLOWED_THIRD_PARTY, GLUE_PATHS, PLATFORM, platform_conflicts
from env.artefacts.model import DesignClass, Operation, ProjectModel, TypeRef

TRACE = re.compile(r"#\s*trace:\s*([A-Z]{2,4}-\d{3,})")
EXCEPTION_PROSE = re.compile(r"^\s*(an?\s+)?(exception|error)\b|\b(exception|error)\s+(that is\s+)?raised\b|\braised\s+when\b",
                             re.I)
PRIMITIVES = {"str": "str", "string": "str", "int": "int", "integer": "int", "float": "float", "double": "float",
              "decimal": "float", "bool": "bool", "boolean": "bool", "date": "date", "datetime": "datetime",
              "time": "time", "timedelta": "timedelta", "none": "None", "void": "None", "dict": "dict",
              "uuid": "str", "any": "object", "object": "object", "bytes": "bytes"}
DATETIME = {"date", "datetime", "time", "timedelta"}
RESERVED_MODULES = {"main", "web", "templates", "static", "clock"}  # the entry point's glue paths (CodeAgent)

# The one source of the current time in every generated app. Tests guessed which module reads the clock and
# patched `datetime` there; the code bound it in three different ways, and two repair rounds argued about where
# the freeze belongs while the rule itself was right (room booking runs, 2026-12-05).
CLOCK = '''"""The one source of the current time (generated). The app reads the time ONLY through now() and today();
a test sets it with: from app import clock; monkeypatch.setattr(clock, "now", lambda: datetime(2024, 3, 6, 8, 0))."""
from datetime import date, datetime


def now() -> datetime:
    return datetime.now()


def today() -> date:
    return now().date()
'''
_NOW = [(re.compile(r"\bdatetime\.datetime\.(?:now|today)\(\)"), "clock.now()"),
        (re.compile(r"\bdatetime\.date\.today\(\)"), "clock.today()"),
        (re.compile(r"(?<![\w.])datetime\.(?:now|today)\(\)"), "clock.now()"),
        (re.compile(r"(?<![\w.])date\.today\(\)"), "clock.today()")]


MAIN_MODULE = '''"""`python -m app` runs the entry point app/main.py (generated)."""
import runpy

runpy.run_module("app.main", run_name="__main__")
'''


def finish_code(code_root: Path | str, package: str = "app") -> list[str]:
    """The fixed parts every generated app has, whatever the agents wrote: the clock as the one source of the time
    and `python -m app` as a second way to start it (task CLI run 2026-12-05: tests called `python -m app`, the
    entry point was app/main.py, five tests failed for that alone). Returns the files it changed."""
    root = Path(code_root) / package
    changed = use_clock(code_root, package)
    if (root / "main.py").exists() and not (root / "__main__.py").exists():
        (root / "__main__.py").write_text(MAIN_MODULE, encoding="utf-8")
        changed.append(f"{package}/__main__.py")
    return changed


def use_clock(code_root: Path | str, package: str = "app") -> list[str]:
    """Make every module of the app read the time through `app.clock` (written if missing). Returns the files
    it changed. Deterministic: a CodeAgent that still wrote datetime.now() is corrected, not asked again."""
    root = Path(code_root) / package
    if not root.is_dir():
        return []
    clock = root / "clock.py"
    if not clock.exists():
        clock.write_text(CLOCK, encoding="utf-8")
    changed = []
    for f in sorted(root.rglob("*.py")):
        if f == clock:
            continue
        src = f.read_text(encoding="utf-8")
        new = src
        for pattern, repl in _NOW:
            new = pattern.sub(repl, new)
        if new == src:
            continue
        if not re.search(rf"^from {package} import (.*\b)?clock\b", new, re.M):
            try:
                tree = ast.parse(new)
            except SyntaxError:
                continue
            imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            after = imports[-1].end_lineno if imports else (
                tree.body[0].end_lineno if tree.body and isinstance(tree.body[0], ast.Expr) else 0)
            lines = new.splitlines(keepends=True)
            lines.insert(after, f"from {package} import clock\n")
            new = "".join(lines)
        f.write_text(new, encoding="utf-8")
        changed.append(f.relative_to(code_root).as_posix())
    return changed


def docstring(text: str, indent: str = "") -> str:
    """`text` as a triple-quoted Python docstring that always parses: backslashes and double quotes are escaped,
    so LLM text ending in a quote (`... shows "too high"`) cannot close the string early (Number Guess run)."""
    safe = str(text).replace("\\", "\\\\").replace('"', '\\"')
    return indent + '"' * 3 + safe + '"' * 3


def snake(name: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name.strip()).lower()
    s = re.sub(r"[^a-z0-9_]+", "_", s).strip("_") or "x"
    return s + "_" if keyword.iskeyword(s) or s[0].isdigit() else s


def pascal(name: str) -> str:
    parts = re.split(r"[^A-Za-z0-9]+", name.strip())
    s = "".join(p[:1].upper() + p[1:] for p in parts if p) or "X"
    return "X" + s if s[0].isdigit() else s


def ident(name: str) -> str:
    s = snake(name)
    return s


def enum_member(literal: str) -> str:
    """The constant name of an enum value: "In progress" -> IN_PROGRESS (the value stays "In progress")."""
    return re.sub(r"[^A-Z0-9_]", "_", literal.upper()) or "X"


# Every generated enum accepts its value, its name and any letter case ("food" / "FOOD" / "Food").
MISSING = ["", "    @classmethod", "    def _missing_(cls, value):",
           "        text = str(value).strip().casefold()",
           "        for member in cls:",
           "            if text in (member.value.casefold(), member.name.casefold()):",
           "                return member",
           "        return None"]



def _parses(body: str) -> bool:
    try:
        ast.parse("def f():\n" + textwrap.indent(body, "    "))
        return True
    except SyntaxError:
        return False


def dedent_body(body: str) -> str:
    """A function body from an LLM, dedented. Models often send the first line flush and the rest with the
    indentation of the def they cut it from (room booking run 2026-12-05: tests dropped, a method left a stub);
    when the plain dedent does not parse, the other lines are moved to the first line's level."""
    text = textwrap.dedent(body).strip("\n")
    lines = text.splitlines()
    rest = [line for line in lines[1:] if line.strip()]
    if not rest or lines[0][:1].isspace() or _parses(text):
        return text
    pad = min(len(line) - len(line.lstrip()) for line in rest)
    fixed = "\n".join([lines[0], *(line[pad:] if line.strip() else "" for line in lines[1:])])
    return fixed if _parses(fixed) else text

class PythonAdapter:
    language = "python"
    package = "app"
    platform = PLATFORM  # what can be built — told to the RequirementsAgent (P1)

    def platform_conflicts(self, text: str) -> list[PlatformConflict]:
        return platform_conflicts(text)

    # ------------------------------------------------------------------ names
    def _stems(self, model: ProjectModel) -> dict[str, str]:
        """Element ID → module name. Two elements whose names give the same module, or a name that is one of
        the entry point's paths (`main`, `web`, …), get their ID appended, so no file overwrites another."""
        names = {eid: snake(el.name) for eid, el in [*model.enums.items(), *model.classes.items()]}
        counts = Counter(names.values())
        return {eid: f"{stem}_{snake(eid)}" if counts[stem] > 1 or stem in RESERVED_MODULES else stem
                for eid, stem in names.items()}

    def module_of(self, model: ProjectModel, eid: str) -> str:
        return f"{self.package}/{self._stems(model)[eid]}.py"

    def import_of(self, model: ProjectModel, eid: str) -> str:
        """`from <this> import <ClassName>` for a design class or enumeration."""
        return f"{self.package}.{self._stems(model)[eid]}"

    def _type(self, model: ProjectModel, t: TypeRef | None, needs: set[str]) -> str:
        if t is None:
            return "None"
        if t.ref and (t.ref in model.classes or t.ref in model.enums):
            name = pascal((model.classes.get(t.ref) or model.enums[t.ref]).name)
            needs.add(t.ref)
        else:
            base = PRIMITIVES.get(t.name.strip().lower())
            if base in DATETIME:
                needs.add(base)
            name = base or "object"
        return {"list": f"list[{name}]", "set": f"set[{name}]", "optional": f"{name} | None"}.get(t.collection or "", name)

    # ------------------------------------------------------------------ scaffold
    def _imports(self, model: ProjectModel, eid: str, needs: set[str]) -> list[str]:
        lines = ["from __future__ import annotations", ""]
        std = sorted(n for n in needs if n in DATETIME)
        if std:
            lines.append(f"from datetime import {', '.join(std)}")
        refs = sorted(n for n in needs if n != eid and (n in model.classes or n in model.enums))
        lines.append("from typing import TYPE_CHECKING")
        if refs:
            lines += ["", "if TYPE_CHECKING:"]
            for r in refs:
                el = model.classes.get(r) or model.enums[r]
                lines.append(f"    from {self.import_of(model, r)} import {pascal(el.name)}")
        return lines

    def _operation(self, model: ProjectModel, o: Operation, needs: set[str], abstract: bool) -> list[str]:
        params = [] if o.static else ["self"]
        for p in o.params:
            params.append(f"{ident(p.name)}: {self._type(model, p.type, needs)}")
        ret = self._type(model, o.returns, needs)
        deco = ["    @staticmethod"] if o.static else []
        rules = f" (rules: {', '.join(o.rule_refs)})" if o.rule_refs else ""
        route = f" — route: {o.route}" if o.route else ""  # the designed web API (ADR 0032)
        return [*deco, f"    def {ident(o.name)}({', '.join(params)}) -> {ret}:  # trace: {o.id}",
                docstring(f"{o.name}{rules}{route}.", "        "),
                "        raise NotImplementedError"]

    def _is_exception(self, model: ProjectModel, cid: str, seen: frozenset = frozenset()) -> bool:
        c = model.classes[cid]
        # by name, or by what the design says it is (task CLI 2026-12-05: "TaskNotFound: Exception raised when a done
        # command names an id that does not exist" was a plain class, and every raise/except of it failed)
        if pascal(c.name).endswith(("Error", "Exception", "NotFound", "Denied", "Exceeded", "Conflict", "Failed")):
            return True
        if c.stereotype in (None, "") and EXCEPTION_PROSE.search(c.description or ""):
            return True
        return any(g in model.classes and g not in seen and self._is_exception(model, g, seen | {cid})
                   for g in c.generalises)

    COLLABORATORS = ("service", "repository", "controller")

    def _uses(self, model: ProjectModel, cid: str) -> list[str]:
        """Services, repositories and controllers this class uses by an association or dependency, in diagram order."""
        out: list[str] = []
        for a in sorted(model.associations.values(), key=lambda x: x.id):
            t = model.classes.get(a.target)
            if a.source == cid and a.target != cid and t and t.stereotype in self.COLLABORATORS and a.target not in out:
                out.append(a.target)
        return out

    def _collaborators(self, model: ProjectModel, cid: str) -> list[tuple[str, bool]]:
        """(class, build it by default) for every collaborator. A `uses` line in the class diagram becomes a constructor
        parameter, so the code and the tests agree on how the pieces are wired (live run 2026-12-04: KittyService had
        only a dependency on KittyRepository, no constructor, and 91 of 116 tests failed). A collaborator that leads
        back to this class is not built by default: that would recurse forever."""
        def reaches(start: str, goal: str) -> bool:
            seen, todo = set(), [start]
            while todo:
                n = todo.pop()
                if n == goal:
                    return True
                if n not in seen:
                    seen.add(n); todo += self._uses(model, n)
            return False
        return [(t, not reaches(t, cid)) for t in self._uses(model, cid)]

    def _class(self, model: ProjectModel, cid: str, c: DesignClass) -> str:
        needs: set[str] = set()
        name = pascal(c.name)
        bases = [pascal(model.classes[g].name) for g in c.generalises if g in model.classes]
        bases += [pascal(model.classes[i].name) for i in c.implements if i in model.classes]
        for b in [*c.generalises, *c.implements]:
            needs.add(b)
        # A class named ...Error/...Exception is raised and caught, so it must be an Exception (live run
        # 2026-12-02: a @dataclass TitleValidationError broke every `raise` and `pytest.raises` on it).
        exc = self._is_exception(model, cid)
        if exc and not bases:
            bases = ["Exception"]
        entity = c.stereotype in ("entity", "dto") and not exc
        body: list[str] = []
        if entity:
            fields = []
            for a in c.attributes:
                ann = self._type(model, a.type, needs)
                default = " = field(default_factory=list)" if a.type.collection == "list" else \
                          " = field(default_factory=set)" if a.type.collection == "set" else \
                          " = None" if a.type.collection == "optional" else ""
                fields.append((default != "", f"    {ident(a.name)}: {ann}{default}  # trace: {a.id}"))
            body += [f for _, f in sorted(fields, key=lambda x: x[0])]  # fields without default first
        collab = [] if entity or exc or c.stereotype == "interface" else self._collaborators(model, cid)
        ctor = None if entity or exc else next((o for o in c.operations if o.name == "__init__"), None)
        if not entity and (c.attributes or collab or ctor):
            # an attribute that names a collaborator (room_repository: RoomRepository) AND the association to it are
            # one constructor parameter, not two (room booking 2026-12-05: "duplicate argument 'room_repository'",
            # every module that imported the service failed, and each repair rebuilt the same skeleton)
            # The same holds for an attribute of the collaborator's TYPE under another name (tic-tac-toe 2026-12-11:
            # `repository: GameRepository` beside a `uses` gave `repository` AND `game_repository`; the CodeAgent
            # joined them in a wrapped conditional): the collaborator's parameter takes the attribute's name.
            param, traced = {}, {}  # collaborator -> parameter name; parameter name -> the attribute's trace
            for t, _ in collab:
                a = (next((a for a in c.attributes if ident(a.name) == snake(model.classes[t].name)), None)
                     or next((a for a in c.attributes if a.type.ref == t and a.type.collection is None
                              and ident(a.name) not in traced), None))
                param[t] = ident(a.name) if a else snake(model.classes[t].name)
                if a:
                    traced[param[t]] = a.id
            attrs = [a for a in c.attributes if a.id not in traced.values()]
            # A designed constructor (an operation __init__) names what must be passed in: those parameters come
            # first, required, and are never built here (departure board rerun 2026-12-12, CR-006: "the composition
            # root passes every part in" became a method `init` beside a constructor that still built each part)
            # only a part that is a class of the design must be passed in; a plain value keeps its default
            # (CR-006, second try: TransportClient(base_url, timeout_seconds) required both, main failed to import)
            parts = [p for p in (ctor.params if ctor else []) if p.type.ref in model.classes]
            given = {ident(p.name) for p in parts}
            args = [f"{ident(p.name)}: {self._type(model, p.type, needs)}" for p in parts]
            args += [f"{ident(p.name)}: {self._type(model, p.type, needs)} | None = None"
                     for p in (ctor.params if ctor else []) if p not in parts]
            given |= {ident(p.name) for p in (ctor.params if ctor else [])}
            # with a designed constructor its signature is exactly the designed one: what it does not name is set up
            # in the class (tic-tac-toe rerun 2026-12-12: __init__() gained (score, repository), P4 saw drift)
            inside = {ident(a.name) for a in attrs} | set(param.values()) if ctor else set()
            inside -= given
            args += [f"{ident(a.name)}: {self._type(model, a.type, needs)} | None = None" for a in attrs
                     if ident(a.name) not in given | inside]
            args += [f"{param[t]}: {pascal(model.classes[t].name)} | None = None" for t, _ in collab
                     if param[t] not in given | inside]
            needs.update(t for t, _ in collab)
            body.append(f"    def __init__({', '.join(['self', *args])}) -> None:" + (f"  # trace: {ctor.id}" if ctor else ""))
            if exc:  # str(error) is the message, as callers and tests expect
                values = ", ".join(ident(a.name) for a in attrs)
                body.append(f"        super().__init__(*[v for v in ({values},) if v is not None])")
            body += [f"        self.{ident(a.name)} = {'None' if ident(a.name) in inside else ident(a.name)}"
                     f"  # trace: {a.id}" for a in attrs]
            known = {ident(a.name) for a in attrs} | set(param.values())
            body += [f"        self.{ident(p.name)} = {ident(p.name)}" for p in (ctor.params if ctor else [])
                     if ident(p.name) not in known]
            for t, build in collab:  # traced only when an attribute names it: else the association is the element
                p, cls = param[t], pascal(model.classes[t].name)
                build = build and p not in given
                line = (f"        self.{p} = {cls}()" if build else f"        self.{p} = None") if p in inside else \
                    f"        self.{p} = {p} if {p} is not None else {cls}()" if build else f"        self.{p} = {p}"
                body.append(line + (f"  # trace: {traced[p]}" if p in traced else ""))
        for o in c.operations:
            if o is ctor:
                continue
            if body:
                body.append("")
            body += self._operation(model, o, needs, c.stereotype == "interface")
        if not body:
            body = ["    pass"]
        head = self._imports(model, cid, needs)
        if entity:
            head.insert(2, "from dataclasses import dataclass, field")
        bases_src = f"({', '.join(bases)})" if bases else ""
        # base classes are needed at runtime, not only for type checking
        runtime = [f"from {self.import_of(model, b)} import {pascal(model.classes[b].name)}"
                   for b in [*c.generalises, *c.implements, *(t for t, build in collab if build)] if b in model.classes]
        doc = c.description or f"{c.name} (design class {cid})."
        src = [docstring(f"{name}: {doc}"), "", *head, *runtime, "", "",
               *(["@dataclass"] if entity else []),
               f"class {name}{bases_src}:  # trace: {cid}", docstring(doc, "    "), "", *body]
        return "\n".join(src).replace('"""\n\n\n', '"""\n\n') + "\n"

    def _enum(self, eid: str, e) -> str:
        """`Category("food")`, `Category("FOOD")` and `Category("Food")` are the same member: users and requirements
        write display names, code had UPPER_CASE (live runs 2026-12-03: "Unknown category" for "Food")."""
        members = [f'    {enum_member(lit)} = "{lit}"' for lit in e.literals] or ["    pass"]
        return "\n".join([docstring(f"{e.name} (status values)."), "", "from enum import Enum", "", "",
                          f"class {pascal(e.name)}(str, Enum):  # trace: {eid}", *members, *MISSING]) + "\n"

    def scaffold(self, model: ProjectModel) -> dict[str, str]:
        files = {f"{self.package}/__init__.py": docstring(f"{model.meta.name} — generated from the design model.") + "\n"}
        for eid, e in sorted(model.enums.items()):
            files[self.module_of(model, eid)] = self._enum(eid, e)
        for cid, c in sorted(model.classes.items()):
            files[self.module_of(model, cid)] = self._class(model, cid, c)
        files[f"{self.package}/clock.py"] = CLOCK
        return files

    # ------------------------------------------------------------------ analysis
    def extract_structure(self, root: Path) -> CodeStructure:
        out = CodeStructure()
        for path in sorted(Path(root).rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if "/tests/" in f"/{rel}" or rel.startswith("tests/"):
                continue
            src = path.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src)
            except SyntaxError:
                out.unparsable.append(rel)
                continue
            lines = src.splitlines()

            def trace(node) -> str | None:
                """The `# trace:` of this node's own header line(s) — never of the first body line: a live run
                (2026-11-16) attributed `self.path = path  # trace: ATT-009` to `__init__` and reported drift."""
                body = getattr(node, "body", None)
                last = (body[0].lineno - 1) if body and isinstance(body, list) else node.end_lineno
                for ln in range(node.lineno - 1, max(node.lineno, last)):
                    m = TRACE.search(lines[ln])
                    if m:
                        return m.group(1)
                return None

            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    out.symbols.append(CodeSymbol(node.name, "class", rel, node.lineno, node.end_lineno, trace(node)))
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            stub = (len(item.body) <= 2 and isinstance(item.body[-1], ast.Raise)
                                    and "NotImplementedError" in ast.unparse(item.body[-1]))
                            out.symbols.append(CodeSymbol(f"{node.name}.{item.name}", "method", rel, item.lineno,
                                                          item.end_lineno, trace(item),
                                                          [a.arg for a in item.args.args if a.arg != "self"], not stub))
                        if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                            for st in ast.walk(item):  # attributes of plain classes are set in __init__
                                targets = st.targets if isinstance(st, ast.Assign) else [st.target] if isinstance(st, ast.AnnAssign) else []
                                for tg in targets:
                                    # the trace may sit on any line of the statement: a wrapped assignment carries
                                    # it on its closing line (tic-tac-toe 2026-12-11, reported as missing at P4)
                                    if (isinstance(tg, ast.Attribute) and isinstance(tg.value, ast.Name)
                                            and tg.value.id == "self" and trace(st)):
                                        out.symbols.append(CodeSymbol(f"{node.name}.{tg.attr}", "attribute", rel,
                                                                      st.lineno, st.end_lineno, trace(st)))
                        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                            out.symbols.append(CodeSymbol(f"{node.name}.{item.target.id}", "attribute", rel,
                                                          item.lineno, item.end_lineno, trace(item)))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.symbols.append(CodeSymbol(node.name, "function", rel, node.lineno, node.end_lineno, trace(node)))
        return out

    def replace_body(self, source: str, qualname: str, body: str) -> str:
        tree = ast.parse(source)
        cls_name, _, fn_name = qualname.rpartition(".")
        scope = tree.body
        if cls_name:
            cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name), None)
            if cls is None:
                raise KeyError(f"class {cls_name} not found")
            scope = cls.body
        fn = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn_name), None)
        if fn is None:
            raise KeyError(f"{qualname} not found")
        lines = source.splitlines()
        first = fn.body[0]
        keep_doc = isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) \
            and isinstance(first.value.value, str)
        start = (fn.body[1].lineno if keep_doc and len(fn.body) > 1 else fn.body[0].lineno) - 1
        if keep_doc and len(fn.body) == 1:
            start = fn.body[0].end_lineno
        indent = " " * (fn.col_offset + 4)
        new = textwrap.indent(dedent_body(body), indent).splitlines() or [f"{indent}pass"]
        result = lines[:start] + new + lines[fn.end_lineno:]
        out = "\n".join(result) + "\n"
        ast.parse(out)  # never return broken code
        return out

    def add_method(self, source: str, class_name: str, signature: str, body: str) -> str:
        """Append a method the design does not have (yet) to `class_name`. `signature` is one `def` header
        (no trailing colon needed); anything else — a second statement, a decorator, another name — is refused,
        so the LLM can add a method but never rewrite the class around it."""
        header = signature.strip().rstrip(":")
        try:
            parsed = ast.parse(f"{header}:\n    pass\n").body
        except SyntaxError as e:
            raise SyntaxError(f"signature is not a def header: {e.msg}") from None
        if len(parsed) != 1 or not isinstance(parsed[0], ast.FunctionDef) or parsed[0].decorator_list:
            raise SyntaxError("signature must be exactly one def header")
        tree = ast.parse(source)
        cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name), None)
        if cls is None:
            raise KeyError(f"class {class_name} not found")
        name = parsed[0].name
        if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name for n in cls.body):
            return self.replace_body(source, f"{class_name}.{name}", body)
        indent = " " * (cls.col_offset + 4)
        method = ["", f"{indent}{header}:",
                  *textwrap.indent(dedent_body(body) or "pass", indent + "    ").splitlines()]
        lines = source.splitlines()
        out = "\n".join(lines[:cls.end_lineno] + method + lines[cls.end_lineno:]) + "\n"
        ast.parse(out)  # never return broken code
        return out

    def asset_problems(self, code: "Path | dict[str, str]") -> list[str]:
        """Files the app needs at runtime that are missing or found the wrong way (static, no import): a template
        rendered by name but not under app/templates/, and an `app/...` path that only works from one working
        directory (the generated tests run each in a fresh folder), and the old TemplateResponse(name, context)
        call that Starlette 1.x no longer accepts. Live run 2026-12-02: 23 of 148 tests failed with TemplateNotFound
        for a template nobody wrote; the next run shipped a home page that crashed on the old call form."""
        if isinstance(code, dict):
            files = dict(code)
        else:
            root = Path(code)
            files = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                     for p in root.rglob("*") if p.is_file() and p.suffix in (".py", ".html")}
        templates = {f.split("/", 2)[2] for f in files if f.startswith(f"{self.package}/templates/")}
        out: list[tuple[str, int, str]] = []
        for rel, src in sorted(files.items()):
            if not (rel.startswith(f"{self.package}/") and rel.endswith(".py")):
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and \
                        re.fullmatch(rf"(\./)?{self.package}/(templates|static)/?", node.value):
                    out.append((rel, node.lineno, f"path {node.value!r} depends on the working directory — use "
                                                  "Path(__file__).parent"))
                if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                        "get_template", "TemplateResponse"):
                    names = [a.value for a in [*node.args, *(k.value for k in node.keywords if k.arg == "name")]
                             if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.endswith(".html")]
                    for n in names[:1]:
                        if n not in templates:
                            out.append((rel, node.lineno, f"template {n!r} does not exist in {self.package}/templates/"))
                    if getattr(node.func, "attr", "") == "TemplateResponse" and not any(
                            k.arg == "request" for k in node.keywords) and (
                            not node.args or isinstance(node.args[0], ast.Constant)):
                        # Starlette 1.x: the first argument is the request — the old (name, context) form crashes
                        out.append((rel, node.lineno, "old call form — Starlette needs "
                                                      "TemplateResponse(request, name, context)"))
        return [f"{f}:{line}: {msg}" for f, line, msg in sorted(set(out))]

    def modernise_template_calls(self, source: str) -> str:
        """`TemplateResponse("x.html", {"request": r, ...})` → `TemplateResponse(r, "x.html", {...})`: Starlette 1.x
        takes the request first. Only calls whose context is a dict literal with a "request" key are rewritten; the
        others are left to `asset_problems`. Live run 2026-12-02: repair rounds kept writing the old form."""
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return source
        lines = source.splitlines(keepends=True)
        starts = [0]
        for line in lines:
            starts.append(starts[-1] + len(line))
        edits = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "TemplateResponse"
                    and len(node.args) >= 2 and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str) and isinstance(node.args[1], ast.Dict)):
                continue
            ctx = node.args[1]
            at = next((i for i, k in enumerate(ctx.keys) if isinstance(k, ast.Constant) and k.value == "request"), None)
            if at is None:
                continue
            seg = lambda n: ast.get_source_segment(source, n)  # noqa: E731
            rest = ", ".join(f"{seg(k)}: {seg(v)}" if k is not None else f"**{seg(v)}"
                             for i, (k, v) in enumerate(zip(ctx.keys, ctx.values)) if i != at)
            args = [seg(ctx.values[at]), seg(node.args[0]), "{" + rest + "}", *(seg(a) for a in node.args[2:]),
                    *(f"{k.arg}={seg(k.value)}" if k.arg else f"**{seg(k.value)}" for k in node.keywords)]
            col = lambda line, byte: len(lines[line - 1].encode()[:byte].decode(errors="ignore"))  # noqa: E731
            begin = starts[node.lineno - 1] + col(node.lineno, node.col_offset)  # ast counts UTF-8 bytes
            end = starts[node.end_lineno - 1] + col(node.end_lineno, node.end_col_offset)
            edits.append((begin, end, f"{seg(node.func)}({', '.join(args)})"))
        for begin, end, text in sorted(edits, reverse=True):
            source = source[:begin] + text + source[end:]
        return source

    def check(self, root: Path) -> CheckResult:
        """Compile everything and import every module of the package in a clean subprocess (no API key)."""
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "SYSTEMROOT")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"  # the check must not leave __pycache__ in the generated code
        mods = sorted(p.relative_to(root).with_suffix("").as_posix().replace("/", ".")
                      for p in (Path(root) / self.package).rglob("*.py") if p.name != "__init__.py")
        script = "import importlib, sys\nfails = []\n" \
                 f"for m in {mods!r}:\n    try:\n        importlib.import_module(m)\n" \
                 "    except Exception as e:\n        fails.append(f'{m}: {type(e).__name__}: {e}')\n" \
                 "print('\\n'.join(fails)); sys.exit(1 if fails else 0)\n"
        r = subprocess.run([sys.executable, "-c", script], cwd=root, env=env, capture_output=True, text=True,
                           timeout=60)
        return CheckResult(r.returncode == 0, (r.stdout + r.stderr).strip())
