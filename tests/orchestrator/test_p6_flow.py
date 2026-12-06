import socket
import subprocess
from pathlib import Path

import pytest

from env.artefacts.model import ProjectModel
from env.artefacts.store import ArtefactStore
from env.artefacts.ops import ModelOp, ModelPatch, apply_patch
from env.deploy.render import Entry, render_deploy
from env.deploy.verify import verify_deploy
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import WORKING_SERVICE, CodeAwareTransport, using
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_through


def at_p6_gate(tmp_path):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "failure.analyse": [ANALYSIS], **ALL})  # P6 repairs a failing app on its own (ADR 0026)
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    with using(WORKING_SERVICE):  # every generated test passes: the deployment can be approved
        approve_through(m, run, ("P1", "P2", "P4", "P5"))
    return m, run, to_gate(m, run, "P6")


@pytest.mark.req("ENV-50", "ENV-51", "ENV-02")
def test_deployment_is_rendered_from_the_design_and_verified(tmp_path):
    m, run, view = at_p6_gate(tmp_path)
    g = view.gate
    assert g["ok"] and g["mode"] == "local"
    assert [c["name"] for c in g["checks"]] == ["CLI answers --help", "CLI starts and ends at the end of its input",
                                                "generated tests pass"]
    assert g["options"][0] == "approve", "every blocking check passed"
    tests = g["checks"][-1]
    assert tests["ok"] and tests["detail"] == "2 of 2 passed"
    assert tests["blocking"], "a failing generated test is never deployed (ADR 0026, amended 2026-12-03)"
    docker = g["files"]["05-deploy/Dockerfile"]
    assert docker.startswith("# trace: ART-001, NOD-002"), "every deploy file names the design elements it realises"
    assert "FROM python:3.12-slim" in docker and 'CMD ["python", "-m", "app.main"]' in docker
    assert "dockerfile: 05-deploy/Dockerfile" in g["files"]["05-deploy/compose.yaml"]
    m.resume(run, {"action": "approve"})
    v = to_gate(m, run, "P7")
    assert v.values["phase"] == "P7" and v.gate["tickets"] == [], "deployed: the run waits for tickets"
    files = subprocess.run(["git", "-C", v.values["project_root"], "ls-files", "05-deploy"],
                           capture_output=True, text=True).stdout.split()
    assert set(files) == {"05-deploy/Dockerfile", "05-deploy/compose.yaml", "05-deploy/run.sh", "05-deploy/README.md"}


def _web_model() -> ProjectModel:
    ops = [ModelOp(op="add", kind="node", id="$n", reason="t", fields={
               "name": "web container", "kind": "container", "image": "python:3.12-slim", "ports": ["8000:8000"],
               "env": {"APP_ENV": "prod"}, "healthcheck": "/health"}),
           ModelOp(op="add", kind="deploy_artifact", id="$a", reason="t", fields={"name": "web", "node": "$n"})]
    return apply_patch(ProjectModel.empty("rooms"), ModelPatch(agent="t", phase="P2", ops=ops)).model


@pytest.mark.req("ENV-50")
def test_web_app_listens_on_all_interfaces_in_the_container():
    files = render_deploy(_web_model(), Entry("web", "uvicorn app.main:app --port 8000", 8000, "/health"))
    d, c = files["05-deploy/Dockerfile"], files["05-deploy/compose.yaml"]
    assert 'CMD ["uvicorn", "app.main:app", "--port", "8000", "--host", "0.0.0.0"]' in d
    assert "EXPOSE 8000" in d and "HEALTHCHECK" in d and "/health" in d
    assert '- "8000:8000"' in c and "\"APP_ENV\": \"prod\"" in c
    assert "http://localhost:8000/" in files["05-deploy/README.md"]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.req("ENV-51", "NFR-02")
