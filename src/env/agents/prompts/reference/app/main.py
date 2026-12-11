# trace: CMP-001
import secrets
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app import clock

app = FastAPI()
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
USERS = [{"username": "demo", "password": "demo123"}]  # seeded: ids of items start after the seeded ones
ITEMS: list[dict] = [{"id": 1, "name": "seeded", "owner": "demo"}]
SESSIONS: dict[str, str] = {}  # token -> user; who is logged in comes from each request's cookie
MAX_NAME = 20


def _user(request: Request) -> str | None:
    return SESSIONS.get(request.cookies.get("session", ""))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index(request: Request, error: str = ""):
    user = _user(request)
    mine = [i for i in ITEMS if i["owner"] == user]
    return templates.TemplateResponse(request, "index.html", {"user": user, "items": mine, "error": error,
                                                              "today": clock.now().date().isoformat()})


@app.post("/login")
def login(username: str = Form(...), password: str = Form(...)):
    if {"username": username, "password": password} not in USERS:
        return RedirectResponse("/?error=Wrong+name+or+password", status_code=303)
    token = secrets.token_urlsafe(16)
    SESSIONS[token] = username
    r = RedirectResponse("/", status_code=303)
    r.set_cookie("session", token)
    return r


@app.post("/items")
def add_item(request: Request, name: str = Form(...)):
    user = _user(request)
    if user is None:
        return RedirectResponse("/?error=Please+log+in", status_code=303)
    if not name.strip() or len(name) > MAX_NAME:
        return RedirectResponse(f"/?error=A+name+has+1+to+{MAX_NAME}+characters", status_code=303)
    ITEMS.append({"id": max((i["id"] for i in ITEMS), default=1) + 1, "name": name.strip(), "owner": user})
    return RedirectResponse("/", status_code=303)


@app.post("/items/{item_id}/delete")
def delete_item(request: Request, item_id: int):
    user = _user(request)
    ITEMS[:] = [i for i in ITEMS if not (i["id"] == item_id and i["owner"] == user)]
    return RedirectResponse("/", status_code=303)
