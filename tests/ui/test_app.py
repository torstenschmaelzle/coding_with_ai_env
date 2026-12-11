import pytest
from fastapi.testclient import TestClient

from env.orchestrator.runner import RunManager
from env.ui.app import create_app
from tests.fakes import DRAFT, NO_QUESTIONS, QUESTIONS, scripted_llm
from tests.orchestrator.test_p1_flow import to_gate


@pytest.fixture
def ui(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [QUESTIONS, NO_QUESTIONS], "requirements.draft": [DRAFT]})
    m = RunManager(tmp_path / "home", llm, phases=("P1",))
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
    assert panel.count('class="qcard"') == 2 and panel.count(" hidden>") == 1, "one question at a time"
    assert "Question 1 of 2" in panel and "Next question" in panel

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
    m = RunManager(tmp_path / "home", llm, phases=("P1",))
    run = m.start("rb", "rooms")
    m.wait(run)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "The draft is not consistent" in html and "REQ-099" in html
    assert 'value="revise"' in html and 'value="reject"' in html


@pytest.mark.req("ENV-21", "ENV-06", "ENV-24")
def test_design_gate_shows_diagram_tabs_and_element_traces(tmp_path):
    from tests.fakes_design import ALL
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("rb", "rooms")
    m.wait(run)
    m.resume(run, {"action": "approve"})
    m.wait(run)
    c = TestClient(create_app(m))
    panel = c.get(f"/runs/{run}/panel").text
    assert "REQ-777" in panel, "dropped references are shown"
    assert 'data-item="use_case"' in panel and "Edit PlantUML source" in panel and "@startuml" in panel
    for title in ["Use cases", "Domain model", "Design classes", "Booking lifecycle", "Book room", "Deployment"]:
        assert title in panel, title
    for group in ["Scenarios", "Structure", "Behaviour", "Architecture"]:
        assert f'review-group">{group}' in panel, group
    d = c.get(f"/runs/{run}/diagram", params={"key": "sequence:SEQ-001"}).text
    assert "MSG-001" in d  # SVG link, or the PlantUML source when no jar is installed
    el = c.get(f"/runs/{run}/element/UC-001").text
    assert "Book room" in el and "REQ-001" in el and "SEQ-001" in el, "up to requirements, down to the sequence"
    op = c.get(f"/runs/{run}/element/OP-002").text
    assert "book" in op and "REQ-002" in op and "part of" in op and "BookingService" in op
    assert c.get(f"/runs/{run}/element/CLS-999").status_code == 404


@pytest.mark.req("ENV-31", "ENV-06")
def test_code_gate_shows_checks_and_trace_ids_link_back_to_the_design(tmp_path):
    from tests.orchestrator.test_p4_flow import at_p4_gate
    m, run, view, _ = at_p4_gate(tmp_path)
    c = TestClient(create_app(m))
    panel = c.get(f"/runs/{run}/panel").text
    assert "Code — review one file at a time" in panel and "drift 0" in panel and "BookingService.list_bookings" in panel
    assert 'data-item="app/booking_service.py"' in panel and "Approve this file" in panel
    assert panel.index('data-show="app/booking_status.py"') < panel.index('data-show="app/booking.py"') \
        < panel.index('data-show="app/booking_service.py"') < panel.index('data-show="app/main.py"'), "reading order"
    code = c.get(f"/runs/{run}/code", params={"path": "app/booking_service.py"}).text
    assert '<a href="#OP-002" class="id">OP-002</a>' in code, "trace IDs in code are links into the design"
    assert '<span class="t-k">def</span>' in code and 'class="t-nf"' in code, "syntax colours"
    assert "&lt;" not in code or "<script" not in code
    assert c.get(f"/runs/{run}/code", params={"path": "../../model/model.json"}).status_code == 404


@pytest.mark.req("ENV-41", "ENV-04")
def test_p5_gate_shows_results_per_requirement_with_oracles(tmp_path):
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Tests — review one requirement at a time" in html and "1 passed · 1 failed · 0 error(s) of 2 test(s)" in html
    assert "st-fail" in html and "NotImplementedError" in html, "the failure reason is one click away"
    assert "Given a free room, when a student books 3 h" in html, "every test shows its oracle"
    assert "Untested (no acceptance criteria)" in html and 'data-item="test_req_002.py"' in html
    c = TestClient(create_app(m)).get(f"/runs/{run}/code", params={"area": "tests", "path": "test_req_002.py"}).text
    assert "TST-002" in c and 'class="t-k"' in c, "the test module, highlighted"