def test_local_smoke_test_starts_a_real_web_app_and_probes_it(tmp_path, monkeypatch):
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text(
        "import os\nfrom fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\napp = FastAPI()\n\n"
        "@app.get('/health')\ndef health():\n    return {'status': 'ok', 'leak': 'OPENROUTER_API_KEY' in os.environ}\n\n"
        "@app.get('/', response_class=HTMLResponse)\ndef home():\n    return '<h1>rooms</h1>'\n")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret")
    port = _free_port()
    ok = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {port}", port, "/health"), mode="local")
    assert ok.ok, ok.checks
    assert [c.name for c in ok.checks] == ["app answers its health check", "home page loads",
                                           "home page is a web page (HTML) in the browser",
                                           "every action has a form on a page"]

    (app / "main.py").write_text("raise SystemExit('boom')\n")
    broken = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {port}", port, "/health"),
                           mode="local", timeout=3)
    assert not broken.ok and "did not answer" in broken.checks[0].detail


@pytest.mark.req("ENV-51")
def test_without_docker_auto_mode_falls_back_to_local(tmp_path, monkeypatch):
    import env.deploy.verify as v
    monkeypatch.setattr(v.shutil, "which", lambda name: None)
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text("import argparse\nargparse.ArgumentParser().parse_args()\n")
    res = verify_deploy(tmp_path, Entry("cli", "python -m app.main"))
    assert res.mode == "local" and res.ok


@pytest.mark.req("ENV-50", "ENV-51")
def test_deploy_files_and_smoke_test_agree_on_one_port():
    """Review 2026-11-19: the files fell back to the node's port, the smoke test to 8000."""
    from env.deploy.render import resolve_port
    m = _web_model()
    m.nodes[next(iter(m.nodes))].ports = ["5000:5000"]
    assert resolve_port(m, Entry("web", "python -m app.main")) == 5000, "the node's port when nothing else says"
    assert resolve_port(m, Entry("web", "uvicorn app.main:app --port 8081", 9000)) == 8081, "the command wins"
    assert resolve_port(m, Entry("web", "uvicorn app.main:app --port=8082")) == 8082
    assert resolve_port(ProjectModel.empty("x"), Entry("web", "python -m app.main")) == 8000
    assert resolve_port(ProjectModel.empty("x"), Entry("cli", "python -m app.main")) is None
    assert "EXPOSE 5000" in render_deploy(m, Entry("web", "python -m app.main"))["05-deploy/Dockerfile"]


class _ForeignServer:
    """Stands in for the environment's own UI: answers 200 on every path of a port."""

    def __enter__(self):
        import http.server
        import threading

        class Ok(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"not the app")

            def log_message(self, *a):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Ok)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _web_app(tmp_path, main: str):
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True, exist_ok=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text(main)


@pytest.mark.req("ENV-51")
def test_smoke_test_never_probes_another_program_on_the_app_port(tmp_path):
    """Review 2026-11-19: the UI runs on 8000 and generated web apps default to 8000 — the smoke test then
    reached the environment's own UI instead of the app."""
    with _ForeignServer() as ui:
        _web_app(tmp_path, "from fastapi import FastAPI\napp = FastAPI()\n\n"
                           "@app.get('/')\ndef home():\n    return {'app': True}\n")
        ok = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {ui.port}", ui.port, "/"),
                           mode="local")
        assert ok.ok and str(ui.port) not in ok.checks[0].detail, "uvicorn apps are checked on a free port"

        _web_app(tmp_path, "raise SystemExit('boom')\n")
        broken = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {ui.port}", ui.port, "/"),
                               mode="local", timeout=3)
        assert not broken.ok, "the foreign server's 200 never counts for a crashed app"

        own = verify_deploy(tmp_path, Entry("web", "python -m app.main", ui.port, "/"), mode="local")
        assert not own.ok and "already in use" in own.checks[0].detail


@pytest.mark.req("NFR-02", "ENV-51")
@pytest.mark.parametrize("run, allowed", [
    ("python -m app.main", True), ("python3 app/main.py --help", True),
    ("uvicorn app.main:app --host 0.0.0.0 --port 8000", True), ("python -m uvicorn app.main:app --port=8001", True),
    ("bash -c 'rm -rf ~'", False), ("python -c \"import os; os.system('x')\"", False),
    ("python -m http.server", False), ("uvicorn evil:app", False), ("python -m app.main; rm -rf /", False),
    ("python -m app.main $(whoami)", False), ("sh 05-deploy/run.sh", False)])
