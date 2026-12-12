"""GameController: Handles the three HTTP routes and returns full HTML pages."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game_service import GameService
    from app.page_response import PageResponse
    from app.page_renderer import PageRenderer
    from app.player import Player
from app.game_service import GameService
from app.page_renderer import PageRenderer


if TYPE_CHECKING:
    from app.game_service import GameService
    from app.page_response import PageResponse
    from app.page_renderer import PageRenderer
    from app.mark import Mark


class GameController:  # trace: CLS-006
    """Handles the three HTTP routes and returns full HTML pages."""

    def __init__(self, service: GameService | None = None, renderer: PageRenderer | None = None) -> None:
        self.service = service if service is not None else GameService()  # trace: ATT-011
        self.renderer = renderer if renderer is not None else PageRenderer()  # trace: ATT-015

    def show_game(self) -> PageResponse:  # trace: OP-017
        """show_game (rules: BR-006) — route: GET /."""
        game = self.service.get_game()
        return self.renderer.render(game, "", 200)

    def submit_move(self, cell: int, player: Player, is_api: bool) -> PageResponse:  # trace: OP-018
        """submit_move (rules: BR-008) — route: POST /move."""
        from app.invalid_move_error import InvalidMoveError
        try:
            game = self.service.place_mark(cell, player)
            return self.renderer.render(game, "", 200)
        except InvalidMoveError as exc:
            game = exc.game if exc.game is not None else self.service.get_game()
            status = 400 if is_api else 200
            return self.renderer.render(game, exc.message, status)

    def new_game(self) -> PageResponse:  # trace: OP-019
        """new_game (rules: BR-005) — route: POST /new."""
        game = self.service.new_game()
        return self.renderer.render(game, "", 200)