@pytest.mark.req("ENV-41", "ENV-42", "ENV-02")
def test_a_red_p5_gate_offers_no_approval_and_a_wrong_test_is_removed_with_its_reason(tmp_path):
    """Live run 2026-12-03: "Approve all tests" shipped 33 failing tests. A red gate has no approve button; the
    form under a failing test sends the test and the reason, and the removal is listed with it."""
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, view, _ = at_p5_gate(tmp_path)
    client = TestClient(create_app(m))
    html = client.get(f"/runs/{run}/panel").text
    assert 'value="approve">Approve all tests' not in html and "1 failing — not approvable" in html
    assert 'name="test" value="TST-001"' in html and 'value="drop_test">Remove TST-001' in html
    assert 'name="test" value="TST-002"' not in html, "a passing test offers no removal"
    r = client.post(f"/runs/{run}/resume", params={"checkpoint": view.checkpoint}, data={"action": "approve"})
    assert r.status_code == 409, "not offered, so refused"
    r = client.post(f"/runs/{run}/resume", params={"checkpoint": view.checkpoint}, data={
        "action": "drop_test", "item": "test_req_001.py", "test": "TST-001", "reason": "out of scope for the demo"})
    assert r.status_code == 200
    view = to_gate(m, run, "P5")
    assert [d["id"] for d in view.gate["dropped"]] == ["TST-001"] and "approve" in view.gate["options"]
    html = client.get(f"/runs/{run}/panel").text
    assert "1 test(s) removed as wrong" in html and "out of scope for the demo" in html
    assert 'value="approve">Approve all tests' in html


@pytest.mark.req("ENV-42", "ENV-04", "NFR-06")
def test_p5_gate_explains_what_the_automatic_repair_tried_and_lists_the_repaired_code(tmp_path, monkeypatch):
    from tests.fakes_code import SERVICE
    from tests.orchestrator.test_p5_flow import failing_p5
    m, run, _, _ = failing_p5(tmp_path, monkeypatch, repaired=SERVICE)  # stops: three rounds used
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Automatic repair: 3 round(s) of at most 3" in html and "3 automatic repair round(s) used" in html


@pytest.mark.req("ENV-42", "ENV-04", "NFR-06")
def test_p6_gate_lists_each_repair_round_with_its_groups_and_why_it_stopped(tmp_path, monkeypatch):
    from tests.orchestrator.test_p6_flow import at_failing_p6
    m, run, _, _ = at_failing_p6(tmp_path, monkeypatch, repairable=False)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Repair round 1" in html and "main.py raises on start" in html and "03-code/app/main.py" in html
    assert "The automatic repair stopped: 3 automatic repair round(s) used" in html and "Repair again" in html
    assert "Approve deployment" not in html


@pytest.mark.req("ENV-51", "ENV-04")
def test_p6_gate_shows_checks_and_the_traced_files(tmp_path):
    from tests.orchestrator.test_p6_flow import at_p6_gate
    m, run, _ = at_p6_gate(tmp_path)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Deployment — review and approve" in html and "✓ CLI answers --help" in html
    assert "Try the app" in html and "command-line app" in html and "python3 -m app.main --help" in html
    import re as _re
    cd = _re.search(r'cd "([^"]+)"', html).group(1)
    assert cd.startswith("/") and cd.endswith("/03-code"), "an absolute path: works from any folder (Number Guess run)"
    assert "05-deploy/Dockerfile" in html and "# trace: ART-001, NOD-002" in html


@pytest.mark.req("ENV-02", "ENV-04")
def test_phase_bar_follows_the_run_on_every_panel_refresh(tmp_path):
    """Live use 2026-11-16: the bar was rendered once on page load and still said P1 at the code gate."""
    import re
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    bar = re.search(r'<nav id="stepper"[^>]*hx-swap-oob="true".*?</nav>', html, re.S)
    assert bar, "the panel response re-sends the phase bar out-of-band"
    assert re.search(r'class="phase current"[^>]*data-phase="P5"[^>]*aria-current="step"', bar.group(0)), "P5 is current"
    for done in ("P1", "P2", "P4"):
        assert re.search(rf'class="phase done"[^>]*data-phase="{done}"', bar.group(0)), f"{done} is marked done"


@pytest.mark.req("ENV-02", "ENV-05")
def test_a_second_click_never_answers_the_next_gate(ui):
    """Review 2026-11-19: a double click on "approve" could approve the *next* gate unseen (or hit a 500 when
    the run was already working)."""
    import re
    m, c = ui
    run = c.post("/runs", data={"name": "rb", "description": "Students book rooms."},
                 follow_redirects=False).headers["location"].rsplit("/", 1)[-1]
    m.wait(run)
    url = re.search(r'hx-post="(/runs/[^"]+/resume\?checkpoint=[^"]+)"', c.get(f"/runs/{run}/panel").text).group(1)
    assert c.post(url, data={"action": "skip"}).status_code == 200
    m.wait(run)
    assert m.view(run).gate["gate"] == "P1"
    second = c.post(url, data={"action": "approve"})  # the same button again, now that P1 is open
    assert second.status_code == 409 and "already answered" in second.text
    assert m.view(run).status == "waiting" and m.view(run).gate["gate"] == "P1", "P1 was not approved unseen"


@pytest.mark.req("ENV-60", "ENV-61", "ENV-62")
def test_a_change_request_from_the_code_gate_shows_what_became_suspect(tmp_path):
    import re
    from tests.orchestrator.test_change_request import at
    m, run, _ = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4"))
    m.wait(run)
    c = TestClient(create_app(m))
    panel = c.get(f"/runs/{run}/panel").text
    assert "Ask for a change" in panel and '<option value="REQ-002">' in panel and '<option value="class">' in panel
    url = re.search(r'hx-post="(/runs/[^"]+/resume\?checkpoint=[^"]+)"', panel).group(1)
    r = c.post(url, data={"action": "change_earlier", "target": "REQ-002", "feedback": "The limit is 3 h"})
    assert r.status_code == 200
    m.wait(run)
    panel = c.get(f"/runs/{run}/panel").text
    assert "Requirements — review one at a time" in panel, "back to the earliest phase that changed"
    assert "change request: The limit is 3 h" in panel and "Booking lasts at most 3 h" in panel