def test_only_commands_that_start_the_generated_app_are_run(run, allowed, tmp_path):
    """Review 2026-11-19: the LLM's start command was executed as given in local P6 mode and in run.sh."""
    from env.deploy.render import command_problem
    assert (command_problem(run) is None) == allowed
    if not allowed:
        res = verify_deploy(tmp_path, Entry("cli", run), mode="local")
        assert not res.ok and res.checks[0].name == "start command is allowed"


@pytest.mark.req("ENV-50")
def test_deploy_files_quote_values_correctly():
    """Review 2026-11-19: env values were written as Python repr (not YAML) and CMD items were not escaped."""
    import json
    m = _web_model()
    m.nodes[next(iter(m.nodes))].env = {"GREETING": "it's \"fine\"", "PATH_HINT": "C:\\srv"}
    files = render_deploy(m, Entry("web", "uvicorn app.main:app --port 8000", 8000, "/health"))
    env_lines = [l.strip() for l in files["05-deploy/compose.yaml"].splitlines() if l.strip().startswith('"')]
    parsed = {k: v for l in env_lines for k, v in json.loads("{" + l + "}").items()}  # JSON ⊂ YAML
    assert parsed == {"GREETING": "it's \"fine\"", "PATH_HINT": "C:\\srv"}
    cmd = next(l for l in files["05-deploy/Dockerfile"].splitlines() if l.startswith("CMD "))
    assert json.loads(cmd[4:]) == ["uvicorn", "app.main:app", "--port", "8000", "--host", "0.0.0.0"]


@pytest.mark.req("ENV-51", "ENV-03")
def test_the_generated_web_app_can_be_started_and_opened(tmp_path):
    """Valeria, 2026-11-19: "I cannot find any link on where I could open the game." """
    import time
    import urllib.request
    from env.deploy.verify import start_app
    _web_app(tmp_path, "from fastapi import FastAPI\napp = FastAPI()\n\n@app.get('/')\ndef home():\n    return {'app': 1}\n")
    with _ForeignServer() as ui:  # the app's port is taken, e.g. by the environment's own UI
        app = start_app(tmp_path, Entry("web", f"uvicorn app.main:app --port {ui.port}", ui.port, "/"))
        try:
            assert app.port != ui.port and app.url == f"http://127.0.0.1:{app.port}/"
            for _ in range(60):
                try:
                    body = urllib.request.urlopen(app.url, timeout=1).read()
                    break
                except OSError:
                    time.sleep(0.25)
            assert b'"app":1' in body and app.alive()
        finally:
            app.process.terminate()
            app.process.wait(5)
    with pytest.raises(ValueError, match="must run the generated app"):
        start_app(tmp_path, Entry("web", "bash -c evil"))
    with pytest.raises(ValueError, match="command-line app"):
        start_app(tmp_path, Entry("cli", "python -m app.main"))


@pytest.mark.req("ENV-51")
def test_a_page_that_fails_makes_the_deployment_fail(tmp_path):
    """ADR 0015: an app that answers its health check but crashes on a real page is not deployed."""
    _web_app(tmp_path, "from fastapi import FastAPI\napp = FastAPI()\n\n@app.get('/health')\ndef health():\n"
                       "    return {'ok': True}\n\n@app.get('/')\ndef home():\n    return {'home': 1}\n\n"
                       "@app.get('/rooms')\ndef rooms():\n    return 1 / 0\n")
    port = _free_port()
    res = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {port}", port, "/health"), mode="local")
    by = {c.name: c for c in res.checks}
    assert by["app answers its health check"].ok and by["home page loads"].ok
    assert not by["GET /rooms"].ok and by["GET /rooms"].detail == "HTTP 500"
    assert not by["no error in the app's output"].ok and "ZeroDivisionError" in by["no error in the app's output"].detail
    assert not res.ok


@pytest.mark.req("ENV-51")
def test_a_cli_that_crashes_on_start_is_not_deployed_but_one_that_waits_for_input_is(tmp_path):
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text("import sys\nif '--help' in sys.argv:\n    print('usage')\n    sys.exit(0)\n"
                                 "import json\njson.load(open('tasks.json'))\n")
    res = verify_deploy(tmp_path, Entry("cli", "python -m app.main"), mode="local")
    crash = next(c for c in res.checks if c.name.startswith("CLI starts"))
    assert not crash.ok and "FileNotFoundError" in crash.detail and not res.ok, "--help alone hid the crash"
    (app / "main.py").write_text("name = input('Task: ')\nprint(name)\n")  # EOF on empty input is not a crash
    assert next(c for c in verify_deploy(tmp_path, Entry("cli", "python -m app.main"), mode="local").checks
                if c.name.startswith("CLI starts")).ok


