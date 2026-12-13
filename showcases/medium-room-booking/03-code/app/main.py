# trace: CMP-004
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.web.db import init_db
from app.auth_controller import AuthController
from app.auth_service import AuthService
from app.booking_controller import BookingController
from app.booking_service import BookingService
from app.controller_result import ControllerResult
from app.controller_result_kind import ControllerResultKind
from app.health_controller import HealthController
from app.room_service import RoomService
from app.search_controller import SearchController
from app.staff_controller import StaffController

app = FastAPI()
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

init_db()

auth_service = AuthService()
booking_service = BookingService()
room_service = RoomService()
auth_controller = AuthController(auth_service)
search_controller = SearchController(booking_service, auth_service)
booking_controller = BookingController(booking_service, auth_service)
staff_controller = StaffController(room_service, booking_service, auth_service)
health_controller = HealthController()


def _token(request: Request) -> str:
    return request.cookies.get("session", "")


def _handle(result: ControllerResult):
    if result.kind == ControllerResultKind.FORBIDDEN:
        return HTMLResponse(result.body or "Forbidden", status_code=403)
    if result.kind == ControllerResultKind.REDIRECT:
        response = RedirectResponse(result.redirect_url or "/", status_code=303)
        if result.set_cookie:
            response.set_cookie("session", result.set_cookie, httponly=True)
        if result.clear_cookie:
            response.delete_cookie("session")
        return response
    return HTMLResponse(result.body or "", status_code=result.status)


@app.get("/health")
def health():
    result = health_controller.get_health()
    return Response(content=result.body or '{"status": "ok"}', media_type="application/json")


@app.get("/")
def root(request: Request):
    return _handle(auth_controller.get_root(_token(request)))


@app.get("/login")
def login_page():
    return _handle(auth_controller.get_login())


@app.post("/login")
def login_post(username: str = Form(...), password: str = Form(...)):
    return _handle(auth_controller.post_login(username, password))


@app.post("/logout")
def logout(request: Request):
    return _handle(auth_controller.post_logout(_token(request)))


@app.get("/search")
def search(request: Request, date: str = "", start_time: str = "", duration: str = ""):
    return _handle(search_controller.get_search(_token(request), date, start_time, duration))


@app.post("/book")
def book(request: Request, room_name: str = Form(...), date: str = Form(...), start_time: str = Form(...), duration: str = Form(...)):
    return _handle(booking_controller.post_book(_token(request), room_name, date, start_time, duration))


@app.get("/my-bookings")
def my_bookings(request: Request):
    return _handle(booking_controller.get_my_bookings(_token(request)))


@app.post("/cancel")
def cancel(request: Request, booking_id: int = Form(...)):
    return _handle(booking_controller.post_cancel(_token(request), booking_id))


@app.get("/staff/rooms")
def staff_rooms(request: Request):
    return _handle(staff_controller.get_staff_rooms(_token(request)))


@app.post("/staff/rooms")
def staff_add(request: Request, name: str = Form(""), capacity: str = Form(""), location: str = Form("")):
    return _handle(staff_controller.post_add_room(_token(request), name, capacity, location))


@app.post("/staff/rooms/{room_id}")
def staff_edit(request: Request, room_id: int, name: str = Form(""), capacity: str = Form(""), location: str = Form("")):
    return _handle(staff_controller.post_edit_room(_token(request), room_id, name, capacity, location))


@app.post("/staff/rooms/{room_id}/deactivate")
def staff_deactivate(request: Request, room_id: int):
    return _handle(staff_controller.post_deactivate_room(_token(request), room_id))


@app.post("/staff/rooms/{room_id}/reactivate")
def staff_reactivate(request: Request, room_id: int):
    return _handle(staff_controller.post_reactivate_room(_token(request), room_id))


@app.get("/staff/bookings")
def staff_bookings(request: Request):
    return _handle(staff_controller.get_staff_bookings(_token(request)))


@app.post("/staff/bookings/{booking_id}/cancel")
def staff_cancel(request: Request, booking_id: int):
    return _handle(staff_controller.post_staff_cancel(_token(request), booking_id))
