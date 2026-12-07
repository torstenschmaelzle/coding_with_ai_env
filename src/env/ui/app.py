"""Web UI (ADR 0010). Every developer decision is a POST to /runs/{id}/resume; the activity feed and the
gate panel update over one SSE stream. The UI holds no state of its own — it renders the RunManager."""

# implements: ENV-01, ENV-02, ENV-03, ENV-04, ENV-05, ENV-06, ENV-12

import asyncio
import json
import re
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from pygments.lexers import TextLexer, get_lexer_for_filename
from pygments.token import STANDARD_TYPES
from pygments.util import ClassNotFound

from env.artefacts.model import KINDS
from env.artefacts.store import ArtefactStore
from env.llm import usage
from env.llm.config import DEFAULT_MODEL
from env.llm.providers import offered
from env.orchestrator import tickets
from env.orchestrator.review import first_open
from env.orchestrator.runner import RunManager
from env.render import RenderError, diagrams, render, to_svg

HERE = Path(__file__).parent
def _tokens(n: int) -> str:
    return f"{n / 1_000_000:.2f}M" if n >= 1_000_000 else f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def cost_view(u: dict, price_in: float | None = None, price_out: float | None = None) -> dict:
    """`Ledger.run_usage` with a short label and a tooltip per phase, ticket and run (ADR 0021). Buckets priced
    per model by the ledger (`usd`, ADR 0024) keep that; otherwise one price applies."""
    def one(b: dict) -> dict:
        tokens = b["prompt_tokens"] + b["completion_tokens"]
        dollars = b["usd"] if "usd" in b else usage.usd(b["prompt_tokens"], b["completion_tokens"], price_in or 0,
                                                       price_out or 0)
        priced = f"with {', '.join(b['models'])}" if b.get("models") and "usd" in b else \
            f"at ${price_in}/${price_out} per million"
        replayed = f", {b['cached']} replayed from the cache (counted at what they cost when recorded)" \
            if b["cached"] else ""
        # a replayed call costs nothing now; it is counted at what it cost when recorded, and the label says so
        # (a replay-strict demo would otherwise show $0 everywhere)
        tag = "" if not b["cached"] else " · replayed" if b["cached"] == b["calls"] else " · partly replayed"
        money = f"${dollars:.4f}" if dollars < 0.01 else f"${dollars:.2f}"
        return {**b, "tokens": tokens, "usd": dollars, "label": f"{_tokens(tokens)} tok · {money}{tag}",
                "title": f"{b['calls']} LLM call(s){replayed}; {b['prompt_tokens']} input + "
                         f"{b['completion_tokens']} output tokens {priced}"}
    return {"phases": {p: one(b) for p, b in u["phases"].items()},
            "tickets": {t: one(b) for t, b in u["tickets"].items()}, "total": one(u["total"])}


PHASES = [("P1", "Requirements"), ("P2", "Design"), ("P3", "Refinement"), ("P4", "Code"),
          ("P5", "Tests"), ("P6", "Deploy"), ("P7", "Maintenance")]

# The run-state value each phase's commit leaves behind: a phase that has one is done, even when a ticket later
# sends the run back to an earlier phase (P7, ADR 0016) — its artefacts can still be looked at.
PHASE_DONE = {"P1": "commit", "P2": "design_commit", "P3": "p3_done", "P4": "code_commit", "P5": "test_commit",
              "P6": "deploy_commit"}


def p3_outcomes(findings: list[dict], model, rnd: int) -> list[dict]:
    """Each P3 finding with what became of it: the ticket that applied it (its history says "P3 round N: findings
    F1, F3"), or left as it was. Run 13 listed eight applied findings as if they were still open."""
    applied: dict[str, str] = {}
    # newest ticket first: finding numbers restart per P3 pass and the rounds shown are the latest pass (room
    # booking film: CR-003's own findings were shown as "applied in CR-001")
    for t in reversed(list(model.changes.values())):
        for h in t.history:
            m = re.match(r"P3 round (\d+): findings (.+)", h.note or "")
            if m and int(m.group(1)) == (rnd or 1):
                for key in re.findall(r"F\d+", m.group(2)):
                    applied.setdefault(key, t.id)
        if applied:
            break  # only the newest ticket's pass: an older pass's F3 is a different finding
    return [{**f, "applied": applied.get(f["key"])} for f in findings]


