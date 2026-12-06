"""The route list a system test is written from says how each parameter is sent: a Form field shown as a plain
`amount: float` was sent as a query parameter, and the test got 422 (run 2026-12-05)."""
import pytest

from env.testing.webapi import web_api

APP = '''
from fastapi import FastAPI, Form, Query
from pydantic import BaseModel
app = FastAPI()

class Item(BaseModel):
    name: str

@app.post("/members/{member_id}/payments")
def pay(member_id: int, amount: float = Form(...)):
    return {}

@app.get("/overview")
def overview(year: int = Query(default=2026), month: int = 1):
    return {}

@app.post("/items")
def add(item: Item):
    return {}
'''


@pytest.mark.req("ENV-40")
def test_each_route_parameter_says_how_a_client_sends_it(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(APP)
    api = web_api(tmp_path)
    assert "POST /members/{member_id}/payments  (member_id: int [path], amount: float [form field: data=])" in api
    assert "year: int [query: params=], month: int [query: params=]" in api
    assert "item: Item [JSON body: json=]" in api