@pytest.mark.req("ENV-51", "ENV-02")
def test_the_deployment_gate_offers_no_approval_while_the_app_does_not_run(tmp_path, monkeypatch):
    import tests.fakes_code as fc
    crashing = dict(fc.ENTRY, files=[{"path": "app/main.py", "content": "raise RuntimeError('boom on start')\n"}])
    monkeypatch.setattr(fc, "ENTRY", crashing)
    m, run, view = at_p6_gate(tmp_path)
    assert not view.gate["ok"] and "approve" not in view.gate["options"]
    m.resume(run, {"action": "approve"})  # refused: the gate does not offer it
    m.wait(run)
    assert m.view(run).status == "waiting" and m.view(run).gate["gate"] == "P6"


ANALYSIS = {"classification": "CODE_BUG", "explanation": "main.py raises on start", "file": "app/main.py",
            "fix": "Start the argument parser instead of raising"}


def at_failing_p6(tmp_path, monkeypatch, analysis=ANALYSIS, repairable=True, repair_service=None):
    """P4 writes an entry point that raises on start; P5's tests pass (they do not start the app). P6 repairs on
    its own (ADR 0026); with `repairable`, the CodeAgent then writes a working entry point."""
    import tests.fakes_code as fc
    good = fc.ENTRY
    monkeypatch.setattr(fc, "ENTRY", dict(good, files=[{"path": "app/main.py", "content": "raise RuntimeError('boom')\n"}]))
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "failure.analyse": [analysis], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    with using(WORKING_SERVICE):
        approve_through(m, run, ("P1", "P2", "P4"))
        if repairable:
            monkeypatch.setattr(fc, "ENTRY", good)  # what the CodeAgent writes when asked to repair the entry point
        if repair_service:
            fc.SERVICE = repair_service  # what it writes for BookingService (`using` restores it on exit)
        approve_through(m, run, ("P5",))
        view = to_gate(m, run, "P6")
    return m, run, view, t


@pytest.mark.req("ENV-42", "ENV-51", "NFR-06")
def test_a_failing_deployment_is_repaired_inside_p6(tmp_path, monkeypatch):
    """ADR 0026: the repair runs on its own — the developer sees the gate once the app runs, without a click."""
    m, run, view, t = at_failing_p6(tmp_path, monkeypatch)
    analyse = next(c for c in t.calls if c["prompt"] == "failure.analyse")["messages"][1]["content"]
    assert "app/main.py:1" in analyse and "RuntimeError: boom" in analyse, "the traceback was located"
    [rep] = view.gate["repairs"]
    assert (rep["round"], rep["groups"][0]["classification"]) == (1, "CODE_BUG")
    assert rep["changed"] == ["03-code/app/main.py"], "requirements.txt is kept: the repair named no dependency"
    assert view.gate["ok"] and view.gate["options"][0] == "approve", "the repaired app runs"
    kinds = [e["kind"] for e in m.events(run)]
    assert "repair_round" in kinds and "check_failed" in kinds


@pytest.mark.req("ENV-42", "NFR-06")
def test_repairs_are_bounded_and_an_ambiguous_spec_changes_no_code(tmp_path, monkeypatch):
    """Before ADR 0026 the developer clicked "repair" up to twice and then lost the option. Now the rounds run on
    their own and stop as soon as nothing is left the agents may try; "repair again" is the developer's call and
    starts one more bounded series."""
    unclear = dict(ANALYSIS, classification="SPEC_AMBIGUITY", explanation="REQ-002 does not say what happens at 2 h")
    m, run, view, t = at_failing_p6(tmp_path, monkeypatch, unclear)
    main = Path(view.values["project_root"]) / "03-code" / "app" / "main.py"
    assert len(view.gate["repairs"]) == 1 and view.gate["repairs"][0]["changed"] == []
    assert "boom" in main.read_text() and "developer" in view.gate["repair_stop"]
    assert {"repair", "reject"} <= set(view.gate["options"]) and "approve" not in view.gate["options"]
    assert "ship_anyway" not in view.gate["options"], "a red app is never shipped"
    m.resume(run, {"action": "repair"})
    view = to_gate(m, run, "P6")
    assert len(view.gate["repairs"]) == 2 and view.gate["repairs"][-1]["changed"] == [] and "boom" in main.read_text()
    assert len([c for c in t.calls if c["prompt"] == "failure.analyse"]) == 2
    assert len(ArtefactStore(view.values["project_root"]).load().changes) == 1, "the same ambiguity: one ticket"


