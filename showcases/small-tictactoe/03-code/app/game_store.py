"""GameStore: Keeps the one game in server memory; nothing is written to disk."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game import Game


class GameStore:  # trace: CLS-008
    """Keeps the one game in server memory; nothing is written to disk."""
    _instance: "GameStore | None" = None
    _shared_game = None

    def __init__(self, game: Game | None = None) -> None:
        if game is None:
            from app.game import Game
            from app.game_status import GameStatus

            game = Game(GameStatus.X_TURN)
        self.game = game  # trace: ATT-014
        GameStore._instance = self

    def get(self) -> Game:  # trace: OP-025
        """get."""
        return self.game

    def save(self, game: Game) -> None:  # trace: OP-026
        """save."""
        self.game = game

    @staticmethod
    def get_instance() -> GameStore:  # trace: OP-027
        """get_instance."""
        if GameStore._instance is None:
            GameStore()
        return GameStore._instance
