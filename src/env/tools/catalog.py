"""The eleven env-tools (ADR 0018). Each returns short plain text that cites stable IDs; none writes anything.

Errors (unknown ID, bad arguments, a missing report) come back as text, so the model can correct itself and the
tool loop never crashes on a tool.
"""

# implements: NFR-01, NFR-02, ENV-06, ENV-62, ENV-63

import json
import re
import subprocess
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from env.adapters.base import CodeStructure
from env.adapters.python import PythonAdapter
from env.artefacts.ids import is_id
from env.artefacts.model import FIELD_PREFIX, KINDS, ProjectModel
from env.artefacts.store import ArtefactStore

CODE_DIR, TEST_DIR = "03-code", "04-tests"
CLIP = 3000  # characters per tool result: enough to judge, small enough to keep the loop cheap
LINE = re.compile(r"^(?P<path>[\w./-]+\.py):(?P<line>\d+)$")


@dataclass
class ToolContext:
    """What the tools may read: one project folder, plus run output the orchestrator holds in its state."""
    project_root: Path
    run_output: dict[str, str] = field(default_factory=dict)  # "p6" | "tests" -> last output

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root)

    @cached_property
    def model(self) -> ProjectModel:
        return ArtefactStore(self.project_root).load()

    @cached_property
    def code(self) -> CodeStructure:
        root = self.project_root / CODE_DIR
        return PythonAdapter().extract_structure(root) if root.exists() else CodeStructure()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    handler: Callable[[ToolContext, BaseModel], str]
    writes: bool = False  # changes the project: earlier answers of the same call may be stale now (ADR 0028)
    clip: int = CLIP

    def openai(self) -> dict:
        """The tool as the chat completions API expects it."""
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": schema}}

    def run(self, ctx: ToolContext, args: dict) -> str:
        try:
            parsed = self.args.model_validate(args)
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'arguments'}: {x['msg']}" for x in e.errors()[:5])
            return f"invalid arguments for {self.name}: {problems}"
        try:
            out = self.handler(ctx, parsed)
        except Exception as e:  # a tool must never break the agent's loop; the model sees what went wrong
            return f"{self.name} failed: {type(e).__name__}: {e}"[:500]
        return out if len(out) <= self.clip else out[:self.clip] + f"\n… (cut at {self.clip} characters)"


# ---------------------------------------------------------------- helpers over the model
def _collections(model: ProjectModel) -> dict[str, tuple[str, dict]]:
    """ID -> (kind, element as JSON) for every top-level element."""
    data = model.model_dump(mode="json")
    return {eid: (kind, el) for kind, (coll, _) in KINDS.items() for eid, el in data[coll].items()}


def _owners(model: ProjectModel) -> dict[str, str]:
    from env.consistency.impact import owners
    return owners(model)