@pytest.mark.req("ENV-60", "ENV-03")
def test_tickets_are_opened_and_shown_after_deployment(tmp_path):
    import re
    from tests.orchestrator.test_tickets import deployed
    m, run, _, _ = deployed(tmp_path)
    c = TestClient(create_app(m))
    panel = c.get(f"/runs/{run}/panel").text
    assert "Deployed and running" in panel and "Open a ticket" in panel and "No tickets yet." in panel
    assert '<option value="app/booking.py">' in panel and '<option value="REQ-002">' in panel
    url = re.search(r'hx-post="(/runs/[^"]+/resume\?checkpoint=[^"]+)"', panel).group(1)
    c.post(url, data={"action": "open_ticket", "kind": "bug", "target": "REQ-002",
                      "feedback": "A booking of 3 h is accepted"})
    to_gate(m, run, "P7")
    panel = c.get(f"/runs/{run}/panel").text
    assert "CR-001" in panel and "A booking of 3 h is accepted" in panel and "Work on CR-001" in panel


@pytest.mark.req("ENV-60", "ENV-03")
def test_a_fixed_ticket_says_what_was_checked_not_that_it_was_verified():
    # "verified" would claim a proof; a passing regression test is a check (glossary: Check)
    from env.orchestrator.tickets import OPEN_STATES
    from env.ui.app import ticket_state
    assert ticket_state("verified") == "fixed · tests pass"
    assert ticket_state("cannot_reproduce") == "cannot reproduce"
    assert all("verif" not in ticket_state(s) for s in OPEN_STATES + ("closed", "rejected", "cannot_reproduce"))


@pytest.mark.req("ENV-60", "ENV-61", "ENV-03")
def test_a_change_set_shows_its_ticket_and_only_the_marked_items(tmp_path):
    from tests.orchestrator.test_tickets import GROUPS_3H, deployed
    m, run, _, _ = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P1")
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Working on <span class=\"id\">CR-001</span>" in panel and "Groups book rooms" in panel
    assert "mark-changed" in panel and "mark-new" in panel and "CR-001 · changed" in panel
    start = panel.index('class="review-nav"')
    nav = panel[start:panel.index("</nav>", start)]
    assert "unchanged</summary>" in nav, "approved, unmarked requirements are collapsed"
    assert nav.index("Booking lasts at most 3 h") < nav.index("unchanged</summary>") < nav.index("Book a room")




@pytest.mark.req("ENV-24", "ENV-03")
def test_a_consistency_finding_is_shown_on_its_diagram_with_accept(tmp_path):
    from tests.fakes_design import ALL
    from tests.orchestrator.test_lean_flow import CONTRADICTION  # the sequence answers book() with a Room: L6
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL,
                                     "design.all": [CONTRADICTION]})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("rb", "rooms")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P2")
    item = next(i for i in view.gate["items"] if i.get("findings"))
    f = item["findings"][0]
    assert f["rule"] == "L6", "shown on its diagram; it informs and does not block (ADR 0035)"
    client = TestClient(create_app(m))
    panel = client.get(f"/runs/{run}/panel").text
    assert "Consistency L6:" in panel and 'value="accept_finding"' in panel
    # the button's form, as the browser sends it (2026-12-03: the finding was dropped, so accepting always failed)
    r = client.post(f"/runs/{run}/resume", params={"checkpoint": view.checkpoint},
                    data={"action": "accept_finding", "item": item["key"], "finding": f["key"],
                          "feedback": "the arrow answers the actor"})
    assert r.status_code == 200
    view = to_gate(m, run, "P2")
    item = next(i for i in view.gate["items"] if i["key"] == item["key"])
    assert f["key"] not in {x["key"] for x in item.get("findings", [])}, "the finding is accepted"


@pytest.mark.req("ENV-23", "ENV-03", "ENV-06")
def test_p3_gate_lists_the_findings_to_tick_and_applies_the_ticked_ones(tmp_path):
    import re
    from tests.orchestrator.test_p3_flow import APPLY, FINDINGS, NONE, at_p3
    m, run, _, _ = at_p3(tmp_path, {"design.critique": [FINDINGS, NONE], **APPLY})
    c = TestClient(create_app(m))
    panel = c.get(f"/runs/{run}/panel").text
    assert "Design review" in panel and "round 1" in panel
    assert 'name="finding" value="F1"' in panel and 'name="finding" value="F2"' in panel
    assert "unclear responsibility" in panel and 'href="#CLS-003"' in panel and "cancel_booking" in panel
    assert re.search(r'data-phase="P3"[^>]*aria-current="step"', panel), "the phase bar shows P3"
    url = re.search(r'hx-post="(/runs/[^"]+/resume\?checkpoint=[^"]+)"', panel).group(1)
    c.post(url, data={"action": "apply", "finding": ["F1"], "feedback": "small"})
    v = to_gate(m, run, "P2")
    assert any(i["status"] != "approved" for i in v.gate["items"]), "F1 was applied and goes to review"


