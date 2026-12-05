"""Web UI (ADR 0010). Every developer decision is a POST to /runs/{id}/resume; the activity feed and the
gate panel update over one SSE stream. The UI holds no state of its own — it renders the RunManager."""

# implements: ENV-01, ENV-02, ENV-03, ENV-04, ENV-05, ENV-12

import asyncio
import json
import re
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from pygments.lexers import TextLexer, get_lexer_for_filename
from pygments.token import STANDARD_TYPES
from pygments.util import ClassNotFound

from env.artefacts.model import KINDS
from env.artefacts.store import ArtefactStore
from env.llm import usage
from env.orchestrator.review import first_open
from env.orchestrator.runner import RunManager
from env.render import RenderError, diagrams, render, to_svg

HERE = Path(__file__).parent
def _tokens(n: int) -> str:
    return f"{n / 1_000_000:.2f}M" if n >= 1_000_000 else f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def cost_view(u: dict, price_in: float, price_out: float) -> dict:
    """`Ledger.run_usage` with a short label and a tooltip per phase, ticket and run (ADR 0021)."""
    def one(b: dict) -> dict:
        tokens = b["prompt_tokens"] + b["completion_tokens"]
        dollars = usage.usd(b["prompt_tokens"], b["completion_tokens"], price_in, price_out)
        replayed = f", {b['cached']} replayed from the cache (counted at what they cost when recorded)" \
            if b["cached"] else ""
        # a replayed call costs nothing now; it is counted at what it cost when recorded, and the label says so
        # (a replay-strict demo would otherwise show $0 everywhere)
        tag = "" if not b["cached"] else " · replayed" if b["cached"] == b["calls"] else " · partly replayed"
        money = f"${dollars:.4f}" if dollars < 0.01 else f"${dollars:.2f}"
        return {**b, "tokens": tokens, "usd": dollars, "label": f"{_tokens(tokens)} tok · {money}{tag}",
                "title": f"{b['calls']} LLM call(s){replayed}; {b['prompt_tokens']} input + "
                         f"{b['completion_tokens']} output tokens at ${price_in}/${price_out} per million"}
    return {"phases": {p: one(b) for p, b in u["phases"].items()},
            "tickets": {t: one(b) for t, b in u["tickets"].items()}, "total": one(u["total"])}


PHASES = [("P1", "Requirements"), ("P2", "Design"), ("P3", "Refinement"), ("P4", "Code"),
          ("P5", "Tests"), ("P6", "Deploy"), ("P7", "Maintenance")]


# What a ticket state means for the developer; `verified` stays the stored value (saved projects), but a passing
# regression test is a check, not a proof, so the UI never says "verified" (glossary: Check).
TICKET_STATE_LABELS = {"verified": "fixed · tests pass", "undone": "undone · change set reverted"}


def ticket_state(state: str) -> str:
    return TICKET_STATE_LABELS.get(state, state.replace("_", " "))


TRACE_ID = re.compile(r"(?<![\w-])([A-Z]{2,4}-\d{3,})(?![\w-])")


def tracelinks(line: str) -> Markup:
    """Escape a code line and turn design IDs in `# trace:` comments into links (handled by the C5 script)."""
    text = str(escape(line))
    if "trace:" not in line:
        return Markup(text)
    head, _, tail = text.partition("trace:")
    return Markup(head + "trace:" + TRACE_ID.sub(r'<a href="#\1" class="id">\1</a>', tail))


def highlight(path: str, text: str) -> list[Markup]:
    """Syntax-coloured lines (Pygments tokens → `<span class="t-…">`), split by line so line numbers and the
    `# trace:` links keep working; a token that spans lines (a docstring) is split, never left open."""
    try:
        lexer = get_lexer_for_filename(path, stripnl=False, stripall=False)
    except ClassNotFound:
        lexer = TextLexer(stripnl=False)
    lines, cur = [], []
    for ttype, value in lexer.get_tokens(text):
        css = STANDARD_TYPES.get(ttype) or STANDARD_TYPES.get(ttype.parent, "")
        for k, part in enumerate(value.split("\n")):
            if k:
                lines.append("".join(cur))
                cur = []
            if part:
                cur.append(f'<span class="t-{css}">{escape(part)}</span>' if css else str(escape(part)))
    if cur:
        lines.append("".join(cur))
    if lines and lines[-1] == "" and text.endswith("\n"):
        lines.pop()
    out = []
    for line in lines:
        head, sep, tail = line.partition("trace:")
        out.append(Markup(head + sep + TRACE_ID.sub(r'<a href="#\1" class="id">\1</a>', tail) if sep else line))
    return out


