# trace: CMP-001, CMP-002, CMP-003, CMP-004
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

from app.game_controller import GameController
from app.player import Player

app = FastAPI()
controller = GameController()
# On startup: load the saved game, or create a fresh one and overwrite a missing/bad file.
controller.service.load_or_create()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index():
    page = controller.show_game()
    return HTMLResponse(content=page.body, status_code=page.status_code)


@app.post("/move", response_class=HTMLResponse)
async def move(request: Request):
    content_type = request.headers.get("content-type", "")
    # A browser form is form-encoded; a non-browser API request sends JSON.
    is_api = "application/json" in content_type

    if is_api:
        try:
            data = await request.json()
        except Exception:
            data = None
        if not isinstance(data, dict):
            data = {}
        cell_raw = data.get("cell")
        player_raw = data.get("player")
    else:
        form = await request.form()
        cell_raw = form.get("cell")
        player_raw = form.get("player")

    try:
        cell = int(cell_raw)
    except (TypeError, ValueError):
        cell = -1

    current = controller.service.get_game().current_turn
    if player_raw in (None, ""):
        player = current
    else:
        try:
            player = Player(str(player_raw))
        except ValueError:
            player = Player.O if current == Player.X else Player.X

    page = controller.submit_move(cell, player, is_api)
    return HTMLResponse(content=page.body, status_code=page.status_code)


@app.post("/new", response_class=HTMLResponse)
def new_game():
    page = controller.new_game()
    return HTMLResponse(content=page.body, status_code=page.status_code)