@pytest.mark.req("ENV-05", "ENV-60")
def test_cost_is_shown_per_phase_for_the_run_and_for_the_ticket_being_worked_on(tmp_path):
    import re
    from tests.orchestrator.test_tickets import GROUPS_3H, deployed
    m, run, _, _ = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P1")
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    stepper = panel[:panel.index("</nav>")]
    assert re.search(r"P1 Requirements</span>\s*<span class=\"pstate\">[^<]*<small class=\"cost\" title=\"\d+ LLM call\(s\)"
                     r"[^\"]*\">[\d.]+k? tok · \$[\d.]+", stepper), "every phase that called the LLM shows its cost"
    assert "Run: " in stepper
    banner = panel[panel.index("Working on"):]
    assert re.search(r"so far [\d.]+k? tok · \$[\d.]+", banner[:600]), "the ticket's own cost"


@pytest.mark.req("ENV-05")
def test_cost_labels_round_small_amounts_without_hiding_them():
    from env.ui.app import cost_view
    u = {"phases": {"P2": {"calls": 3, "cached": 1, "prompt_tokens": 120_000, "completion_tokens": 8_000}},
         "tickets": {}, "total": {"calls": 3, "cached": 1, "prompt_tokens": 120_000, "completion_tokens": 8_000}}
    p2 = cost_view(u, 0.02, 0.20)["phases"]["P2"]
    assert p2["label"] == "128.0k tok · $0.0040 · partly replayed"
    assert "3 LLM call(s), 1 replayed from the cache" in p2["title"]
    big = cost_view({**u, "phases": {"P4": {**u["total"], "cached": 0, "prompt_tokens": 2_500_000}}}, 1.0, 2.0)["phases"]["P4"]
    assert big["label"] == "2.51M tok · $2.52"
    replay = cost_view({**u, "phases": {"P5": {**u["total"], "cached": 3}}}, 0.02, 0.20)["phases"]["P5"]
    assert replay["label"].endswith(" · replayed"), "a replayed demo says so instead of showing $0"


@pytest.mark.req("ENV-60", "ENV-62", "ENV-03")
def test_a_closed_ticket_offers_undo_and_an_undone_one_says_so(tmp_path):
    from tests.fakes_code import WORKING_SERVICE, using
    from tests.orchestrator.test_tickets import deployed, forward
    m, run, _, _ = deployed(tmp_path)
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "cancel() must log the reason"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    with using(WORKING_SERVICE):
        forward(m, run)
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert 'value="undo_ticket"' in panel and "Undo CR-001" in panel and "hx-confirm=" in panel
    m.resume(run, {"action": "undo_ticket", "item": "CR-001"})
    with using(WORKING_SERVICE):
        forward(m, run)
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "undone · change set reverted" in panel and "Undo CR-001" not in panel


@pytest.mark.req("ENV-02", "ENV-04")
def test_sidebar_shows_the_current_phase_done_phases_and_locks_the_rest(tmp_path):
    import re
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    page = TestClient(create_app(m)).get(f"/runs/{run}").text
    nav = page[page.index('<nav id="stepper"'):page.index("</nav>")]
    current = re.search(r'<button[^>]*data-phase="P5"[^>]*>', nav).group(0)
    assert "current" in current and "data-live" in current and "hx-get" not in current, "P5 returns to the live gate"
    assert "waiting for you" in nav
    p2 = re.search(r'<button[^>]*data-phase="P2"[^>]*>', nav).group(0)
    assert "done" in p2 and f'hx-get="/runs/{run}/phase/P2"' in p2 and 'hx-target="#browse"' in p2
    for locked in ("P6", "P7"):
        b = re.search(rf'<button[^>]*data-phase="{locked}"[^>]*>', nav).group(0)
        assert "disabled" in b and "hx-get" not in b, f"{locked} is not reached yet"


@pytest.mark.req("ENV-02")
def test_action_bar_buttons_submit_the_form_of_their_item(tmp_path):
    """The bar sits outside the viewer; each button names its form with form="…", and that form carries the
    item key, so approving in the bar approves exactly the item shown."""
    import re
    from tests.orchestrator.test_p4_flow import at_p4_gate
    m, run, view, _ = at_p4_gate(tmp_path)
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    bar = panel[panel.index('<footer class="actionbar">'):]
    groups = re.findall(r'<div class="bar-group" data-bar="([^"]+)"([^>]*)>(.*?)</div>', bar, re.S)
    assert {g[0] for g in groups} == {i["key"] for i in view.gate["items"]}
    assert sum(" hidden" not in attrs for _, attrs, _ in groups) == 1, "only the shown item's buttons are visible"
    for key, _, body in groups:
        fid = re.search(r'type="submit" form="([^"]+)"[^>]*value="approve_item"', body).group(1)
        form = re.search(rf'<form id="{fid}" hx-post="/runs/{run}/resume\?checkpoint=[^"]+"[^>]*>(.*?)</form>', panel, re.S)
        assert form, f"the form of {key} exists"
        assert f'name="item" value="{key}"' in form.group(1)
        assert re.fullmatch(r"[A-Za-z0-9_-]+", fid), "a valid CSS id (htmx looks it up with #id)"
    assert 'form="phase-form" class="secondary" name="action" value="approve"' in bar
    assert re.search(r'<form id="phase-form" hx-post="[^"]+"[^>]*>\s*<textarea name="feedback"', panel)


