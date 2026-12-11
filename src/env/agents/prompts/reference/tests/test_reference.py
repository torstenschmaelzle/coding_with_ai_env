"""Tests written the way generated tests must be: the client fixture, values from the page, the clock via app.clock."""
from datetime import datetime


def _login(c, user="demo", password="demo123"):
    return c.post("/login", data={"username": user, "password": password})


def test_page_shows_the_clock_time(client, monkeypatch):
    from app import clock
    monkeypatch.setattr(clock, "now", lambda: datetime(2030, 3, 6, 8, 0))
    assert "Today: 2030-03-06" in client.get("/").text


def test_add_item_then_see_it(client):
    _login(client)
    r = client.post("/items", data={"name": "lamp"})
    assert r.status_code == 200 and "lamp" in r.text  # redirect followed: the user sees the result


def test_name_limit_is_inclusive_and_next_value_is_rejected(client):
    _login(client)
    assert "x" * 20 in client.post("/items", data={"name": "x" * 20}).text
    assert "1 to 20 characters" in client.post("/items", data={"name": "y" * 21}).text


def test_ids_do_not_start_at_one_because_data_is_seeded(client):
    _login(client)
    page = client.post("/items", data={"name": "chair"}).text
    assert "/items/1/delete" in page and "/items/2/delete" in page  # 1 is the seeded item


def test_each_browser_sees_only_its_own_login(client, other_client):
    _login(client)
    assert "Logged in as demo" in client.get("/").text
    assert "Logged in as demo" not in other_client.get("/").text


def test_wrong_password_is_refused(client):
    assert "Wrong name or password" in _login(client, password="nope").text


def test_add_after_deleting_every_item(client):
    _login(client)
    client.post("/items/1/delete")
    r = client.post("/items", data={"name": "lamp"})
    assert r.status_code == 200 and "lamp" in r.text
