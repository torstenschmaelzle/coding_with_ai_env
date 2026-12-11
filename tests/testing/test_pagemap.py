"""Spec D6: before writing tests the TestAgent sees the running app — every page's text, forms (fields, preset
values, options) and links — instead of guessing routes, value formats and the login (9 of 14 regression tests
reproduced nothing, e.g. a guessed `/tick` or "08:00" where the form held "2026-12-08T08:00")."""

import shutil
from importlib.resources import files
from pathlib import Path

import pytest

from env.deploy.render import Entry
from env.testing.pagemap import login_candidates, page_map, parse_page

WEB = Entry("web", "uvicorn app.main:app --host 0.0.0.0 --port 8000", 8000, "/health")


@pytest.mark.req("ENV-40")
def test_parse_page_reads_forms_with_preset_values():
    p = parse_page('<form action="/bookings" method="post"><input name="start" type="time" value="08:00">'
                   '<select name="room"><option value="1">A</option></select></form><a href="/rooms">Rooms</a>')
    assert p["forms"][0]["action"] == "/bookings" and p["forms"][0]["method"] == "post"
    assert p["forms"][0]["fields"][0] == {"name": "start", "type": "time", "value": "08:00", "options": []}
    assert p["forms"][0]["fields"][1]["options"] == ["1"] and p["links"] == ["/rooms"]


@pytest.mark.req("ENV-40")
def test_login_candidates_from_seed_literal(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app/seed.py").write_text('USERS = [{"username": "staff1", "password": "pw123456", "role": "staff"}]')
    got = login_candidates(tmp_path)
    assert got[0]["username"] == "staff1" and got[0]["password"] == "pw123456"


def reference(tmp_path: Path) -> Path:
    ref = Path(str(files("env.agents").joinpath("prompts", "reference")))
    shutil.copytree(ref / "app", tmp_path / "03-code" / "app", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


@pytest.mark.req("ENV-40")
def test_page_map_of_reference_app_logs_in_with_seeded_user(tmp_path):
    text = page_map(reference(tmp_path), WEB)
    assert "== GET / (as anonymous) ==" in text and "POST /login" in text
    assert "== GET / (as demo) ==" in text and "POST /items" in text, "logged in, the add form is visible"
    assert len(text) <= 6000


@pytest.mark.req("ENV-40")
def test_page_map_of_app_that_crashes_and_of_cli(tmp_path):
    root = reference(tmp_path)
    (root / "03-code/app/main.py").write_text("raise RuntimeError('broken at import')\n")
    assert page_map(root, WEB).startswith("(the app did not start:")
    assert page_map(root, Entry("cli", "python -m app.main")) == ""


@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("name", ["test.all", "test.regression", "test.kill"])
def test_test_prompts_have_pages_slot(name):
    from env.agents.prompts import load_prompt
    p = load_prompt(name)
    assert "{pages}" in p.user


@pytest.mark.req("ENV-40")
def test_p5_hands_the_page_map_to_the_test_call(tmp_path, monkeypatch):
    import env.orchestrator.graph as graph
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.orchestrator.runner import RunManager
    from tests.fakes import DRAFT, NO_QUESTIONS
    from tests.fakes_code import CodeAwareTransport
    from tests.fakes_design import ALL
    from tests.orchestrator.test_p1_flow import to_gate
    from tests.orchestrator.test_p2_flow import approve_through
    monkeypatch.setattr(graph, "page_map", lambda root, entry, first=None: "== GET / (as anonymous) ==\nMARKER")
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    m = RunManager(tmp_path / "home", LLMClient(LLMConfig(api_key="x", mode="live",
                                                          cache_path=tmp_path / "llm.sqlite"), t),
                   phases=("P1", "P2", "P4", "P5"))
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    to_gate(m, run, "P5")
    call = next(c for c in t.calls if c["prompt"] == "test.all")
    assert "MARKER" in call["messages"][1]["content"]