@pytest.mark.req("ENV-42", "NFR-06")
def test_p6_repair_stops_when_a_round_makes_no_progress(tmp_path, monkeypatch):
    m, run, view, t = at_failing_p6(tmp_path, monkeypatch, repairable=False)  # the "repaired" entry point still raises
    [rep] = view.gate["repairs"]
    assert rep["changed"] and "no progress" in view.gate["repair_stop"]
    assert "approve" not in view.gate["options"] and "ship_anyway" not in view.gate["options"]
    assert any(e["kind"] == "repair_round" and e.get("stopped") for e in m.events(run))


@pytest.mark.req("ENV-42", "ENV-63", "ENV-22")
def test_a_repair_that_needs_a_method_the_design_lacks_opens_a_design_ticket(tmp_path, monkeypatch):
    """To-do run 2026-12-01: a fix outside the class diagram was dropped, so P6 could never recover. Now the fix
    is written, and the gap goes back to the design as a ticket instead of being silently ignored."""
    analysis = dict(ANALYSIS, file="app/booking_service.py", explanation="BookingService cannot count its bookings",
                    fix="add count()")
    extra = {**WORKING_SERVICE, "methods": [*WORKING_SERVICE["methods"],
                                            {"name": "count", "signature": "def count(self) -> int", "body": "return 0"}]}
    m, run, view, _ = at_failing_p6(tmp_path, monkeypatch, analysis, repairable=False, repair_service=extra)
    rep = view.gate["repairs"][0]
    assert rep["changed"] == ["03-code/app/booking_service.py"]
    root = Path(view.values["project_root"])
    assert "def count(self) -> int:" in (root / "03-code" / "app" / "booking_service.py").read_text()
    [cid] = rep["design_tickets"]
    t = ArtefactStore(root).load().changes[cid]
    assert (t.kind, t.state, t.source) == ("design", "open", "code_agent")
    assert "BookingService.count" in t.text and t.seeds, "the ticket names the method and seeds its class"
    assert any(e["kind"] == "ticket_opened" and "BookingService.count" in e["msg"] for e in m.events(run))


@pytest.mark.req("ENV-42")
def test_a_traceback_is_located_down_to_the_design_element(tmp_path):
    from env.adapters.python import PythonAdapter
    from env.agents.failure import locate
    from tests.render.test_views import design as _design  # noqa: F401
    code = tmp_path / "03-code"
    (code / "app").mkdir(parents=True)
    (code / "app" / "booking.py").write_text("class Booking:  # trace: CLS-002\n    def cancel(self, now):  # trace: OP-001\n"
                                             "        x = 1\n        return 1 / 0\n")
    out = (f'Traceback (most recent call last):\n  File "/usr/lib/python3.12/runpy.py", line 9, in run\n'
           f'  File "{code / "app" / "booking.py"}", line 4, in cancel\nZeroDivisionError: division by zero\n')
    frames = locate(out, tmp_path, PythonAdapter())
    assert [(f.file, f.line, f.symbol, f.trace_id) for f in frames] == [("app/booking.py", 4, "Booking.cancel", "OP-001")]
    # a failing generated test reports its frames the pytest way (live run 2026-12-01: P5 repairs found no frame)
    junit = (f"{tmp_path / '04-tests' / 'test_req_001.py'}:15: \n_ _ _\n\n    def cancel(self, now):\n"
             f"{code / 'app' / 'booking.py'}:4: ZeroDivisionError\n03-code/app/booking.py:3: in cancel\n")
    assert [(f.file, f.line, f.symbol) for f in locate(junit, tmp_path, PythonAdapter())] == [
        ("app/booking.py", 4, "Booking.cancel"), ("app/booking.py", 3, "Booking.cancel")]