@pytest.mark.req("ENV-02")
def test_p3_and_p6_keep_every_field_in_one_form_with_the_bar(tmp_path):
    from tests.orchestrator.test_p6_flow import at_p6_gate
    m, run, _ = at_p6_gate(tmp_path)
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    bar = html[html.index('<footer class="actionbar">'):]
    assert '<form class="bar-form" hx-post="/runs/' in bar and 'value="approve"' in bar and 'value="reject"' in bar


@pytest.mark.req("ENV-06", "ENV-21", "ENV-02")
def test_an_earlier_phase_can_be_browsed_read_only(tmp_path):
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    c = TestClient(create_app(m))
    p1 = c.get(f"/runs/{run}/phase/P1").text
    assert "Viewing P1 Requirements · read-only" in p1 and "Back to the live P5 gate" in p1
    assert "REQ-001" in p1 and "Booking lasts at most 2 h" in p1 and "Given" in p1
    assert "hx-post" not in p1 and 'value="approve' not in p1, "nothing in a browsed phase changes the run"
    p2 = c.get(f"/runs/{run}/phase/P2").text
    assert 'id="diagram-browse"' in p2 and 'hx-target="#diagram-browse"' in p2, "own ids next to the live panel"
    assert f"/runs/{run}/diagram?key=" in p2 and 'class="design" data-rid' in p2 and 'id="element"' in p2
    p4 = c.get(f"/runs/{run}/phase/P4").text
    assert "app/booking_service.py" in p4 and 'id="codefile-browse"' in p4 and "hx-post" not in p4
    assert c.get(f"/runs/{run}/phase/P5").status_code == 200, "the current phase can be looked at too"
    assert c.get(f"/runs/{run}/phase/P6").status_code == 409, "a phase not reached yet is refused"
    assert c.get(f"/runs/{run}/phase/P9").status_code == 404
    assert c.get("/runs/nope/phase/P1").status_code == 404


@pytest.mark.req("ENV-06", "ENV-04")
def test_tests_deployment_and_tickets_can_be_browsed_after_deployment(tmp_path):
    from tests.orchestrator.test_tickets import deployed
    m, run, _, _ = deployed(tmp_path)
    c = TestClient(create_app(m))
    p5 = c.get(f"/runs/{run}/phase/P5").text
    assert "passed" in p5 and "REQ-001" in p5 and "chip st-" in p5, "results per requirement"
    p6 = c.get(f"/runs/{run}/phase/P6").text
    assert "05-deploy/Dockerfile" in p6 and "# trace:" in p6 and 'class="checks"' in p6
    p7 = c.get(f"/runs/{run}/phase/P7").text
    assert "No tickets yet." in p7 and "Back to the live P7 gate" in p7


@pytest.mark.req("ENV-23", "ENV-06")
def test_p3_findings_can_be_browsed_without_checkboxes(tmp_path):
    from tests.orchestrator.test_p3_flow import FINDINGS, NONE, at_p3
    m, run, _, _ = at_p3(tmp_path, {"design.critique": [FINDINGS, NONE]})
    html = TestClient(create_app(m)).get(f"/runs/{run}/phase/P3").text
    assert "F1" in html and "unclear responsibility" in html and 'href="#CLS-003"' in html
    assert 'type="checkbox"' not in html


@pytest.mark.req("NFR-03", "ENV-04")
def test_the_header_switches_between_the_models_whose_provider_has_a_key(tmp_path):
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    llm = LLMClient(LLMConfig(api_key="sk-or", anthropic_api_key="sk-ant", mode="replay-strict",
                              cache_path=tmp_path / "l.sqlite"))
    c = TestClient(create_app(RunManager(tmp_path / "home", llm, phases=("P1",))))
    page = c.get("/").text
    assert 'action="/llm/model"' in page and "Claude Opus 5.5" in page and "DeepSeek V4.1 Flash (lab key)" in page
    assert "GPT-5" not in page, "no OpenAI key, not offered"
    assert "sk-ant" not in page and "sk-or" not in page, "keys never reach the page"
    r = c.post("/llm/model", data={"model": "anthropic:claude-sonnet-5-5", "back": "/"}, follow_redirects=False)
    assert r.status_code == 303 and llm.config.model == "anthropic:claude-sonnet-5-5"
    assert c.post("/llm/model", data={"model": "openai:gpt-5"}).status_code == 400
    assert llm.config.model == "anthropic:claude-sonnet-5-5", "a refused switch changes nothing"
    r = c.post("/llm/model", data={"model": "deepseek/deepseek-v4.1-flash-1017", "back": "//evil.example"},
               follow_redirects=False)
    assert r.headers["location"] == "/", "no redirect to another site"


