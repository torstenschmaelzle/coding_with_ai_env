"""Spec D7: P6 submits every form on every page like a browser (preset values kept, sensible values in empty
fields), and checks that the pages' scripts parse. A form that answers 500 was only found by people before (room
booking: the booking form crashed on a value format no test used; a page script with `await` outside an async
function broke every button)."""

import shutil
from importlib.resources import files
from pathlib import Path

import pytest

from env.deploy.render import Entry
from env.deploy.verify import form_submit_check, js_syntax_check, start_app
from env.testing.pagemap import login_candidates

WEB = Entry("web", "uvicorn app.main:app --host 0.0.0.0 --port 8000", 8000, "/health")

CRASH = '''from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse

app = FastAPI()


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def index():
    return '<html><body><form action="/items" method="post"><input name="when" type="date"></form></body></html>'


@app.post("/items")
def add(when: str = Form(...)):
    raise RuntimeError("boom")
'''


def running(root: Path):
    from env.deploy.verify import _probe_http
    app = start_app(root, WEB)
    assert _probe_http(f"{app.url}health", 20)[0], app.log.read_text()
    return app


def stop(app):
    app.process.terminate()
    app.process.wait(timeout=5)


@pytest.mark.req("ENV-51")
def test_form_submit_flags_500(tmp_path):
    (tmp_path / "03-code/app").mkdir(parents=True)
    (tmp_path / "03-code/app/__init__.py").write_text("")
    (tmp_path / "03-code/app/main.py").write_text(CRASH)
    app = running(tmp_path)
    try:
        c = form_submit_check(app.url.rstrip("/"), ["/"])
    finally:
        stop(app)
    assert c.name == "every form submits without a server error"
    assert not c.ok and "POST /items → 500" in c.detail


@pytest.mark.req("ENV-51")
def test_form_submit_passes_reference_app_and_accepts_404_after_delete(tmp_path):
    ref = Path(str(files("env.agents").joinpath("prompts", "reference")))
    shutil.copytree(ref / "app", tmp_path / "03-code/app", ignore=shutil.ignore_patterns("__pycache__"))
    app = running(tmp_path)
    try:
        c = form_submit_check(app.url.rstrip("/"), ["/"], accounts=login_candidates(tmp_path / "03-code"))
    finally:
        stop(app)
    assert c.ok, c.detail
    assert "POST /items" in c.detail, "logged in, the add form was submitted too"


@pytest.mark.req("ENV-51")
def test_js_check_finds_await_outside_async(tmp_path):
    (tmp_path / "app/templates").mkdir(parents=True)
    (tmp_path / "app/templates/index.html").write_text("<script>function f(){ await g(); }</script>"
                                                       '<script src="/x.js"></script>')
    c = js_syntax_check(tmp_path)
    assert c.name == "page scripts parse"
    assert (not c.ok and "index.html" in c.detail) if shutil.which("node") else c.detail.startswith("skipped")
    (tmp_path / "app/templates/index.html").write_text("<script>async function f(){ await g(); }</script>")
    assert js_syntax_check(tmp_path).ok


@pytest.mark.req("ENV-51")
def test_js_check_accepts_valid_jinja_loops_comments_and_templates(tmp_path):
    (tmp_path / "app/templates").mkdir(parents=True)
    (tmp_path / "app/templates/index.html").write_text(
        "<script>{# the rooms #}const rooms = [{% for x in xs %}{id: {{ x.id }}},{% endfor %}];</script>"
        '<script type="text/template"><div>{{ name }}</div></script>')
    c = js_syntax_check(tmp_path)
    assert c.ok, c.detail


DATA_APP = CRASH.replace('''@app.post("/items")
def add(when: str = Form(...)):
    raise RuntimeError("boom")''', '''@app.post("/items")
def add(when: str = Form(...)):
    from pathlib import Path
    p = Path(__file__).parent / "data.json"
    p.write_text(p.read_text() + when)
    return {"ok": True}''')


@pytest.mark.req("ENV-51")
def test_p6_form_check_leaves_the_apps_data_as_it_was(tmp_path):
    """Review 2026-12-11: the check POSTed rows and pressed delete forms in the project's real data, which P6 then
    committed and shipped."""
    from env.deploy.verify import _free_port, verify_deploy
    (tmp_path / "03-code/app").mkdir(parents=True)
    (tmp_path / "03-code/app/__init__.py").write_text("")
    (tmp_path / "03-code/app/main.py").write_text(DATA_APP)
    (tmp_path / "03-code/app/data.json").write_text("seed")
    port = _free_port()
    res = verify_deploy(tmp_path, Entry("web", f"uvicorn app.main:app --port {port}", port, "/health"), mode="local")
    assert any(c.name == "every form submits without a server error" and c.ok for c in res.checks), res.checks
    assert (tmp_path / "03-code/app/data.json").read_text() == "seed"


BUTTON = '''from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse

app = FastAPI()


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def index():
    cells = "".join(f'<form method="post" action="/move"><button class="cell" type="submit" name="cell" '
                    f'value="{i}"></button></form>' for i in range(9))
    return f'<html><body>{cells}<form method="post" action="/broken"><button>Go</button></form></body></html>'


@app.post("/move")
def move(cell: str = Form(...)):
    return RedirectResponse("/", status_code=303)


@app.post("/broken")
def broken(item_id: int = Form(...)):
    return RedirectResponse("/", status_code=303)
'''


@pytest.mark.req("ENV-51")
def test_a_form_is_sent_with_its_clicked_button_and_a_422_is_a_broken_form(tmp_path):
    """Tic-tac-toe 2026-12-11: each board cell is a form whose button carries `name="cell" value="4"`. The check
    left the button out, every move answered 422, and the check passed it — so a form that really sends nothing the
    route expects (here /broken) passed too. A browser sends the clicked button; 405 and 422 mean the form and its
    route disagree."""
    from env.testing.pagemap import parse_page
    page = parse_page('<form method="post" action="/move"><button name="cell" value="4">4</button>'
                      '<button name="other" value="x">x</button></form>')
    assert page["forms"][0]["fields"] == [{"name": "cell", "type": "submit", "value": "4", "options": []}], \
        "the first named submit button is what a click sends"
    (tmp_path / "03-code/app").mkdir(parents=True)
    (tmp_path / "03-code/app/__init__.py").write_text("")
    (tmp_path / "03-code/app/main.py").write_text(BUTTON)
    app = running(tmp_path)
    try:
        c = form_submit_check(app.url.rstrip("/"), ["/"])
    finally:
        stop(app)
    assert not c.ok
    assert c.detail.startswith("POST /broken → 422"), c.detail
    assert "/move → 422" not in c.detail