def _refs(value, found: set[str]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k not in ("id", "marks"):
                _refs(v, found)
    elif isinstance(value, list):
        for v in value:
            _refs(v, found)
    elif is_id(value):
        found.add(value)


def _uses(model: ProjectModel, eid: str) -> set[str]:
    """What `eid` refers to: IDs in its fields plus outgoing trace links (the 'why' direction)."""
    own, elements = _owners(model), _collections(model)
    top = own.get(eid, eid)
    found: set[str] = set()
    if top in elements:
        _refs(elements[top][1], found)
    found |= {t.target for t in model.traces if own.get(t.source, t.source) == top}
    members = {i for i, o in own.items() if o == top}
    return {own.get(f, f) for f in found - members - {top}}


def _label(model: ProjectModel, eid: str) -> str:
    elements = _collections(model)
    return f"{eid} {elements[eid][1].get('name', '')!r}" if eid in elements else eid


def _brief(el: dict) -> str:
    """One element without the bookkeeping fields, nested items as `ID name`."""
    skip = {"id", "name", "status", "provenance", "marks"}
    parts = []
    for k, v in el.items():
        if k in skip or v in (None, "", [], {}):
            continue
        if k in FIELD_PREFIX and isinstance(v, list):
            v = [f"{i.get('id')} {i.get('name') or i.get('text') or ''}".strip() for i in v if isinstance(i, dict)]
        parts.append(f"{k}: {json.dumps(v, ensure_ascii=False)[:400]}")
    return "\n".join(parts)


# ---------------------------------------------------------------- the tools
class IdArg(BaseModel):
    id: str = Field(description="A stable ID such as REQ-001, UC-002, CLS-003, OP-004, TST-005 or CR-001")


def read_element(ctx: ToolContext, a: IdArg) -> str:
    model, own = ctx.model, _owners(ctx.model)
    elements = _collections(model)
    top = own.get(a.id)
    if top is None:
        return f"no element {a.id} in this project (use search_model to find IDs)"
    kind, el = elements[top]
    head = f"{top} ({kind}) {el.get('name', '')!r} — status: {el.get('status', '?')}"
    if top != a.id:
        item = next((i for f in FIELD_PREFIX for i in el.get(f) or [] if isinstance(i, dict) and i.get("id") == a.id), {})
        head = f"{a.id} is part of {head}\n{a.id}: {json.dumps(item, ensure_ascii=False)[:600]}"
    from env.consistency.impact import dependents
    deps = sorted(dependents(model).get(a.id, set()) | dependents(model).get(top, set()))
    marks = [f"{cid} ({t.marks[x]})" for cid, t in model.changes.items() for x in (a.id, top) if x in t.marks]
    return "\n".join([head, _brief(el),
                      "it depends on: " + (", ".join(sorted(_uses(model, top))) or "nothing"),
                      "depends on it: " + (", ".join(deps) or "nothing"),
                      "marked by tickets: " + (", ".join(marks) or "none")])


class ViewArg(BaseModel):
    view: Literal["use_cases", "domain", "classes", "sequences", "states", "deployment"] | str = Field(
        description="use_cases | domain | classes | sequences | states | deployment")


def read_view(ctx: ToolContext, a: ViewArg) -> str:
    from env.agents.design import VIEW_KINDS
    if a.view not in VIEW_KINDS:
        return f"unknown view {a.view!r}; one of: {', '.join(VIEW_KINDS)}"
    data, lines = ctx.model.model_dump(mode="json"), []
    for kind in VIEW_KINDS[a.view]:
        for eid, el in data[KINDS[kind][0]].items():
            lines.append(f"{eid} {el.get('name', '')!r} [{el.get('status', '?')}]\n  " + _brief(el).replace("\n", "\n  "))
    return f"view {a.view}: {len(lines)} element(s)\n" + ("\n".join(lines) or "(empty — not designed yet)")


class SearchArg(BaseModel):
    text: str = Field(description="Words to look for in names and descriptions, e.g. 'booking cancel'")
    kinds: list[str] = Field(default_factory=list, description="Optional ID prefixes to keep, e.g. ['REQ', 'CLS']")


def search_model(ctx: ToolContext, a: SearchArg) -> str:
    words = [w for w in re.findall(r"\w+", a.text.lower()) if len(w) > 1]
    if not words:
        return "give at least one word to search for"
    hits = []
    for eid, (kind, el) in _collections(ctx.model).items():
        if a.kinds and eid.split("-")[0] not in a.kinds:
            continue
        blob, name = json.dumps(el, ensure_ascii=False).lower(), str(el.get("name", "")).lower()
        if all(w in blob for w in words):
            hits.append((sum(w in name for w in words), eid, kind, el.get("name", "")))
    hits.sort(key=lambda h: (-h[0], h[1]))
    if not hits:
        return f"nothing matches {a.text!r}"
    return "\n".join(f"{eid} ({kind}) {name!r}" for _, eid, kind, name in hits[:15]) + (
        f"\n… {len(hits) - 15} more" if len(hits) > 15 else "")


class TraceArg(BaseModel):
    id: str = Field(description="The ID to start from")
    direction: Literal["why", "affects"] = Field(
        description="why = up to the requirements, answers and tickets it comes from; affects = everything downstream")


def query_trace(ctx: ToolContext, a: TraceArg) -> str:
    model, own = ctx.model, _owners(ctx.model)
    if a.id not in own:
        return f"no element {a.id} in this project"
    if a.direction == "affects":
        from env.consistency.impact import impact_closure
        imp = impact_closure(model, {a.id}, ctx.code)
        lines = [f"{a.id} affects: {imp.summary()}"]
        lines += [f"- {_label(model, e)}: {why}" for e, why in list(imp.elements.items())[:25]]
        lines += [f"- file {p}: {why}" for p, why in list(imp.code_files.items())[:10]]
        lines += [f"- tests of {r}: {why}" for r, why in list(imp.test_modules.items())[:10]]
        return "\n".join(lines)
    seen, level, lines = {own[a.id]}, {own[a.id]}, [f"why {a.id} exists:"]
    for depth in range(1, 6):  # upwards until requirements / clarifications / tickets, at most 5 steps
        nxt = set().union(*(_uses(model, e) for e in level)) - seen
        if not nxt:
            break
        lines.append(f"{'  ' * depth}← " + ", ".join(_label(model, e) for e in sorted(nxt)))
        seen |= nxt
        level = nxt
    return "\n".join(lines) if len(lines) > 1 else f"{a.id} refers to nothing (a root: requirement, answer or ticket)"


class IdsArg(BaseModel):
    ids: list[str] = Field(description="The IDs a change would touch")


def what_if(ctx: ToolContext, a: IdsArg) -> str:
    from env.consistency.impact import impact_closure
    own = _owners(ctx.model)
    known, unknown = [i for i in a.ids if i in own], [i for i in a.ids if i not in own]
    if not known:
        return "none of these IDs exist: " + ", ".join(unknown)
    imp = impact_closure(ctx.model, set(known), ctx.code)
    out = [f"changing {', '.join(known)}: {imp.summary()} (nothing was changed — this is a preview)"]
    out.append("elements: " + (", ".join(list(imp.elements)[:30]) or "none"))
    out.append("code files: " + (", ".join(imp.code_files) or "none"))
    out.append("test modules (by requirement): " + (", ".join(imp.test_modules) or "none"))
    if unknown:
        out.append("unknown IDs ignored: " + ", ".join(unknown))
    return "\n".join(out)


class RefArg(BaseModel):
    ref: str = Field(description="A design ID (CLS-002, OP-004), a file 'app/booking.py', a code location "
                                 "'app/booking.py:42', or a symbol name")


def _source(ctx: ToolContext, sym, limit: int = 40) -> str:
    lines = (ctx.project_root / CODE_DIR / sym.file).read_text(encoding="utf-8", errors="replace").splitlines()
    body = lines[sym.line - 1:min(sym.end_line, sym.line - 1 + limit)]
    more = "\n    …" if sym.end_line - sym.line + 1 > limit else ""
    return f"{sym.kind} {sym.qualname} in {sym.file}:{sym.line}-{sym.end_line}\n" + "\n".join(body) + more


def locate_symbol(ctx: ToolContext, a: RefArg) -> str:
    code, own = ctx.code, _owners(ctx.model)
    if is_id(a.ref):
        members = {i for i, o in own.items() if o == own.get(a.ref)} if a.ref == own.get(a.ref) else {a.ref}
        syms = [s for s in code.symbols if s.trace_id in members | {a.ref}]
        syms = [s for s in syms if s.kind == "class"] or syms  # a class: its source once, methods inside it
        if not syms:
            return f"no code carries `# trace: {a.ref}` (not generated yet, or drift — see run_checks)"
        return "\n\n".join(_source(ctx, s) for s in syms[:3])
    if a.ref.strip().endswith(".py") and ":" not in a.ref:  # a whole file: what is in it, with design IDs
        syms = [s for s in code.symbols if s.file == a.ref.strip()]
        if not syms:
            return f"no file {a.ref!r} in the generated code"
        return f"{a.ref}:\n" + "\n".join(f"- {s.kind} {s.qualname} (lines {s.line}-{s.end_line}) → "
                                         f"{s.trace_id or '(no trace)'}" for s in syms)
    m = LINE.match(a.ref.strip())
    if m:
        around = [s for s in code.symbols if s.file == m["path"] and s.line <= int(m["line"]) <= s.end_line]
        if not around:
            return f"{a.ref} is outside every class and function of the generated code"
        sym = min(around, key=lambda s: s.end_line - s.line)
        owner = sym.trace_id or next((s.trace_id for s in around if s.trace_id), None)
        why = "" if not owner else "\n" + query_trace(ctx, TraceArg(id=owner, direction="why"))
        # with its code: a location alone left the FailureAnalyst guessing (live run 2026-12-03)
        return f"{a.ref} is in {sym.kind} {sym.qualname} → design element {owner or '(no trace)'}{why}\n\n" + \
            _source(ctx, sym)
    hits = [s for s in code.symbols if s.qualname == a.ref or s.qualname.endswith("." + a.ref)]
    if not hits:
        return f"no symbol {a.ref!r} in the generated code"
    return "\n\n".join(f"→ {s.trace_id or '(no trace)'}\n" + _source(ctx, s) for s in hits[:3]) + (
        f"\n\n({len(hits) - 3} more)" if len(hits) > 3 else "")


class ChecksArg(BaseModel):
    scope: Literal["all", "design", "code"] = Field(default="all", description="all | design | code")


def run_checks(ctx: ToolContext, a: ChecksArg) -> str:
    from env.agents.design import VIEW_KINDS
    from env.consistency.drift import detect_drift
    from env.consistency.rules import accepted_keys, check
    model, out = ctx.model, []
    if a.scope in ("all", "design"):
        data = model.model_dump(mode="json")
        generated = [v for v, kinds in VIEW_KINDS.items() if any(data[KINDS[k][0]] for k in kinds)]
        findings = check(model, generated, accepted_keys(model))
        out.append(f"consistency pass ({', '.join(generated) or 'no views yet'}): {len(findings)} open finding(s)")
        out += [f"- {f.rule} {'+'.join(f.ids)}: {f.message}" for f in findings[:20]]
    if a.scope in ("all", "code"):
        if not (ctx.project_root / CODE_DIR).exists():
            out.append("drift: no code generated yet")
        else:
            drift = detect_drift(model, ctx.code)
            out.append(f"drift design ↔ code: {len(drift)} finding(s)")
            out += [f"- {d.kind} {d.design_id or ''} {d.code or ''}: {d.message}".replace("  ", " ") for d in drift[:20]]
    return "\n".join(out)


class ReqArg(BaseModel):
    requirement: str = Field(description="A requirement ID, e.g. REQ-002")


def test_results(ctx: ToolContext, a: ReqArg) -> str:
    from env.testing.runner import _parse_junit
    model = ctx.model
    if a.requirement not in model.requirements:
        return f"no requirement {a.requirement}"
    tests = {tid: t for tid, t in model.tests.items() if a.requirement in t.verifies}
    if not tests:
        return f"{a.requirement} has no test yet"
    cases = {c.tst: c for c in _parse_junit(ctx.project_root / ".env-run" / "junit.xml") if c.tst}
    lines = [f"tests of {a.requirement} (last run):"]
    for tid, t in tests.items():
        c = cases.get(tid)
        lines.append(f"- {tid} {t.name!r} [{t.level}]: {c.outcome if c else 'not in the last run'}"
                     + (f"\n    {c.message[:400]}" if c and c.message else ""))
    return "\n".join(lines)


class OutputArg(BaseModel):
    which: Literal["p6", "tests"] = Field(description="p6 = the last deployment run check; tests = the last test run")


def run_output(ctx: ToolContext, a: OutputArg) -> str:
    text = ctx.run_output.get(a.which, "")
    if not text and a.which == "tests":
        from env.testing.runner import _parse_junit
        cases = _parse_junit(ctx.project_root / ".env-run" / "junit.xml")
        if cases:
            bad = [c for c in cases if c.outcome in ("failed", "error")]
            text = f"{len(cases) - len(bad)} passed, {len(bad)} failed or errored\n" + "\n".join(
                f"{c.tst or c.name}: {c.outcome}\n{c.message[:600]}" for c in bad[:5])
    if not text:
        return f"no output recorded for {a.which} yet"
    return text if len(text) <= CLIP - 100 else "… (earlier output cut)\n" + text[-(CLIP - 100):]  # the end holds the error


def history(ctx: ToolContext, a: IdArg) -> str:
    own = _owners(ctx.model)
    top = own.get(a.id, a.id)
    try:
        log = subprocess.run(["git", "-C", str(ctx.project_root), "log", "--date=short", "--format=%x1e%h %ad %s%n%b"],
                             capture_output=True, text=True, check=True, timeout=10).stdout
    except (subprocess.SubprocessError, OSError):
        return "no history: the project has no git log"
    hits = []
    for entry in filter(None, (e.strip() for e in log.split("\x1e"))):
        head, _, body = entry.partition("\n")
        elements = next((l.split(":", 1)[1] for l in body.splitlines() if l.startswith("Elements:")), "")
        if re.search(rf"(?<![\w-])({re.escape(a.id)}|{re.escape(top)})(?![\w-])", elements + " " + head):
            gate = next((l for l in body.splitlines() if l.startswith("Gate:")), "")
            hits.append(f"- {head} {('(' + gate + ')') if gate else ''}".rstrip())
    if not hits:
        return f"no approved gate touched {a.id} yet"
    return f"{a.id}: approved in {len(hits)} gate commit(s), newest first\n" + "\n".join(hits[:10])


class TicketsArg(BaseModel):
    state: Literal["open", "closed", "all"] = Field(default="all", description="open | closed | all")


def tickets(ctx: ToolContext, a: TicketsArg) -> str:
    from env.orchestrator.tickets import OPEN_STATES
    rows = []
    for cid, t in ctx.model.changes.items():
        is_open = t.state in OPEN_STATES
        if a.state == "all" or (a.state == "open") == is_open:
            marks = ", ".join(f"{k} {v}" for k, v in list(t.marks.items())[:12])
            rows.append(f"- {cid} [{t.kind}, {t.state}] {t.text[:160]!r}" + (f"\n    marks: {marks}" if marks else ""))
    return "\n".join(rows) if rows else "no tickets" + ("" if a.state == "all" else f" ({a.state})")


class NoArgs(BaseModel):
    pass


TOOLS: dict[str, ToolSpec] = {s.name: s for s in [
    ToolSpec("read_element", "One element by ID: its fields, status, what it depends on, what depends on it, which "
             "ticket marks it.", IdArg, read_element),
    ToolSpec("read_view", "Every element of one design view with IDs, status and members.", ViewArg, read_view),
    ToolSpec("search_model", "Find IDs by words in names and descriptions (all words must match).", SearchArg,
             search_model),
    ToolSpec("query_trace", "Follow the trace graph from one ID: 'why' goes up to what it comes from, 'affects' "
             "lists everything downstream.", TraceArg, query_trace),
    ToolSpec("what_if", "Preview the full impact of changing some IDs (elements, code files, tests) without changing "
             "anything.", IdsArg, what_if),
    ToolSpec("locate_symbol", "Design ID → the code that carries its `# trace:` (with source), or code location / "
             "symbol name → its design element and why it exists.", RefArg, locate_symbol),
    ToolSpec("run_checks", "Open findings of the consistency pass and of the design ↔ code drift check.", ChecksArg,
             run_checks),
    ToolSpec("test_results", "The tests of one requirement and their outcome in the last test run.", ReqArg,
             test_results),
    ToolSpec("run_output", "The end of the last output of the deployment run check or the test run.", OutputArg,
             run_output),
    ToolSpec("history", "The approved gate commits that touched an element, newest first.", IdArg, history),
    ToolSpec("tickets", "Maintenance tickets with their state and what they marked.", TicketsArg, tickets),
]}
