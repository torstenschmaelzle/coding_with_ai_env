# trace: CMP-001
from datetime import date as date_cls
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import clock
from app.bootstrap import Bootstrap
from app.web_controller import WebController

app = FastAPI()
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
controller = WebController()
bootstrap = Bootstrap(controller.service)


@app.on_event("startup")
def _startup():
    bootstrap.startup()


def _respond(result: str):
    if result == "FORBIDDEN":
        return HTMLResponse("<h1>403 Forbidden</h1>", status_code=403)
    if result.startswith("REDIRECT:"):
        parts = result[len("REDIRECT:"):].split("|")
        url = parts[0]
        resp = RedirectResponse(url, status_code=303)
        for p in parts[1:]:
            if p.startswith("SETCOOKIE:"):
                resp.set_cookie("session_id", p[len("SETCOOKIE:"):], httponly=True, samesite="lax")
            elif p == "CLEARCOOKIE":
                resp.delete_cookie("session_id")
        return resp
    return HTMLResponse(result)


@app.get("/health")
def health():
    controller.health()
    return {"status": "ok"}


@app.get("/")
def home(request: Request):
    return _respond(controller.home(request.cookies.get("session_id")))


@app.get("/signup")
def signup_form(request: Request):
    return _respond(controller.signup_form(request.cookies.get("session_id")))


@app.post("/signup")
def signup(username: str = Form(""), password: str = Form("")):
    return _respond(controller.signup(username, password))


@app.get("/login")
def login_form(request: Request):
    return _respond(controller.login_form(request.cookies.get("session_id")))


@app.post("/login")
def login(username: str = Form(""), password: str = Form("")):
    return _respond(controller.login(username, password))


@app.post("/logout")
def logout(request: Request):
    return _respond(controller.logout(request.cookies.get("session_id")))


@app.get("/dashboard")
def dashboard(request: Request):
    return _respond(controller.dashboard(request.cookies.get("session_id")))


@app.get("/staff/rooms")
def staff_rooms(request: Request):
    return _respond(controller.staff_rooms(request.cookies.get("session_id")))


@app.post("/staff/rooms")
def create_room(request: Request, name: str = Form(""), capacity: str = Form(""), location: str = Form(""), description: str = Form("")):
    return _respond(controller.create_room(request.cookies.get("session_id"), name, capacity, location, description))


@app.post("/staff/rooms/{room_id}/edit")
def edit_room(request: Request, room_id: int, name: str = Form(""), capacity: str = Form(""), location: str = Form(""), description: str = Form("")):
    return _respond(controller.edit_room(request.cookies.get("session_id"), room_id, name, capacity, location, description))


@app.post("/staff/rooms/{room_id}/deactivate")
def deactivate_room(request: Request, room_id: int):
    return _respond(controller.deactivate_room(request.cookies.get("session_id"), room_id))


@app.post("/staff/rooms/{room_id}/reactivate")
def reactivate_room(request: Request, room_id: int):
    return _respond(controller.reactivate_room(request.cookies.get("session_id"), room_id))


@app.get("/search")
def search(request: Request, date: str = "", start: str = "10:00", duration: str = "60", min_capacity: str = "0"):
    d = None
    if date:
        try:
            d = date_cls.fromisoformat(date)
        except ValueError:
            d = None
    return _respond(controller.search(request.cookies.get("session_id"), d, start, duration, min_capacity))


@app.post("/book")
def book(request: Request, room_id: int = Form(...), date: str = Form(""), start: str = Form("10:00"), duration: str = Form("60")):
    try:
        d = date_cls.fromisoformat(date)
    except ValueError:
        d = clock.today()
    return _respond(controller.book(request.cookies.get("session_id"), room_id, d, start, duration))


@app.get("/my-bookings")
def my_bookings(request: Request):
    return _respond(controller.my_bookings(request.cookies.get("session_id")))


@app.post("/bookings/{booking_id}/cancel")
def cancel_booking(request: Request, booking_id: int):
    return _respond(controller.cancel_booking(request.cookies.get("session_id"), booking_id))


@app.get("/staff/bookings")
def staff_bookings(request: Request):
    return _respond(controller.staff_bookings(request.cookies.get("session_id")))


@app.post("/staff/bookings/{booking_id}/cancel")
def staff_cancel_booking(request: Request, booking_id: int):
    return _respond(controller.staff_cancel_booking(request.cookies.get("session_id"), booking_id))
