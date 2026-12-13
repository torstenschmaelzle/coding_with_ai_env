# trace: CMP-001
"""St. Gallen departure board — web entry point."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.board_controller import BoardController
from app.board_error import BoardError
from app.open_data_transport_data_source import OpenDataTransportDataSource

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

DEFAULT_STOP = "St. Gallen, Bahnhof"


def _error_page(message: str) -> str:
    return templates.env.get_template("error.html").render(message=message)


def _shared_service():
    """The module-level service tests patch; undefined while the module is still loading."""
    return globals().get("service")


def create_app() -> FastAPI:
    """Build a fresh app with its own controller, service and in-memory cache (BR-012)."""
    application = FastAPI()
    application.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
    controller = BoardController()
    application.state.controller = controller
    application.state.service = controller.service
    application.state.board_cache = controller.service.board_cache

    def _sync_source() -> None:
        """Let a fake data source patched on the module-level service reach this app too."""
        shared = _shared_service()
        if shared is None or shared is controller.service:
            return
        if shared.data_source is not controller.service.data_source:
            controller.service.data_source = shared.data_source

    @application.get("/health")
    def health():
        return {"status": "ok"}

    @application.get("/")
    def index():
        return RedirectResponse(
            "/board?stop=" + DEFAULT_STOP.replace(" ", "%20").replace(",", "%2C"),
            status_code=303,
        )

    @application.get("/board", response_class=HTMLResponse)
    def board_page(stop: str | None = None):
        _sync_source()
        try:
            return HTMLResponse(controller.board_page(stop))
        except BoardError as exc:
            return HTMLResponse(_error_page(exc.message or ""), status_code=exc.status_code or 400)

    @application.get("/api/board")
    def api_board(stop: str | None = None):
        _sync_source()
        try:
            return JSONResponse(controller.api_board(stop))
        except BoardError as exc:
            return JSONResponse({"error": exc.message}, status_code=exc.status_code or 400)

    return application


app = create_app()
controller = app.state.controller
service = app.state.service
cache = app.state.board_cache
