# trace: CMP-006, CMP-008, CMP-009, CMP-010
from dataclasses import asdict
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from app.stop_controller import StopController
from app.board_controller import BoardController

app = FastAPI()
stop_controller = StopController()
_board_controller: BoardController | None = None


def _board() -> BoardController:
    """Build the board controller on the first request, so its collaborators read the environment
    (TRANSPORT_API_BASE_URL, DEPARTURES_FILE) after the test has set it, while the per-app cache
    still lives for the whole app instance."""
    global _board_controller
    if _board_controller is None:
        _board_controller = BoardController()
    return _board_controller


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index():
    return stop_controller.show_index()


@app.get("/board", response_class=HTMLResponse)
def board(stop: str | None = None):
    try:
        return _board().show_board(stop)
    except ValueError:
        return HTMLResponse(content="<h1>Unknown stop</h1><p>Unknown stop</p>", status_code=404)


@app.get("/api/board")
def api_board(stop: str | None = None):
    try:
        dto = _board().show_board_json(stop)
        return JSONResponse(content=asdict(dto))
    except ValueError:
        return JSONResponse(content={"error": "Unknown stop"}, status_code=404)