def create_app(manager: RunManager) -> FastAPI:
    app = FastAPI(title="AI-assisted SE environment")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["tracelinks"] = tracelinks
    templates.env.filters["ticket_state"] = ticket_state

    def _app_context(view) -> dict:
        """What "Try the app" needs: the app's state and how to start it by hand from ANY folder — an absolute
        path (`--home` may be relative) and python3 (macOS has no `python`; Number Guess run)."""
        entry = (view.values.get("deploy_summary") or {}).get("entry") or {}
        root = Path(view.values["project_root"]).resolve()
        run = entry.get("run") or "python -m app.main"
        command = "python3" + run[len("python"):] if run.split(" ", 1)[0] == "python" else run
        return {"app": manager.app_status(view.run_id), "entry": entry, "project_abs": str(root),
                "code_abs": str(root / "03-code"), "command": command}

    def run_or_404(run_id: str):
        if not manager.exists(run_id):
            raise HTTPException(404, "unknown run")
        return manager.view(run_id)

    def budget() -> dict:
        cfg = manager.llm.config
        return {"model": cfg.model, "mode": cfg.mode, "tokens_today": manager.llm.ledger.tokens_today(),
                "limit": cfg.daily_token_limit}

    def run_cost(run_id: str) -> dict:
        cfg = manager.llm.config
        return cost_view(manager.llm.ledger.run_usage(run_id), cfg.price_in, cfg.price_out)

    def panel_context(view, focus: str | None = None) -> dict:
        ctx = {"view": view, "gate": view.gate or {}, "cost": run_cost(view.run_id)}
        items = ctx["gate"].get("items") or []
        keys = {i["key"] for i in items}
        ctx["focus"] = focus if focus in keys else first_open(items)  # the item shown (ADR 0014)
        root = view.values.get("project_root")
        if root and (ctx["gate"].get("gate") in ("P2", "P4") or view.values.get("design_commit")):
            model = ArtefactStore(root).load()
            ctx["diagrams"] = diagrams(model)
            ctx["sources"] = {i["key"]: render(i["key"], model) for i in items if ctx["gate"].get("gate") == "P2"}
        if root and ctx["gate"].get("gate") == "P7":  # what a ticket can be about: elements, diagrams, files
            code_root = Path(root) / "03-code"
            ctx["ticket_files"] = sorted(p.relative_to(code_root).as_posix() for p in code_root.rglob("*.py")
                                         if "__pycache__" not in p.parts) if code_root.exists() else []
        if root and ctx["gate"].get("gate") in ("P4", "P5"):
            base = Path(root) / ("03-code" if ctx["gate"]["gate"] == "P4" else "04-tests")
            ctx["file_sources"] = {i["key"]: (base / i["key"]).read_text(encoding="utf-8", errors="replace")
                                   for i in items if (base / i["key"]).is_file()}
        if root and (ctx["gate"].get("gate") == "P4" or view.values.get("code_commit")):
            code_root = Path(root) / "03-code"
            ctx["code_files"] = sorted(p.relative_to(code_root).as_posix() for p in code_root.rglob("*")
                                       if p.is_file() and "__pycache__" not in p.parts) if code_root.exists() else []
        if root and (ctx["gate"].get("gate") == "P5" or view.values.get("test_commit")):
            test_root = Path(root) / "04-tests"
            ctx["test_files"] = [(p.relative_to(test_root).as_posix(), p.read_text(encoding="utf-8"))
                                 for p in sorted(test_root.glob("*.py"))] if test_root.exists() else []
            if view.values.get("test_commit"):
                code_root = Path(root) / "03-code"
                ctx["code_files"] = sorted(p.relative_to(code_root).as_posix() for p in code_root.rglob("*")
                                           if p.is_file() and "__pycache__" not in p.parts) if code_root.exists() else []
        if view.values.get("deploy_summary"):
            ctx.update(_app_context(view))
        if view.status == "done" and view.values.get("outcome") == "approved":
            model = ArtefactStore(view.values["project_root"]).load()
            ctx["approved"] = [r for r in model.requirements.values()]
            ctx["clarifications"] = model.clarifications
        return ctx

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return templates.TemplateResponse(request, "index.html", {"runs": manager.list_runs(), "budget": budget()})

    @app.post("/runs")
    def create_run(request: Request, name: str = Form(""), description: str = Form("")):
        if not description.strip():
            return templates.TemplateResponse(request, "index.html", {
                "runs": manager.list_runs(), "budget": budget(), "error": "Please describe the software you want.",
                "name": name}, status_code=400)
        run_id = manager.start(name.strip() or "Untitled project", description)
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run_page(request: Request, run_id: str):
        view = run_or_404(run_id)
        return templates.TemplateResponse(request, "run.html", {
            "view": view, "phases": PHASES, "current": view.values.get("phase", "P1"), "budget": budget(), "cost": run_cost(run_id),
            "description": view.values.get("description", "")})

    @app.get("/runs/{run_id}/panel", response_class=HTMLResponse)
    def panel(request: Request, run_id: str, focus: str | None = None):
        return templates.TemplateResponse(request, "_panel.html", panel_context(run_or_404(run_id), focus))

    @app.post("/runs/{run_id}/resume", response_class=HTMLResponse)
    async def resume(request: Request, run_id: str):
        view = run_or_404(run_id)
        form = await request.form()
        action = str(form.get("action", ""))
        if view.status != "waiting" or action not in (view.gate or {}).get("options", []):
            raise HTTPException(409, f"cannot '{action}' now (run is {view.status})")
        sent = request.query_params.get("checkpoint")
        if sent and sent != view.checkpoint:  # e.g. a double click: the first click already answered this gate
            raise HTTPException(409, "this gate was already answered — the panel shows the current one")
        message: dict = {"action": action}
        if action == "answer":
            n = len(view.gate.get("questions", []))
            message["answers"] = [str(form.get(f"answer_{i}", "")).strip() or None for i in range(n)]
        if action in ("revise", "change_item", "change_earlier", "open_ticket", "reject_ticket", "apply"):
            message["feedback"] = str(form.get("feedback", ""))
        if action == "apply":  # P3: the ticked critique findings (ADR 0020)
            message["items"] = [str(v) for v in form.getlist("finding")]
        if form.get("item"):  # a decision about one review item (ADR 0014)
            message["item"] = str(form.get("item"))
        if action in ("edit_item", "change_earlier", "open_ticket"):
            message["fields"] = {k: str(v) for k, v in form.items() if k not in ("action", "item", "feedback")}
        try:
            manager.resume(run_id, message)
        except RuntimeError as e:  # the run started working in between (two clicks at once)
            raise HTTPException(409, str(e)) from None
        return templates.TemplateResponse(request, "_panel.html", panel_context(manager.view(run_id)))

    @app.post("/runs/{run_id}/continue", response_class=HTMLResponse)
    def continue_run(request: Request, run_id: str):
        view = run_or_404(run_id)
        if view.status not in ("stopped", "error"):
            raise HTTPException(409, f"run is {view.status}")
        try:
            manager.continue_run(run_id)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        return templates.TemplateResponse(request, "_panel.html", panel_context(manager.view(run_id)))

    @app.post("/runs/{run_id}/app/{verb}", response_class=HTMLResponse)
    def app_control(request: Request, run_id: str, verb: str):
        """Start or stop the generated web app after P6, so the developer can open it."""
        view = run_or_404(run_id)
        error = None
        if verb == "start":
            try:
                manager.start_app(run_id)
            except (ValueError, RuntimeError, OSError) as e:
                error = str(e)
        elif verb == "stop":
            manager.stop_app(run_id)
        else:
            raise HTTPException(404, "unknown action")
        return templates.TemplateResponse(request, "_app_run.html", {
            "view": view, "rid": run_id, "error": error, **_app_context(view)})

    @app.get("/runs/{run_id}/diagram", response_class=HTMLResponse)
    def diagram(request: Request, run_id: str, key: str):
        """One diagram of the current model (the draft while a gate is open): SVG, or the PlantUML source."""
        view = run_or_404(run_id)
        model = ArtefactStore(view.values["project_root"]).load()
        try:
            puml = render(key, model)
        except ValueError:
            raise HTTPException(404, f"no diagram {key}")
        try:
            svg, error = to_svg(puml), None
        except RenderError as e:
            svg, error = None, str(e)
        return templates.TemplateResponse(request, "_diagram.html", {"key": key, "svg": svg, "puml": puml,
                                                                       "error": error, "rid": run_id})

    @app.get("/runs/{run_id}/code", response_class=HTMLResponse)
    def code_file(request: Request, run_id: str, path: str, area: str = "code"):
        """One generated file, with every `# trace: ID` turned into a link back into the design (C5).
        `area=tests` shows a generated test module instead of the code."""
        view = run_or_404(run_id)
        code_root = (Path(view.values["project_root"]) / ("04-tests" if area == "tests" else "03-code")).resolve()
        file = (code_root / path).resolve()
        if code_root not in file.parents or not file.is_file():
            raise HTTPException(404, "no such file")
        lines = highlight(path, file.read_text(encoding="utf-8", errors="replace"))
        return templates.TemplateResponse(request, "_code.html", {"path": path, "lines": lines, "rid": run_id})

    @app.get("/runs/{run_id}/element/{eid}", response_class=HTMLResponse)
    def element(request: Request, run_id: str, eid: str):
        """C5 navigation: what an element is and what it is traced to, up (towards requirements) and down."""
        view = run_or_404(run_id)
        model = ArtefactStore(view.values["project_root"]).load()
        found, owner = None, None
        for kind, (coll, _) in KINDS.items():
            for oid, el in getattr(model, coll).items():
                if oid == eid:
                    found, owner = (kind, el), None
                for nested in ("attributes", "operations", "states", "transitions", "messages", "acceptance"):
                    for item in getattr(el, nested, []) or []:
                        if getattr(item, "id", None) == eid:
                            found, owner = (nested[:-1].replace("acceptance", "acceptance criterion"), item), (oid, el)
        if not found:
            raise HTTPException(404, f"unknown element {eid}")
        up = [(t.target, t.type) for t in model.traces if t.source == eid]
        down = [(t.source, t.type) for t in model.traces if t.target == eid]
        if owner:
            up.append((owner[0], "part of"))
        names = {}
        for coll, _ in KINDS.values():
            for oid, el in getattr(model, coll).items():
                names[oid] = el.name
                for nested in ("attributes", "operations"):
                    for item in getattr(el, nested, []) or []:
                        if hasattr(item, "id"):  # domain concepts have plain-text attributes
                            names[item.id] = f"{el.name}.{item.name}"
        return templates.TemplateResponse(request, "_element.html", {
            "eid": eid, "kind": found[0], "el": found[1], "up": up, "down": down, "names": names, "rid": run_id})

    @app.get("/runs/{run_id}/stream")
    async def stream(request: Request, run_id: str, once: int = 0):
        run_or_404(run_id)
        event_tpl = templates.get_template("_event.html")

        def sse(event: str, data: str) -> str:
            return f"event: {event}\ndata: {data.replace(chr(10), ' ')}\n\n"

        async def gen():
            sent, last = 0, None
            while True:
                for e in manager.events(run_id, since=sent):
                    sent += 1
                    yield sse("activity", event_tpl.render(e=e))
                v = manager.view(run_id)
                signature = json.dumps([v.status, v.gate, v.error], sort_keys=True, default=str)
                if signature != last:
                    last = signature
                    yield sse("panel", v.status)
                if once or await request.is_disconnected():
                    return
                await asyncio.sleep(0.4)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    return app
