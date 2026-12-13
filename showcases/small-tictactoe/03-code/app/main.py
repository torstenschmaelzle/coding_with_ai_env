# trace: CMP-001
from pathlib import Path

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.game_controller import GameController

app = FastAPI()
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

controller = GameController()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index():
    return controller.show_board()


@app.post("/move", response_class=HTMLResponse)
def move(cell: str = Form("")):
    return controller.play_move(cell)


@app.post("/new", response_class=HTMLResponse)
def new_game():
    return controller.new_game()