@pytest.mark.req("ENV-13", "ENV-11")
def test_an_adapted_requirement_shows_what_was_asked_and_what_is_built(tmp_path):
    from tests.agents.test_requirements_platform import ADAPTED
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [ADAPTED]})
    m = RunManager(tmp_path / "home", llm, phases=("P1",))
    run = m.start("todo", "A to-do app; tasks persist in localStorage.")
    view = to_gate(m, run, "P1.questions")  # the deterministic platform question, although the model had none
    assert view.gate["questions"][0]["question"].startswith("I can only build")
    m.resume(run, {"action": "skip"})
    to_gate(m, run, "P1")
    html = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert 'class="chip flag adapted">adapted<' in html
    assert "Adapted to what this environment can build" in html and "Built instead:" in html


def _loaders_without_own_target(html: str) -> list[str]:
    """Elements that load themselves (hx-get, hx-trigger with `load`) inside an ancestor with hx-target but without a
    hx-target of their own: htmx inherits the ancestor's target, so the response replaces the ancestor's target."""
    from html.parser import HTMLParser
    void = {"input", "br", "img", "meta", "link", "hr", "source", "col", "area", "base", "wbr", "embed", "track"}
    bad, stack = [], []

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            inherited = any(t for _, t in stack)
            if "hx-get" in a and "load" in (a.get("hx-trigger") or "") and "hx-target" not in a and inherited:
                bad.append(f"<{tag} hx-get={a['hx-get']}>")
            if tag not in void:
                stack.append((tag, a.get("hx-target")))

        def handle_endtag(self, tag):
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    del stack[i:]
                    break
    P().feed(html)
    return bad


@pytest.mark.req("ENV-05", "ENV-60")
def test_a_diagram_or_code_view_that_loads_itself_never_replaces_the_gate(tmp_path):
    """Live run 2026-12-04 (Kaffeekasse): at P3 the diagram box loaded itself with hx-get but no hx-target, inherited
    the form's hx-target="#panel", and the first diagram replaced the whole review — findings and buttons gone."""
    from tests.orchestrator.test_p3_flow import APPLY, FINDINGS, NONE, at_p3
    from tests.orchestrator.test_p6_flow import at_p6_gate
    m, run, _, _ = at_p3(tmp_path / "p3", {"design.critique": [FINDINGS, NONE], **APPLY})
    p3 = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert 'hx-get="/runs/' in p3 and "diagram?key=" in p3, "the P3 gate shows the design"
    m6, run6, _ = at_p6_gate(tmp_path / "p6")
    p6 = TestClient(create_app(m6)).get(f"/runs/{run6}/panel").text
    assert _loaders_without_own_target(p3) == [] and _loaders_without_own_target(p6) == []


@pytest.mark.req("ENV-02", "ENV-23")
def test_the_phase_bar_never_ticks_a_refinement_that_did_not_run():
    """2026-12-05: room booking showed "P3 done" although the critic never ran (first-design ticket bug)."""
    from types import SimpleNamespace
    from env.ui.app import phase_nav
    bar = lambda **v: {p["code"]: p for p in phase_nav(SimpleNamespace(status="waiting", values=v))}
    skipped = bar(phase="P5", design_commit="a", code_commit="b")["P3"]
    assert skipped["skipped"] and not skipped["done"] and skipped["browsable"]
    ran = bar(phase="P5", design_commit="a", p3_done=True, code_commit="b")["P3"]
    assert ran["done"] and not ran["skipped"]


@pytest.mark.req("ENV-02", "ENV-04", "C5")
def test_long_lists_show_one_line_per_item_and_open_on_click(tmp_path):
    """2026-12-05 review: requirements and tests were one long page. Each is a fold with its title; a requirement
    opens with its traces, a test fold with its tests; the seeded-fault box is gone."""
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    c = TestClient(create_app(m))
    p1 = c.get(f"/runs/{run}/phase/P1").text
    assert '<details class="fold req-fold" id="REQ-001">' in p1 and "/element/REQ-001?compact=1" in p1
    traces = c.get(f"/runs/{run}/element/REQ-001?compact=1").text
    assert "Traces down" not in traces and "<li" in traces, "only the trace list, no repeated heading"
    p5 = c.get(f"/runs/{run}/panel").text
    assert 'class="test-folds"' in p5 and "seeded faults" not in p5


@pytest.mark.req("ENV-02", "ENV-21")
def test_sequence_diagrams_sit_under_the_use_case_tab(tmp_path):
    """2026-12-05 review: one top-level tab per sequence made the design tabs a wall. Sequences realise use
    cases, so they are listed under the "Use cases" tab, not beside it."""
    import re
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    html = TestClient(create_app(m)).get(f"/runs/{run}/phase/P2").text
    main = re.search(r'<nav class="tabs">(.*?)</nav>', html, re.S).group(1)
    sub = re.search(r'<nav class="tabs sub" data-sub="uc".*?>(.*?)</nav>', html, re.S).group(1)
    assert "sequence%3A" not in main and "key=use_case" in main
    assert "key=use_case" in sub and "sequence%3A" in sub


