# trace: CMP-001
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.web_controller import WebController

app = FastAPI()

_STATIC = Path(__file__).parent / "static"
if _STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")

controller = WebController()
controller.service.bootstrap()


def _respond(result: str):
    if result.startswith("__redirect__:"):
        return RedirectResponse(result[len("__redirect__:"):], status_code=303)
    if result.startswith("__cookie__:"):
        rest = result[len("__cookie__:"):]
        token, path = rest.split("|", 1)
        response = RedirectResponse(path, status_code=303)
        response.set_cookie("session", token, httponly=True, samesite="lax")
        return response
    if result.startswith("__status__:"):
        head, html = result.split("\n", 1)
        return HTMLResponse(html, status_code=int(head[len("__status__:"):]))
    return HTMLResponse(result)


def _token(request: Request) -> str:
    return request.cookies.get("session", "")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    user_id = controller.sessions.user_id_for_token(_token(request))
    if user_id is None:
        return RedirectResponse("/login", status_code=303)
    user = controller.service.get_user(user_id)
    target = "/staff/bookings" if user.role.value == "staff" else "/availability"
    return RedirectResponse(target, status_code=303)


@app.get("/login", response_class=HTMLResponse)
def show_login():
    return _respond(controller.show_login())


@app.post("/login", response_class=HTMLResponse)
def login(username: str = Form(""), password: str = Form("")):
    return _respond(controller.login(username, password))


@app.get("/availability", response_class=HTMLResponse)
def show_availability(request: Request, date: str = "", start: str = ""):
    return _respond(controller.show_availability(_token(request), date, start))


@app.get("/availability/{room_id}/book", response_class=HTMLResponse)
def show_booking_form(request: Request, room_id: int, date: str = "", start: str = ""):
    return _respond(controller.show_booking_form(_token(request), room_id, date, start))


@app.post("/bookings", response_class=HTMLResponse)
def create_booking(
    request: Request,
    room: str = Form(""),
    date: str = Form(""),
    start: str = Form(""),
    duration: str = Form(""),
):
    try:
        minutes = int(duration)
    except (TypeError, ValueError):
        minutes = 0
    return _respond(controller.create_booking(_token(request), room, date, start, minutes))


@app.get("/bookings", response_class=HTMLResponse)
def show_my_bookings(request: Request):
    return _respond(controller.show_my_bookings(_token(request)))


@app.post("/bookings/{booking_id}/cancel", response_class=HTMLResponse)
def cancel_own_booking(request: Request, booking_id: int):
    return _respond(controller.cancel_own_booking(_token(request), booking_id))


@app.get("/staff/rooms", response_class=HTMLResponse)
def show_staff_rooms(request: Request):
    return _respond(controller.show_staff_rooms(_token(request)))


@app.post("/staff/rooms", response_class=HTMLResponse)
def add_room(
    request: Request,
    name: str = Form(""),
    capacity: str = Form(""),
    location: str = Form(""),
):
    try:
        seats = int(capacity)
    except (TypeError, ValueError):
        seats = 0
    return _respond(controller.add_room(_token(request), name, seats, location))


@app.get("/staff/rooms/{room_id}/edit", response_class=HTMLResponse)
def show_edit_room_form(request: Request, room_id: int):
    return _respond(controller.show_edit_room_form(_token(request), room_id))


@app.post("/staff/rooms/{room_id}/edit", response_class=HTMLResponse)
def edit_room(
    request: Request,
    room_id: int,
    name: str = Form(""),
    capacity: str = Form(""),
    location: str = Form(""),
    active: bool = Form(False),
):
    try:
        seats = int(capacity)
    except (TypeError, ValueError):
        seats = 0
    return _respond(controller.edit_room(_token(request), room_id, name, seats, location, active))


@app.post("/staff/rooms/{room_id}/deactivate", response_class=HTMLResponse)
def deactivate_room(request: Request, room_id: int):
    return _respond(controller.deactivate_room(_token(request), room_id))


@app.post("/staff/rooms/{room_id}/activate", response_class=HTMLResponse)
def activate_room(request: Request, room_id: int):
    return _respond(controller.activate_room(_token(request), room_id))


@app.get("/staff/bookings", response_class=HTMLResponse)
def show_staff_bookings(request: Request):
    return _respond(controller.show_staff_bookings(_token(request)))


@app.post("/staff/bookings/{booking_id}/cancel", response_class=HTMLResponse)
def staff_cancel_booking(request: Request, booking_id: int):
    return _respond(controller.staff_cancel_booking(_token(request), booking_id))