def phase_nav(view) -> list[dict]:
    """The phase sidebar: per phase whether it is the current one, done, and whether its artefacts can be browsed.
    A run that finished with a deployment and has no P7 gate open has no current phase."""
    values = view.values
    current = values.get("phase") or "P1"
    finished = view.status == "done" and bool(values.get("deploy_commit"))
    out = []
    for code, label in PHASES:
        is_current = code == current and not (finished and code != "P7")
        done = bool((finished and code != "P7") or code < current or values.get(PHASE_DONE.get(code, "")))
        # P3 is done only when its critique ran and was approved: a run that went past it without (no critic, or
        # the first-design ticket bug of 2026-12-05) says "skipped" instead of a green tick
        skipped = code == "P3" and done and not values.get("p3_done")
        done = done and not skipped
        out.append({"code": code, "label": label, "current": is_current, "done": done and not is_current,
                    "skipped": skipped and not is_current,
                    "browsable": is_current or done or skipped or (code == "P7" and bool(values.get("deploy_commit")))})
    return out


def _files(root: Path, pattern: str = "*") -> list[str]:
    """Generated files under `root` as relative POSIX paths, without bytecode caches."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob(pattern)
                  if p.is_file() and "__pycache__" not in p.parts) if root.exists() else []


def _test_files(root: Path) -> list[tuple[str, str]]:
    return [(p.relative_to(root).as_posix(), p.read_text(encoding="utf-8"))
            for p in sorted(root.glob("*.py"))] if root.exists() else []


def domid(key: str) -> str:
    """A review item key (`app/main.py`, `sequence:SEQ-001`) as an HTML id that is also a valid CSS selector —
    htmx finds a button's `form="…"` with `#id`."""
    return "i-" + re.sub(r"[^A-Za-z0-9_-]", "_", key)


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


PHASE_LABELS = dict(PHASES)


# What the system is doing, as short steps for the flow strip: (title, who / how). The agents' own names stay
# visible, and the steps the SYSTEM takes (traces, checks) are shown as steps of their own.
FLOW_AGENTS = {"RequirementsAgent": ("Requirements", "RequirementsAgent"), "DesignAgent": ("Design", "DesignAgent"),
               "DesignCritic": ("Design review", "DesignCritic"), "CodeAgent": ("Code", "CodeAgent"),
               "TestAgent": ("Tests", "TestAgent"), "RepairAgent": ("Repair", "RepairAgent"),
               "ChangeAnalyst": ("Triage", "ChangeAnalyst")}
FLOW_KINDS = {"impact": ("Impact via traces", "REQ → design → code → tests"), "trace": ("Traces", "checked"),
              "check": ("Checks", "by the system"), "check_failed": ("Checks", "by the system"),
              "repair_round": ("Repair", "RepairAgent"), "deployed": ("Deployed", "all checks pass"),
              "ticket_opened": ("Ticket", "opened"), "change_request": ("Change", "asked by you"),
              "phase_approved": ("Approved", "by you"), "test_case": ("Tests run", "pytest")}


def flow_step(e: dict) -> tuple[str, str] | None:
    if e.get("level") == "error":
        return ("Stopped", e.get("agent") or "")
    if e.get("kind") in FLOW_KINDS:
        return FLOW_KINDS[e["kind"]]
    if e.get("agent") in FLOW_AGENTS:
        return FLOW_AGENTS[e["agent"]]
    msg = e.get("msg") or ""
    if e.get("agent") == "orchestrator" and msg[:1] in "✓✗":
        return FLOW_KINDS["check"]
    if e.get("agent") == "developer":
        return ("You", msg.split(":")[0][:26])
    return None