@pytest.mark.req("ENV-51", "ENV-02")
def test_an_app_that_does_not_run_cannot_be_shipped_anyway(tmp_path, monkeypatch):
    """Until 2026-12-03 "ship anyway" deployed a failing app with a bug ticket. A red app is never deployed now."""
    m, run, view, _ = at_failing_p6(tmp_path, monkeypatch, repairable=False)
    assert "ship_anyway" not in view.gate["options"] and "approve" not in view.gate["options"]
    m.resume(run, {"action": "ship_anyway"})  # sent anyway (not through the UI): refused
    m.wait(run)
    v = m.view(run)
    assert (v.status, v.gate["gate"], v.values["phase"]) == ("waiting", "P6", "P6")
    assert not any(e["kind"] == "deployed" for e in m.events(run))


@pytest.mark.req("ENV-42", "ENV-60")
def test_an_ambiguous_requirement_found_while_repairing_becomes_a_ticket(tmp_path, monkeypatch):
    unclear = dict(ANALYSIS, classification="SPEC_AMBIGUITY", explanation="REQ-002 does not say what happens at 2 h")
    m, run, view, _ = at_failing_p6(tmp_path, monkeypatch, unclear)
    rep = view.gate["repairs"][0]
    assert rep["tickets"] == ["CR-001"] and rep["groups"][0]["ticket"] == "CR-001"
    t = ArtefactStore(view.values["project_root"]).load().changes["CR-001"]
    assert (t.kind, t.source, t.text) == ("requirement", "failure_analyst", "REQ-002 does not say what happens at 2 h")


@pytest.mark.req("ENV-51", "ENV-41", "NFR-06")
def test_a_failing_generated_test_is_never_approved_in_p5_nor_deployed_in_p6(tmp_path):
    """Live run 2026-12-03 (expense tracker): P5 was approved with 33 of 130 tests failing and P6 deployed it.
    Now P5 cannot be approved while a test fails, and P6 blocks on the tests too — but repairs them only in P5
    (P6 repeating P5's rounds took 25 minutes a round), so a test that fails in P6 sends the developer back."""
    fix = {"classification": "CODE_BUG", "explanation": "list_bookings is broken", "file": "app/booking_service.py",
           "fix": "Return the stored bookings"}
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "failure.analyse": [fix], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))  # the default fake: list_bookings is broken, a test fails
    view = to_gate(m, run, "P5")
    assert "no progress" in view.gate["repair"]["stopped"], "P5 tried and handed back"
    assert "approve" not in view.gate["options"] and {"repair", "drop_test", "change_earlier"} <= set(view.gate["options"])
    m.resume(run, {"action": "approve"})  # sent anyway: every module is approved, but the phase stays open
    view = to_gate(m, run, "P5")
    assert view.values["phase"] == "P5" and not ArtefactStore(view.values["project_root"]).load().changes, "no ticket"
    assert any("stays open" in e["msg"] for e in m.events(run))

    # green in P5, then a test fails at deployment (e.g. the environment differs): blocked, sent back to P5
    m2 = RunManager(tmp_path / "home2", LLMClient(LLMConfig(api_key="x", mode="live",
                    cache_path=tmp_path / "llm2.sqlite"), t), deploy_mode="local")
    run2 = m2.start("Room booking", "Students book rooms.")
    with using(WORKING_SERVICE):
        approve_through(m2, run2, ("P1", "P2", "P4", "P5"))
        view = to_gate(m2, run2, "P6")
        assert view.gate["ok"]
        module = Path(view.values["project_root"]) / "04-tests" / "test_req_002.py"
        module.write_text(module.read_text() + "\n\ndef test_tst099_breaks():\n    assert False\n")
        analyses = len([c for c in t.calls if c["prompt"] == "failure.analyse"])
        m2.resume(run2, {"action": "retry"})
        view = to_gate(m2, run2, "P6")
    tests = next(c for c in view.gate["checks"] if c["name"] == "generated tests pass")
    assert not tests["ok"] and tests["blocking"] and not view.gate["ok"]
    assert "approve" not in view.gate["options"] and "repair" not in view.gate["options"]
    assert "repaired in P5" in view.gate["repair_stop"] and not view.gate["repairs"], "P6 repairs no test"
    assert len([c for c in t.calls if c["prompt"] == "failure.analyse"]) == analyses, "no analysis in P6"