@pytest.mark.req("ENV-02", "ENV-21")
def test_the_use_case_tab_comes_last_and_its_sequences_start_closed(tmp_path):
    import re
    from tests.orchestrator.test_p5_flow import at_p5_gate
    m, run, _, _ = at_p5_gate(tmp_path)
    html = TestClient(create_app(m)).get(f"/runs/{run}/phase/P2").text
    keys = re.findall(r'diagram\?key=([^"&]+)"', re.search(r'<nav class="tabs">(.*?)</nav>', html, re.S).group(1))
    assert keys[-1] == "use_case" and keys[0] != "use_case"
    assert re.search(r'<nav class="tabs sub" data-sub="uc" hidden>', html), "the sequence row opens with its tab"


@pytest.mark.req("ENV-02")
def test_script_and_style_urls_change_when_the_files_change(ui):
    """2026-12-05: after a UI update the browser kept the old app.js; the new CSS hid the sequence row and the
    old script could not open it."""
    import re
    m, c = ui
    html = c.get("/").text
    assert re.search(r'/static/app\.js\?v=\d+', html) and re.search(r'/static/app\.css\?v=\d+', html)


@pytest.mark.req("ENV-60", "ENV-61", "C2", "C5")
def test_a_ticket_shows_what_happened_phase_by_phase_and_what_it_changed(tmp_path):
    """2026-12-05 review: a ticket card said only its state. It now tells its story — the phases it went
    through with the agents that worked — and what it changed, each ID leading to its traces. The button that
    opens a ticket sits in the form where it is described; working on it stays a second click."""
    from tests.orchestrator.test_tickets import GROUPS_3H, deployed
    m, run, _, _ = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    p7 = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    form = p7[p7.index('<form id="open-ticket"'):p7.index("</form>", p7.index('<form id="open-ticket"'))]
    assert 'value="open_ticket"' in form, "the button is in the form"
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    assert to_gate(m, run, "P7").gate["gate"] == "P7", "opening records the ticket; nothing starts yet"
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P1")
    assert any(e.get("ticket") == "CR-001" for e in m.events(run)), "the work is stamped with its ticket"
    html = TestClient(create_app(m)).get(f"/runs/{run}/phase/P7").text
    assert "What happened" in html and '<span class="id">P1</span> <strong>Requirements</strong>' in html
    assert "RequirementsAgent" in html[html.index("What happened"):]
    assert "What changed" in html and 'data-el="REQ-' in html and 'id="element"' in html


@pytest.mark.req("ENV-60", "C5")
def test_an_old_run_without_stamps_tells_the_story_from_the_ticket_window():
    from env.ui.app import ticket_story
    ev = [{"ts": "2026-12-03T10:00:00", "agent": "orchestrator", "phase": "P7", "msg": "before", "level": "info"},
          {"ts": "2026-12-03T10:01:00", "agent": "DesignAgent", "phase": "P2", "msg": "revised", "level": "info"},
          {"ts": "2026-12-03T10:02:00", "agent": "CodeAgent", "phase": "P4", "msg": "changed a.py", "level": "info"},
          {"ts": "2026-12-03T10:09:00", "agent": "orchestrator", "phase": "P7", "msg": "after", "level": "info"}]
    t = {"id": "CR-001", "history": [{"ts": "2026-12-03T10:00:30", "state": "fixing"},
                                     {"ts": "2026-12-03T10:05:00", "state": "closed"}]}
    assert [(s["phase"], s["agents"]) for s in ticket_story(ev, t)] == [("P2", ["DesignAgent"]), ("P4", ["CodeAgent"])]


@pytest.mark.req("ENV-02", "ENV-61")
def test_an_impact_line_is_not_shown_as_a_warning():
    """2026-12-05: every "Impact of …: 10 file(s) to re-check" was yellow, as if something had gone wrong."""
    from pathlib import Path
    from jinja2 import Environment, FileSystemLoader
    import env.ui as ui
    t = Environment(loader=FileSystemLoader(Path(ui.__file__).parent / "templates")).get_template("_event.html")
    e = {"agent": "orchestrator", "phase": "P2", "ts": "2026-12-05T00:08:08", "level": "warning", "kind": "impact",
         "msg": "Impact of update of Domain model: 3 approved element(s), 10 file(s)"}
    assert 'class="info"' in t.render(e=e) and 'class="warning"' not in t.render(e=e)
    assert 'class="warning"' in t.render(e={**e, "kind": "activity"}), "real warnings stay yellow"


@pytest.mark.req("ENV-60", "ENV-61", "C2")
def test_a_requirement_ticket_tells_p1_then_p2_without_jumping_back(tmp_path):
    """2026-12-05: a ticket's story read "P1 → P2 → P1 → P2": the impact was logged under P2 before the P1
    commit line, so the requirements seemed to be visited twice."""
    from tests.orchestrator.test_tickets import GROUPS_3H, deployed
    from env.orchestrator import tickets as tk
    from env.artefacts.store import ArtefactStore
    from env.ui.app import ticket_story
    m, run, _, _ = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    from tests.orchestrator.test_p2_flow import approve_through
    approve_through(m, run, ("P1",))
    m.wait(run)
    t = next(r for r in tk.rows(ArtefactStore(m.view(run).values["project_root"])) if r["id"] == "CR-001")
    phases = [s["phase"] for s in ticket_story(m.events(run), t)]
    story = [e["msg"] for st in ticket_story(m.events(run), t) for e in st["events"]]
    assert any(msg.startswith("Requirements approved and committed") for msg in story), "gates and commits count too"
    assert phases.index("P2") > max(i for i, p in enumerate(phases) if p == "P1"), phases