def flow_steps(events: list[dict], status: str, keep: int = 5) -> dict:
    """The last few steps of the run (consecutive repeats merged) and what is happening now: shown above the panel
    so a viewer sees HOW a change is handled, not only that "agents are working"."""
    steps: list[dict] = []
    for e in events:
        s = flow_step(e)
        if s is None:
            continue
        if steps and steps[-1]["title"] == s[0]:
            steps[-1].update(sub=s[1], phase=e.get("phase", ""))
            continue
        steps.append({"title": s[0], "sub": s[1], "phase": e.get("phase", ""), "err": s[0] == "Stopped"})
    now = next((e for e in reversed(events) if e.get("msg")), None)
    shown = steps[-keep:]
    if shown and status == "running" and not shown[-1]["err"]:
        shown[-1]["active"] = True
    first = ((now or {}).get("msg") or "").split("\n")[0]
    return {"steps": shown, "more": len(steps) > keep, "waiting": status == "waiting",
            "now": {"who": (now or {}).get("agent", ""), "msg": first if len(first) <= 140 else first[:137] + "…"}}


def ticket_story(events: list[dict], t: dict) -> list[dict]:
    """What happened for one ticket, as steps of consecutive events in one phase: agents and messages.

    Events stamped with the ticket (since 2026-12-05) or naming it belong to it. Older runs have no stamps: the
    events between the ticket's first "fixing" and its "closed" are used instead (one ticket is worked at a time)."""
    cid = t["id"]
    mine = [e for e in events if e.get("ticket") == cid or cid in (e.get("msg") or "")]
    if not any(e.get("ticket") for e in events):
        ts = {h["state"]: h["ts"] for h in t["history"]}
        start = ts.get("fixing") or ts.get("reproducing") or ts.get("reproduced")
        end = ts.get("closed") or ts.get("rejected") or "9999"
        if start:
            mine = [e for e in events if start <= e["ts"] <= end or cid in (e.get("msg") or "")]
    steps: list[dict] = []
    for e in mine:
        if e.get("kind") == "activity" and not e.get("tokens") and e.get("agent") == "orchestrator" and \
                e.get("level") == "info" and cid not in (e.get("msg") or "") and len(mine) > 40:
            continue  # long stories: plain orchestrator notes are left out, the agents' work stays
        p = e.get("phase") or ""
        if not steps or steps[-1]["phase"] != p:
            steps.append({"phase": p, "label": PHASE_LABELS.get(p, ""), "agents": [], "events": []})
        if e["agent"] not in steps[-1]["agents"]:
            steps[-1]["agents"].append(e["agent"])
        steps[-1]["events"].append(e)
    return steps


