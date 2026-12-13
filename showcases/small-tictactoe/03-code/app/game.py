"""Game: The single game: nine cells, the status and the rules of a move."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from app.cell import Cell
from app.game_status import GameStatus
from app.move_error import MoveError


BOARD_SIZE = 9


WINNING_LINES = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)


FINISHED = (GameStatus.X_WINS, GameStatus.O_WINS, GameStatus.DRAW)


@dataclass
class Game:  # trace: CLS-001
    """The single game: nine cells, the status and the rules of a move."""

    status: GameStatus  # trace: ATT-002
    board: list[Cell] = field(default_factory=list)  # trace: ATT-001

    def init(self) -> None:  # trace: OP-015
        """__init__."""
        self.board = [Cell(i, "") for i in range(BOARD_SIZE)]
        self.status = GameStatus.X_TURN

    def place_mark(self, cell_index: int) -> GameStatus:  # trace: OP-001
        """place_mark (rules: BR-001, BR-002, BR-003, BR-004, BR-005)."""
        if self.status in FINISHED:
            raise MoveError("The game is over")
        if isinstance(cell_index, bool) or not isinstance(cell_index, int):
            raise MoveError("Invalid cell")
        if not 0 <= cell_index < BOARD_SIZE:
            raise MoveError("Invalid cell")
        cell = self.board[cell_index]
        if not cell.is_empty():
            raise MoveError("That cell is already taken")
        mark = "X" if self.status == GameStatus.X_TURN else "O"
        cell.set_mark(mark)
        winner = self.winning_mark()
        if winner == "X":
            self.status = GameStatus.X_WINS
        elif winner == "O":
            self.status = GameStatus.O_WINS
        elif self.is_full():
            self.status = GameStatus.DRAW
        elif mark == "X":
            self.status = GameStatus.O_TURN
        else:
            self.status = GameStatus.X_TURN
        return self.status

    def reset(self) -> None:  # trace: OP-002
        """reset (rules: BR-006)."""
        self.init()

    def winning_mark(self) -> str | None:  # trace: OP-003
        """winning_mark (rules: BR-001)."""
        for a, b, c in WINNING_LINES:
            marks = {self.board[a].mark, self.board[b].mark, self.board[c].mark}
            if len(marks) == 1:
                only = marks.pop()
                if only in ("X", "O"):
                    return only
        return None

    def is_full(self) -> bool:  # trace: OP-004
        """is_full (rules: BR-002)."""
        return all(not cell.is_empty() for cell in self.board)

    def __post_init__(self) -> None:
        if not isinstance(self.status, GameStatus):
            self.status = GameStatus(self.status)
        if not self.board:
            self.board = [Cell(i, "") for i in range(BOARD_SIZE)]
