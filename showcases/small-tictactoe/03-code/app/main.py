# trace: CMP-001
from contextlib import asynccontextmanager

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse

from app.game_controller import GameController

controller = GameController()


def _reset_state() -> None:
    """A fresh server process starts with an empty board and a zero score (REQ-013, AC-017)."""
    game = controller.service.get_game()
    game.reset()
    score = controller.service.get_score()
    score.x_wins = 0
    score.o_wins = 0
    score.draws = 0


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _reset_state()
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def show_board():
    return HTMLResponse(controller.show_board())


@app.post("/move", response_class=HTMLResponse)
def play_move(cell: str | None = Form(None)):
    return HTMLResponse(controller.play_move(cell))


@app.post("/new-game", response_class=HTMLResponse)
def new_game():
    return HTMLResponse(controller.new_game())
