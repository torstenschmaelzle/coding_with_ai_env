# trace: CMP-001
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app.app_factory import AppFactory


def create_app(client=None, clock=None) -> FastAPI:
    """Build a fresh FastAPI app with a fresh controller (fresh cache). Tests inject a fake client and clock."""
    factory = AppFactory()
    controller = factory.create_controller(client, clock)
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def index():
        return controller.show_start_page()

    @app.get("/board/{stop_id}", response_class=HTMLResponse)
    def board(stop_id: str):
        return controller.show_board(stop_id)

    @app.get("/api/board/{stop_id}")
    def api_board(stop_id: str):
        return controller.board_json(stop_id)

    return app


app = create_app()