GUESS = """import random, sys
secret = 42
print("Guess a number between 1 and 100")
while True:
    try:
        line = input("> ")
    except EOFError:
        {on_eof}
    if not line.strip().isdigit():
        print("Invalid input")
        continue
    if int(line) == secret:
        print("Correct!")
        again = input("Play again? ") if sys.stdin else "no"
        if again.strip().lower() != "yes":
            print("Goodbye"); sys.exit(0)
    print("too high" if int(line) > secret else "too low")
"""


def _cli(tmp_path, main):
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True, exist_ok=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text("import sys\nif '--help' in sys.argv:\n    print('usage')\n    sys.exit(0)\n" + main)


@pytest.mark.req("ENV-51")
def test_a_cli_that_loops_forever_at_the_end_of_its_input_is_not_deployed(tmp_path):
    """Number Guess run: on EOF the game printed "Invalid input" forever; the check called that "waits for input"."""
    _cli(tmp_path, GUESS.replace("{on_eof}", "line = ''"))
    res = verify_deploy(tmp_path, Entry("cli", "python -m app.main"), mode="local")
    eof = next(c for c in res.checks if c.name == "CLI starts and ends at the end of its input")
    assert not eof.ok and "does not end at EOF" in eof.detail and "Invalid input" in eof.detail and not res.ok


@pytest.mark.req("ENV-51")
def test_a_cli_plays_one_scripted_session_and_ends(tmp_path):
    _cli(tmp_path, GUESS.replace("{on_eof}", "print('Goodbye'); sys.exit(0)"))
    res = verify_deploy(tmp_path, Entry("cli", "python -m app.main", smoke_input=("50", "42", "no")), mode="local")
    session = next(c for c in res.checks if c.name.startswith("CLI plays one scripted session"))
    assert session.ok and "exit code 0" in session.detail and res.ok
    assert "too high" in res.log and "Goodbye" in res.log, "the session really ran"


@pytest.mark.req("ENV-50", "ENV-51")
@pytest.mark.parametrize("given, path", [("GET /health", "/health"), ("/health", "/health"), ("health", "/health"),
                                         ("http://localhost:8000/api/ping?x=1", "/api/ping?x=1"),
                                         ("curl -f http://127.0.0.1:8000/health", "/health"),
                                         ("", None), (None, None), ("GET", None)])
def test_a_health_check_is_always_a_path(given, path):
    """Live run 2026-12-02: the CodeAgent wrote health "GET /health"; P6 probed http://127.0.0.1:57939GET /health,
    every check failed with InvalidURL and no repair could fix it — the bug was in the environment, not the app."""
    from env.deploy.render import Entry
    assert Entry.from_summary({"kind": "web", "health": given}).health == path
    assert Entry("web", "python -m app.main", 8000, given).health == path, "every way of building an Entry"


@pytest.mark.req("ENV-42", "ENV-51", "NFR-06")
def test_a_p6_repair_round_that_makes_things_worse_is_undone(tmp_path, monkeypatch):
    """Same live run in P6: a round broke tests that had passed (105 → 61). It is undone and checked again."""
    from tests.fakes_code import WORKING_SERVICE
    analysis = dict(ANALYSIS, file="app/booking_service.py", explanation="BookingService breaks the start",
                    fix="rewrite it")
    wrong = {**WORKING_SERVICE, "methods": [*[x for x in WORKING_SERVICE["methods"] if x["name"] != "list_bookings"],
                                            {"name": "list_bookings", "body": "return []"}]}
    m, run, view, _ = at_failing_p6(tmp_path, monkeypatch, analysis)
    root = Path(view.values["project_root"])
    good = (root / "03-code" / "app" / "booking_service.py").read_text()
    with using(wrong):  # the "repair" writes a wrong list_bookings (valid Python): a generated test fails as well
        m.resume(run, {"action": "repair"})
        view = to_gate(m, run, "P6")
    assert "no progress" in view.gate["repair_stop"], "the broken file was put back: the same failure as before"
    assert (root / "03-code" / "app" / "booking_service.py").read_text() == good, "the round's change is undone"
    assert any("put back 03-code/app/booking_service.py" in e["msg"] for e in m.events(run)), "and says so"
    tests = next(c for c in view.gate["checks"] if c["name"] == "generated tests pass")
    assert tests["ok"], "the re-check after the undo sees the tests pass again"


