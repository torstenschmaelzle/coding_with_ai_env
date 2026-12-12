PLAYBOOK — rules learned from live runs; every rule cost a failed run. The reference app below follows all of them
and its tests pass.

1. Time comes ONLY from `app.clock`: code calls `clock.now()` / `clock.today()`; a test sets it with
   `from app import clock` and `monkeypatch.setattr(clock, "now", lambda: datetime(2030, 3, 6, 8, 0))`.
   Never `datetime.now()` in code, never patch `datetime` in a test.
2. Templates: `templates.TemplateResponse(request, "name.html", {...})` — the request FIRST. Write every template
   you render; find it with `Path(__file__).parent / "templates"`.
3. System tests use the `client` fixture (and `other_client` for a second browser). Never build a TestClient
   yourself: the app's startup (tables, seed data) would not run.
4. Real classes only. No Mock, MagicMock, fake or stub of an application class; only the clock may be replaced.
5. A page app uses GET and POST only: a browser form cannot send PUT/PATCH/DELETE (use `POST /items/{id}/delete`).
   Every action has a form on a page, and after it the user sees the result or the error ON a page.
6. Who is logged in comes from EACH request's cookie (a random token mapped to the user). Never keep the current
   user in a field shared by all requests.
7. A boundary test checks the limit and the next VALID value beyond it, breaking only the rule under test
   (30-minute slots, 2 h maximum: 2 h passes, 2 h 30 min fails; 2 h 1 min breaks the slot rule instead).
8. Seeded data exists: never assume a new item gets id 1 or that a list starts empty — read ids and values from
   the page or the response.
9. Values, field names and routes come from the routes and pages you are shown, never from a guess (a guessed
   `/tick` or a guessed time format "08:00" vs "2026-12-08T08:00" reproduces nothing).
10. A rejection: assert the message the user sees (or the 4xx status), then that nothing changed. Never expect a
   5xx, never `pytest.raises(Exception)` for input no rule rejects.
11. To check that something is NOT shown, look for the exact message the criterion names ("Logged in as demo",
   "Cell 5 is already taken"), never a single word on the whole page: other requirements put their text on the
   same page (a score line "X wins: 0" contains "wins").
12. Every test runs in a fresh EMPTY working folder, so `Path("app/game.py")` never exists. A test about the code
   itself reads a module through the module: `import inspect, app.game` then `inspect.getsource(app.game)` or
   `Path(app.game.__file__)`.
