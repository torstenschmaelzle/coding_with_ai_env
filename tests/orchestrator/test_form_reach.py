"""ENV-51: a web app whose actions have no form on any page is not usable, however green its tests are.

Room booking 2026-12-05: 137 of 137 tests passed and every page loaded, but no page had a form to pick a time or
to book a room, and editing a room was a PUT route a browser form cannot send."""
import pytest

from env.deploy.verify import form_check

ROUTES = [
    {"methods": ["GET"], "path": "/rooms", "query": ["date", "start_time"]},
    {"methods": ["POST"], "path": "/bookings", "query": []},
    {"methods": ["POST"], "path": "/bookings/{booking_id}/cancel", "query": []},
    {"methods": ["PUT"], "path": "/staff/rooms/{room_id}", "query": []},
    {"methods": ["GET"], "path": "/bookings", "query": []},  # a plain page: a link is enough, no form needed
]


def _app(tmp_path, html: str):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "pages.py").write_text(f'PAGE = f"""{html}"""\n')
    return tmp_path


@pytest.mark.req("ENV-51")
def test_actions_without_a_form_are_reported(tmp_path):
    code = _app(tmp_path, '<form method="post" action="/bookings/{b.id}/cancel"><button>Cancel</button></form>')
    check = form_check(code, ROUTES)
    assert not check.ok
    listed = check.detail.split(": ", 1)[1].split(" — ")[0].split(", ")
    assert listed == ["GET /rooms", "POST /bookings", "PUT /staff/rooms/{room_id}"]
    assert "/cancel" not in check.detail, "the cancel form exists (an f-string id counts)"


@pytest.mark.req("ENV-51")
def test_every_action_reachable_passes(tmp_path):
    code = _app(tmp_path, '''
      <form method="get" action="/rooms"><input name="date"></form>
      <form method="post" action="/bookings"><input name="room_id"></form>
      <form method="post" action="/bookings/{{ b.id }}/cancel"></form>
      <button hx-put="/staff/rooms/{room.id}">Save</button>''')
    check = form_check(code, ROUTES)
    assert check.ok, check.detail


@pytest.mark.req("ENV-51")
def test_a_put_route_needs_htmx_not_a_plain_form(tmp_path):
    """A <form method="post"> to a PUT route answers 405 in the browser."""
    code = _app(tmp_path, '<form method="get" action="/rooms"></form><form method="post" action="/bookings"></form>'
                          '<form method="post" action="/bookings/{x}/cancel"></form>'
                          '<form method="post" action="/staff/rooms/{r.id}"></form>')
    check = form_check(code, ROUTES)
    assert not check.ok and "PUT /staff/rooms/{room_id}" in check.detail
    assert "GET and POST" in check.detail


@pytest.mark.req("ENV-51")
def test_a_json_api_route_needs_no_form(tmp_path):
    """Room booking 2026-12-06: POST /bookings was the design's JSON API; people booked through /book-page."""
    code = _app(tmp_path, '<form method="post" action="/book-page"></form>')
    routes = [{"methods": ["POST"], "path": "/bookings", "query": [], "page": False},
              {"methods": ["POST"], "path": "/book-page", "query": [], "page": True}]
    assert form_check(code, routes).ok


@pytest.mark.req("ENV-51")
def test_routes_are_told_apart_by_what_they_answer(tmp_path):
    from env.deploy.verify import _route_info
    from env.deploy.render import Entry
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text(
        "from fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse, RedirectResponse\napp = FastAPI()\n"
        "@app.post('/bookings')\ndef api():\n    return {'ok': True}\n"
        "@app.get('/rooms', response_class=HTMLResponse)\ndef rooms(date: str = ''):\n    return '<p>'\n"
        "@app.post('/book-page')\ndef book():\n    return RedirectResponse('/', 303)\n")
    info = {r["path"]: r["page"] for r in _route_info(tmp_path, Entry(kind="web", run="uvicorn app.main:app"))}
    assert info == {"/bookings": False, "/rooms": True, "/book-page": True}


@pytest.mark.req("ENV-51")
def test_a_get_page_with_parameters_may_be_reached_by_a_link(tmp_path):
    """Room booking 2026-12-06: <a href="/book?room_id={{ av.room_id }}&date=…">Book</a> prefills the booking page."""
    code = _app(tmp_path, '<a href="/book?room_id={{ av.room_id }}&date={{ date }}">Book</a>'
                          '<a href="/bookings">a link does not send a POST</a>')
    routes = [{"methods": ["GET"], "path": "/book", "query": ["room_id", "date"], "page": True},
              {"methods": ["POST"], "path": "/bookings", "query": [], "page": True}]
    assert form_check(code, routes).detail.startswith("no page has a form for: POST /bookings —")