@pytest.mark.req("ENV-21")
def test_a_diagram_opens_on_its_own_at_full_size(tmp_path):
    """Room booking run 13: the class diagram did not fit beside the traces; it opens in a tab of its own."""
    from tests.fakes_design import ALL
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("rb", "rooms")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P2")
    c = TestClient(create_app(m))
    assert f'href="/runs/{run}/diagram.svg?key=class"' in c.get(f"/runs/{run}/diagram", params={"key": "class"}).text
    r = c.get(f"/runs/{run}/diagram.svg", params={"key": "class"})
    assert r.status_code in (200, 500)  # 500 only without a PlantUML jar
    assert c.get(f"/runs/{run}/diagram.svg", params={"key": "nope"}).status_code == 404


@pytest.mark.req("ENV-23", "ENV-06")
def test_a_browsed_p3_shows_which_findings_were_applied_and_by_which_ticket():
    """Room booking run 13: all eight findings were applied in CR-001, the P3 page listed them as if still open."""
    from env.artefacts.model import ChangeRequest, ProjectModel, TicketEvent
    from env.ui.app import p3_outcomes
    m = ProjectModel.empty("rb")
    m.changes["CR-001"] = ChangeRequest(id="CR-001", name="Apply", text="Apply these findings", kind="design", history=[
        TicketEvent(ts="t", state="fixing", note="P3 round 1: findings F1, F3")])
    out = p3_outcomes([{"key": "F1"}, {"key": "F2"}, {"key": "F3"}], m, 1)
    assert [f["applied"] for f in out] == ["CR-001", None, "CR-001"]
    # room booking film: CR-003's own round 1 was shown as "applied in CR-001" — the numbering restarts per ticket
    # and the shown rounds are the latest P3 pass, so the latest ticket that applied that round is the one
    m.changes["CR-003"] = ChangeRequest(id="CR-003", name="Req", text="capacity", kind="requirement", history=[
        TicketEvent(ts="t", state="fixing", note="P3 round 1: findings F1, F2")])
    out = p3_outcomes([{"key": "F1"}, {"key": "F2"}, {"key": "F3"}], m, 1)
    assert [f["applied"] for f in out] == ["CR-003", "CR-003", None]


@pytest.mark.req("ENV-06")
def test_the_flow_strip_shows_how_a_change_is_handled_step_by_step():
    """For the video: the run page says what the system does (triage → traces → design → checks), not only that
    "agents are working"."""
    from env.ui.app import flow_steps
    ev = [{"agent": "developer", "phase": "P7", "msg": "Ticket CR-002: rooms need a projector flag"},
          {"agent": "ChangeAnalyst", "phase": "P7", "msg": "CR-002 is a requirement change"},
          {"agent": "orchestrator", "phase": "P7", "kind": "impact", "msg": "Impact of CR-002: 3 element(s)"},
          {"agent": "DesignAgent", "phase": "P2", "msg": "Revising the design"},
          {"agent": "DesignAgent", "phase": "P2", "msg": "Design classes: 2 element(s) changed"},
          {"agent": "orchestrator", "phase": "P2", "msg": "internal bookkeeping"}]
    f = flow_steps(ev, "running")
    assert [s["title"] for s in f["steps"]] == ["You", "Triage", "Impact via traces", "Design"], "repeats merge"
    assert f["steps"][-1].get("active") and not f["steps"][0].get("active")
    assert f["now"]["msg"] == "internal bookkeeping"
    waiting = flow_steps(ev, "waiting")
    assert waiting["waiting"] and not any(s.get("active") for s in waiting["steps"])
    assert len(flow_steps(ev * 3, "running", keep=4)["steps"]) == 4


@pytest.mark.req("ENV-06", "NFR-06")
def test_the_question_round_label_shows_the_real_limit():
    """Room booking film: "round 3 of 2" — the label said 2, the code allows MAX_ROUNDS question rounds."""
    from pathlib import Path
    from env.agents.requirements import MAX_ROUNDS
    src = Path("src/env/ui/templates/_panel.html").read_text()
    assert "of 2</span>" not in src and "gate.max_rounds" in src
    assert '"max_rounds": MAX_QUESTION_ROUNDS' in Path("src/env/orchestrator/graph.py").read_text() and MAX_ROUNDS >= 2


@pytest.mark.req("ENV-23", "ENV-06")
def test_the_p3_template_lists_every_round_with_its_applied_findings():
    """Room booking film: round 2 had no findings, so the page showed none — the seven applied in round 1 vanished."""
    from env.ui.app import create_app  # noqa: F401  (the template is rendered by the app's environment)
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader("src/env/ui/templates"))
    html = env.get_template("_phase_view.html").render(
        code="P3", rid="r", p3_rounds=[(1, [{"key": "F1", "kind": "naming", "why": "w", "applied": "CR-001"},
                                            {"key": "F2", "kind": "naming", "why": "w", "applied": None}]), (2, [])],
        view={}, label="P3")
    assert "Round 1 · 1 of 2 applied" in html and "applied in CR-001" in html and "left as it is" in html
    assert "Round 2" in html and "considered the design sound" in html
