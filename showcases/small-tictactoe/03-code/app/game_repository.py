"""GameRepository: Reads and writes the current game and score as JSON."""

from __future__ import annotations

from typing import TYPE_CHECKING
import json
import os
from pathlib import Path

if TYPE_CHECKING:
    from app.game import Game


class GameRepository:  # trace: CLS-005
    """Reads and writes the current game and score as JSON."""

    def __init__(self, file_path: str | None = None) -> None:
        self.file_path = file_path if file_path is not None else os.environ.get("APP_DATA", "data.json")  # trace: ATT-010

    def load(self) -> Game | None:  # trace: OP-015
        """load (rules: BR-007)."""
        from app.board import Board
        from app.cell import Cell
        from app.game import Game
        from app.game_status import GameStatus
        from app.mark import Mark
        from app.player import Player
        from app.score import Score

        path = Path(self.file_path)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return None
        if not text.strip():
            return None
        try:
            data = json.loads(text)
            marks = data["board"]
            if not isinstance(marks, list) or len(marks) != 9:
                return None
            cells = [Cell(position=i, mark=Mark.EMPTY) for i in range(1, 10)]
            board = Board(cells=cells)
            for index, raw in enumerate(marks, start=1):
                board.cells[index - 1].mark = Mark(raw)
            current_turn = Player(data["current_turn"])
            status = GameStatus(data["status"])
            score_data = data.get("score") or {}
            score = Score(
                x_wins=int(score_data.get("x_wins", 0)),
                o_wins=int(score_data.get("o_wins", 0)),
                draws=int(score_data.get("draws", 0)),
            )
            return Game(board=board, current_turn=current_turn, status=status, score=score)
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, game: Game) -> None:  # trace: OP-016
        """save (rules: BR-007)."""
        path = Path(self.file_path)
        if str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "board": [cell.mark.value for cell in game.board.cells],
            "current_turn": game.current_turn.value,
            "status": game.status.value,
            "score": {
                "x_wins": game.score.x_wins,
                "o_wins": game.score.o_wins,
                "draws": game.score.draws,
            },
        }
        path.write_text(json.dumps(data), encoding="utf-8")