def create_app(manager: RunManager) -> FastAPI:
    app = FastAPI(title="TraceForge — AI-assisted software engineering")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["tracelinks"] = tracelinks
    templates.env.filters["ticket_state"] = ticket_state
    templates.env.filters["domid"] = domid
    templates.env.globals["ticket_story"] = lambda rid, t: ticket_story(manager.events(rid), t)
    # cache busting: a changed app.js / app.css gets a new URL, so a plain reload never runs an old script
    templates.env.globals["asset_v"] = lambda name: int((HERE / "static" / name).stat().st_mtime)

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
                "limit": cfg.daily_token_limit, "models": offered(cfg.keys, cfg.model)}

    def run_cost(run_id: str) -> dict:
        cfg = manager.llm.config
        # calls recorded before models were recorded (ADR 0024) were all made with the lab model
        return cost_view(manager.llm.ledger.run_usage(run_id, price=lambda m: cfg.price(m or DEFAULT_MODEL)))

    def panel_context(view, focus: str | None = None) -> dict:
        ctx = {"view": view, "gate": view.gate or {}, "cost": run_cost(view.run_id), "phase_nav": phase_nav(view)}
        items = ctx["gate"].get("items") or []
        keys = {i["key"] for i in items}
        ctx["focus"] = focus if focus in keys else first_open(items)  # the item shown (ADR 0014)
        root = view.values.get("project_root")
        if root and (ctx["gate"].get("gate") in ("P2", "P4") or view.values.get("design_commit")):
            model = ArtefactStore(root).load()
            ctx["diagrams"] = diagrams(model)
            ctx["sources"] = {i["key"]: render(i["key"], model) for i in items if ctx["gate"].get("gate") == "P2"}
        if root and ctx["gate"].get("gate") == "P7":  # what a ticket can be about: elements, diagrams, files
            ctx["ticket_files"] = _files(Path(root) / "03-code", "*.py")
        if root and ctx["gate"].get("gate") in ("P4", "P5"):
            base = Path(root) / ("03-code" if ctx["gate"]["gate"] == "P4" else "04-tests")
            # P5 also lists code files its repair changed (ADR 0026); their keys start with 03-code/
            path = lambda key: Path(root) / key if key.startswith("03-code/") else base / key  # noqa: E731
            ctx["file_sources"] = {i["key"]: path(i["key"]).read_text(encoding="utf-8", errors="replace")
                                   for i in items if path(i["key"]).is_file()}
        if root and (ctx["gate"].get("gate") in ("P4", "P5") or view.values.get("code_commit")):
            ctx["code_files"] = _files(Path(root) / "03-code")
        if root and (ctx["gate"].get("gate") == "P5" or view.values.get("test_commit")):
            ctx["test_files"] = _test_files(Path(root) / "04-tests")
        if view.values.get("deploy_summary"):
            ctx.update(_app_context(view))
        if view.status == "done" and view.values.get("outcome") == "approved":
            model = ArtefactStore(view.values["project_root"]).load()
            ctx["approved"] = [r for r in model.requirements.values()]
            ctx["clarifications"] = model.clarifications
        return ctx

    def browse_context(view, code: str) -> dict:
        """What one phase produced in this run, read-only (the phase sidebar): built from the project's files
        and the run state, never from the open gate — so it also works while an agent is working."""
        values, nav = view.values, phase_nav(view)
        live = next((p for p in nav if p["current"]), None)
        ctx = {"view": view, "code": code, "label": dict(PHASES)[code], "cost": run_cost(view.run_id),
               "live": live, "waiting": view.status == "waiting", "readonly": True, "uid": "-browse",
               "commit": values.get(PHASE_DONE.get(code, ""))}
        root = values.get("project_root")
        if not root:
            return ctx
        root = Path(root)
        if code in ("P1", "P2"):
            model = ArtefactStore(root).load()
            if code == "P1":
                ctx["requirements"] = list(model.requirements.values())
                ctx["terms"] = [("Business rules", [(i, b.name, b.condition) for i, b in model.rules.items()]),
                                ("Glossary", [(i, t.name, t.description) for i, t in model.glossary.items()])]
            else:
                ctx["diagrams"] = diagrams(model)
        elif code == "P3":
            model = ArtefactStore(root).load()
            rounds = manager.p3_rounds(view.run_id) or [(values.get("p3_round") or 0, values.get("p3_findings") or [])]
            ctx["p3_rounds"] = [(r, p3_outcomes(f, model, r)) for r, f in rounds]
        elif code == "P4":
            ctx["code_files"] = _files(root / "03-code")
        elif code == "P5":
            summary = values.get("test_summary") or {}
            ctx.update(rows=summary.get("rows") or [], counts=summary.get("counts") or {},
                       tests=summary.get("tests"), test_files=_test_files(root / "04-tests"))
        elif code == "P6":
            ctx["deploy"] = values.get("deploy_summary") or {}
        else:
            ctx["tickets"] = tickets.rows(ArtefactStore(root))
        return ctx

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return templates.TemplateResponse(request, "index.html", {"runs": manager.list_runs(), "budget": budget()})

    @app.post("/llm/model")
    def switch_model(request: Request, model: str = Form(...), back: str = Form("/")):
        """Switch the model for every following call (ADR 0024); only a model whose provider has a key."""
        if model not in {m.name for m in offered(manager.llm.config.keys, manager.llm.config.model)}:
            raise HTTPException(400, "that model is not offered: its provider has no API key")
        manager.llm.use_model(model)
        manager.log.info("model switched to %s", model)
        return RedirectResponse(back if back.startswith("/") and not back.startswith("//") else "/", status_code=303)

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
            "flow": flow_steps(manager.events(run_id), view.status),
            "view": view, "phase_nav": phase_nav(view), "budget": budget(), "cost": run_cost(run_id),
            "description": view.values.get("description", "")})

    @app.get("/runs/{run_id}/panel", response_class=HTMLResponse)
    def panel(request: Request, run_id: str, focus: str | None = None):
        return templates.TemplateResponse(request, "_panel.html", panel_context(run_or_404(run_id), focus))

    @app.get("/runs/{run_id}/phase/{code}", response_class=HTMLResponse)
    def phase_view(request: Request, run_id: str, code: str):
        """Browse what an earlier phase produced in this run (read-only); a phase not reached yet is refused."""
        view = run_or_404(run_id)
        state = next((p for p in phase_nav(view) if p["code"] == code), None)
        if state is None:
            raise HTTPException(404, f"unknown phase {code}")
        if not state["browsable"]:
            raise HTTPException(409, f"{code} has not been reached in this run")
        return templates.TemplateResponse(request, "_phase_view.html", browse_context(view, code))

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
        if action in ("revise", "change_item", "change_earlier", "open_ticket", "reject_ticket", "apply", "accept_finding"):
            message["feedback"] = str(form.get("feedback", ""))
        if action == "apply":  # P3: the ticked critique findings (ADR 0020)
            message["items"] = [str(v) for v in form.getlist("finding")]
        if form.get("item"):  # a decision about one review item (ADR 0014)
            message["item"] = str(form.get("item"))
        if action in ("edit_item", "change_earlier", "open_ticket", "accept_finding", "drop_test", "drop_set_aside",
                      "keep_test", "repair_drift", "retriage"):  # which one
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

    @app.get("/runs/{run_id}/diagram.svg")
    def diagram_svg(run_id: str, key: str):
        """One diagram on its own, at its natural size: a big class diagram is read in a tab of its own."""
        view = run_or_404(run_id)
        try:
            puml = render(key, ArtefactStore(view.values["project_root"]).load())
            return Response(to_svg(puml), media_type="image/svg+xml")
        except ValueError:
            raise HTTPException(404, f"no diagram {key}")
        except RenderError as e:
            return Response(str(e), media_type="text/plain", status_code=500)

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
    def element(request: Request, run_id: str, eid: str, compact: bool = False):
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
            "eid": eid, "kind": found[0], "el": found[1], "up": up, "down": down, "names": names, "rid": run_id,
                                                                    "compact": compact})

    @app.get("/runs/{run_id}/stream")
    async def stream(request: Request, run_id: str, once: int = 0):
        run_or_404(run_id)
        event_tpl, flow_tpl = templates.get_template("_event.html"), templates.get_template("_flow.html")

        def sse(event: str, data: str) -> str:
            return f"event: {event}\ndata: {data.replace(chr(10), ' ')}\n\n"

        async def gen():
            sent, last = 0, None
            flow_sent = None
            while True:
                for e in manager.events(run_id, since=sent):
                    sent += 1
                    yield sse("activity", event_tpl.render(e=e))
                v = manager.view(run_id)
                signature = json.dumps([v.status, v.gate, v.error], sort_keys=True, default=str)
                if signature != last:
                    last = signature
                    yield sse("panel", v.status)
                if (sent, v.status) != flow_sent:
                    flow_sent = (sent, v.status)
                    yield sse("flow", flow_tpl.render(flow=flow_steps(manager.events(run_id), v.status)))
                if once or await request.is_disconnected():
                    return
                await asyncio.sleep(0.4)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    return app
