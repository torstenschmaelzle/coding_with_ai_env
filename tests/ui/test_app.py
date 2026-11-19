import pytest
from fastapi.testclient import TestClient

from env.orchestrator.runner import RunManager
from env.ui.app import create_app
from tests.fakes import DRAFT, NO_QUESTIONS, QUESTIONS, scripted_llm


@pytest.fixture
def ui(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [QUESTIONS, NO_QUESTIONS], "requirements.draft": [DRAFT]})
    m = RunManager(tmp_path / "home", llm)
    return m, TestClient(create_app(m))


@pytest.mark.req("ENV-01", "ENV-02", "ENV-12")
def test_p1_end_to_end_through_the_web_ui(ui):
    m, c = ui
    assert "New project" in c.get("/").text
    r = c.post("/runs", data={"name": "Room booking", "description": "Students book study rooms."},
               follow_redirects=False)
    assert r.status_code == 303
    run = r.headers["location"].rsplit("/", 1)[-1]
    m.wait(run)
    page = c.get(f"/runs/{run}").text
    assert "Room booking" in page and "Requirements" in page

    panel = c.get(f"/runs/{run}/panel").text
    assert "How long may a single booking last?" in panel and 'name="answer_0"' in panel

    c.post(f"/runs/{run}/resume", data={"action": "answer", "answer_0": "2 h", "answer_1": ""})
    m.wait(run)
    panel = c.get(f"/runs/{run}/panel").text
    assert "REQ-002" in panel and "Booking lasts at most 2 h" in panel and "the booking is rejected" in panel
    assert "untestable" in panel and 'value="approve"' in panel

    c.post(f"/runs/{run}/resume", data={"action": "approve"})
    m.wait(run)
    panel = c.get(f"/runs/{run}/panel").text
    assert "approved" in panel.lower() and "REQ-001" in panel


@pytest.mark.req("ENV-04")
def test_activity_stream_sends_events(ui):
    m, c = ui
    run = c.post("/runs", data={"name": "rb", "description": "d"}, follow_redirects=False).headers["location"].rsplit("/", 1)[-1]
    m.wait(run)
    with c.stream("GET", f"/runs/{run}/stream?once=1") as r:
        body = "".join(r.iter_text())
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "event: activity" in body and "RequirementsAgent" in body and "event: panel" in body


def test_unknown_run_is_404(ui):
    _, c = ui
    assert c.get("/runs/nope").status_code == 404


def test_empty_description_is_rejected(ui):
    _, c = ui
    r = c.post("/runs", data={"name": "x", "description": "   "})
    assert r.status_code == 400 and "description" in r.text.lower()


@pytest.mark.req("ENV-05")
def test_invalid_draft_gate_offers_guidance_and_reject(tmp_path):
    import copy
    bad = copy.deepcopy(DRAFT)
    bad["requirements"][0]["description"] = "REQ-099"
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [bad]})
    m = RunManager(tmp_path / "home", llm)
    run = m.start("rb", "rooms")
    m.wait(run)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "The draft is not consistent" in html and "REQ-099" in html
    assert 'value="revise"' in html and 'value="reject"' in html
