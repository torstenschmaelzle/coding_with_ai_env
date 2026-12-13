"""GameStore: Holds the one shared game and score in memory for the lifetime of the process."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game import Game
    from app.score import Score


def _default_game() -> "Game":
    from app.game import Game
    from app.game_status import GameStatus

    return Game(GameStatus.TURN_X)


def _default_score() -> "Score":
    from app.score import Score

    return Score(x_wins=0, o_wins=0, draws=0)


class GameStore:  # trace: CLS-008
    """Holds the one shared game and score in memory for the lifetime of the process."""

    def __init__(self, game: Game | None | None = None, score: Score | None | None = None) -> None:
        self.game = game if game is not None else _default_game()  # trace: ATT-011
        self.score = score if score is not None else _default_score()  # trace: ATT-012

    def load(self) -> Game | None:  # trace: OP-027
        """load (rules: BR-010, BR-011)."""
        return self.game

    def save(self, game: Game) -> None:  # trace: OP-028
        """save (rules: BR-010, BR-011)."""
        self.game = game

    def load_score(self) -> Score | None:  # trace: OP-029
        """load_score (rules: BR-010, BR-011)."""
        return self.score

    def save_score(self, score: Score) -> None:  # trace: OP-030
        """save_score (rules: BR-010, BR-011, BR-013)."""
        self.score = score