@pytest.mark.req("ENV-42", "ENV-51", "NFR-06")
def test_a_p6_round_that_makes_the_app_run_is_kept_even_if_more_tests_fail():
    """Live run 2026-12-02: a P6 round fixed the crashing home page (2 app checks ✗ → ✓) but 12 more generated tests
    failed (43 → 55). Counting both together called it "worse", undid it and shipped the app that did not run."""
    from env.orchestrator.graph import made_worse, repair_score
    app_broken = [{"key": "deployment", "count": 2}, {"key": "04-tests/test_req_001.py", "count": 43}]
    app_runs = [{"key": "04-tests/test_req_001.py", "count": 55}]
    assert repair_score(app_broken) == [2, 43] and repair_score(app_runs) == [0, 55]
    assert not made_worse(repair_score(app_runs), repair_score(app_broken)), "running beats fewer failing tests"
    assert made_worse(repair_score(app_broken), repair_score(app_runs)), "and breaking the start is always worse"
    assert made_worse([0, 56], [0, 55]) and not made_worse([0, 55], [0, 55])
    assert made_worse(repair_score(app_runs), 54), "a number from before this change: all failures counted"


@pytest.mark.req("ENV-42", "NFR-06")
def test_repair_again_is_offered_in_p5_where_failing_tests_are_repaired(tmp_path):
    """The P6 "repair again" for failing tests moved to P5 (2026-12-03): one more bounded series, then P5's gate."""
    fix = {"classification": "CODE_BUG", "explanation": "list_bookings is broken", "file": "app/booking_service.py",
           "fix": "Return the stored bookings"}
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "failure.analyse": [fix], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    view = to_gate(m, run, "P5")
    assert "repair" in view.gate["options"] and view.gate["repair"]["stopped"]
    first = view.gate["repair"]["rounds"]
    with using(WORKING_SERVICE):  # this time the CodeAgent writes a working BookingService
        m.resume(run, {"action": "repair"})
        view = to_gate(m, run, "P5")
    rep = view.gate["repair"]
    assert len(rep["earlier"]) == first and rep["rounds"] >= 1, "a new series, the old one kept for the record"
    assert not view.gate["failures"] and "repair" not in view.gate["options"], "every test passes now"


@pytest.mark.req("ENV-51")
@pytest.mark.parametrize("home, makes_pages, ok", [
    ("return HTMLResponse('<!DOCTYPE html><html><body><h1>Rätsel</h1></body></html>')", True, True),
    # the crossword app (live run 2026-12-05): the page packed into JSON — green tests, nothing a browser can show
    ("return {'html': '<!DOCTYPE html><html><body>grid</body></html>', 'status': 'IN_PROGRESS'}", True, False),
    ("return {'rooms': []}", False, True),  # a pure JSON API has no pages: its home may answer JSON
])
def test_an_app_with_pages_must_show_a_page_in_the_browser(tmp_path, home, makes_pages, ok):
    _web_app(tmp_path, "from fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\napp = FastAPI()\n\n"
                       "@app.get('/health')\ndef health():\n    return {'ok': True}\n\n"
                       f"@app.get('/')\ndef home():\n    {home}\n")
    if not makes_pages:  # no HTML anywhere in this app
        main = tmp_path / "03-code" / "app" / "main.py"
        main.write_text(main.read_text().replace("from fastapi.responses import HTMLResponse\n", ""))
    port = _free_port()
    res = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {port}", port, "/health"), mode="local")
    page = [c for c in res.checks if c.name.startswith("home page is a web page")]
    assert bool(page) == makes_pages
    assert res.ok == ok, res.checks
    if not ok:
        assert "application/json" in page[0].detail and "text/html" in page[0].detail
