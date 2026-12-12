"""PageRenderer: Renders the full game page from the game state and an optional message."""

from __future__ import annotations

from typing import TYPE_CHECKING
import html

if TYPE_CHECKING:
    from app.game import Game
    from app.page_response import PageResponse


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tic-tac-toe</title>
<style>
:root {
  --bg: #f7f5f0;
  --surface: #ffffff;
  --ink: #1f2933;
  --muted: #5c6b7a;
  --line: #cbd2d9;
  --accent: #1d4ed8;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px 16px 48px;
  background: var(--bg);
  color: var(--ink);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-size: 18px;
  line-height: 1.5;
}
main { max-width: 420px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 4px; }
.turn { font-size: 1.15rem; font-weight: 600; margin: 8px 0; color: var(--muted); }
.status { font-size: 1.35rem; font-weight: 700; color: var(--accent); margin: 8px 0; }
.message {
  background: #fdecea;
  color: #8a1c1c;
  border: 1px solid #f3c2bd;
  border-radius: 8px;
  padding: 10px 12px;
  margin: 12px 0;
}
.board { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 16px 0; }
.cell-form { margin: 0; }
.cell {
  width: 100%;
  aspect-ratio: 1 / 1;
  font-family: inherit;
  font-size: 2rem;
  font-weight: 700;
  color: var(--ink);
  background: var(--surface);
  border: 2px solid var(--line);
  border-radius: 10px;
  cursor: pointer;
}
.cell:hover { border-color: var(--accent); }
.new-game {
  width: 100%;
  font-family: inherit;
  font-size: 1.05rem;
  font-weight: 600;
  color: #ffffff;
  background: var(--accent);
  border: none;
  border-radius: 10px;
  padding: 12px 16px;
  cursor: pointer;
}
</style>
</head>
<body>
<main>
<h1>Tic-tac-toe</h1>
<p class="turn">__TURN__</p>
__STATUS__
__MESSAGE__
<div class="board">
__CELLS__
</div>
<form method="post" action="/new">
<button type="submit" class="new-game">New game</button>
</form>
</main>
</body>
</html>
"""


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tic-tac-toe</title>
<style>
:root {
  --bg: #f7f5f0;
  --surface: #ffffff;
  --ink: #1f2933;
  --muted: #5c6b7a;
  --line: #cbd2d9;
  --accent: #1d4ed8;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px 16px 48px;
  background: var(--bg);
  color: var(--ink);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-size: 18px;
  line-height: 1.5;
}
main { max-width: 420px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 4px; }
.turn { font-size: 1.15rem; font-weight: 600; margin: 8px 0; color: var(--muted); }
.status { font-size: 1.35rem; font-weight: 700; color: var(--accent); margin: 8px 0; }
.score { font-size: 1.05rem; font-weight: 600; margin: 8px 0; color: var(--ink); }
.message {
  background: #fdecea;
  color: #8a1c1c;
  border: 1px solid #f3c2bd;
  border-radius: 8px;
  padding: 10px 12px;
  margin: 12px 0;
}
.board { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 16px 0; }
.cell-form { margin: 0; }
.cell {
  width: 100%;
  aspect-ratio: 1 / 1;
  font-family: inherit;
  font-size: 2rem;
  font-weight: 700;
  color: var(--ink);
  background: var(--surface);
  border: 2px solid var(--line);
  border-radius: 10px;
  cursor: pointer;
}
.cell:hover { border-color: var(--accent); }
.new-game {
  width: 100%;
  font-family: inherit;
  font-size: 1.05rem;
  font-weight: 600;
  color: #ffffff;
  background: var(--accent);
  border: none;
  border-radius: 10px;
  padding: 12px 16px;
  cursor: pointer;
}
</style>
</head>
<body>
<main>
<h1>Tic-tac-toe</h1>
<p class="turn">__TURN__</p>
__STATUS__
<p class="score">__SCORE__</p>
__MESSAGE__
<div class="board">
__CELLS__
</div>
<form method="post" action="/new">
<button type="submit" class="new-game">New game</button>
</form>
</main>
</body>
</html>
"""


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tic-tac-toe</title>
<style>
:root {
  --bg: #f7f5f0;
  --surface: #ffffff;
  --ink: #1f2933;
  --muted: #5c6b7a;
  --line: #cbd2d9;
  --accent: #1d4ed8;
  --mark-x: #1d4ed8;
  --mark-o: #c81e1e;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px 16px 48px;
  background: var(--bg);
  color: var(--ink);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-size: 18px;
  line-height: 1.5;
}
main { max-width: 420px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 4px; }
.turn { font-size: 1.15rem; font-weight: 600; margin: 8px 0; color: var(--muted); }
.status { font-size: 1.35rem; font-weight: 700; color: var(--accent); margin: 8px 0; }
.score { font-size: 1.05rem; font-weight: 600; margin: 8px 0; color: var(--ink); }
.message {
  background: #fdecea;
  color: #8a1c1c;
  border: 1px solid #f3c2bd;
  border-radius: 8px;
  padding: 10px 12px;
  margin: 12px 0;
}
.board { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 16px 0; }
.cell-form { margin: 0; }
.cell {
  width: 100%;
  aspect-ratio: 1 / 1;
  font-family: inherit;
  font-size: 2rem;
  font-weight: 700;
  color: var(--ink);
  background: var(--surface);
  border: 2px solid var(--line);
  border-radius: 10px;
  cursor: pointer;
}
.cell:hover { border-color: var(--accent); }
.cell-x { color: var(--mark-x); }
.cell-o { color: var(--mark-o); }
.new-game {
  width: 100%;
  font-family: inherit;
  font-size: 1.05rem;
  font-weight: 600;
  color: #ffffff;
  background: var(--accent);
  border: none;
  border-radius: 10px;
  padding: 12px 16px;
  cursor: pointer;
}
</style>
</head>
<body>
<main>
<h1>Tic-tac-toe</h1>
<p class="turn">__TURN__</p>
__STATUS__
<p class="score">__SCORE__</p>
__MESSAGE__
<div class="board">
__CELLS__
</div>
<form method="post" action="/new">
<button type="submit" class="new-game">New game</button>
</form>
</main>
</body>
</html>
"""


class PageRenderer:  # trace: CLS-009
    """Renders the full game page from the game state and an optional message."""

    def render(self, game: Game, message: str, status_code: int) -> PageResponse:  # trace: OP-022
        """render (rules: BR-008)."""
        from app.game_status import GameStatus
        from app.mark import Mark
        from app.page_response import PageResponse

        turn = f"{game.current_turn.value}'s turn"

        if game.status == GameStatus.X_WINS:
            status_text = "X wins!"
        elif game.status == GameStatus.O_WINS:
            status_text = "O wins!"
        elif game.status == GameStatus.DRAW:
            status_text = "Draw"
        else:
            status_text = ""

        status_html = f'<p class="status">{html.escape(status_text, quote=False)}</p>' if status_text else ""
        message_html = (
            f'<p class="message">{html.escape(message, quote=False)}</p>' if message else ""
        )
        score_text = f"X: {game.score.x_wins} \u00b7 O: {game.score.o_wins} \u00b7 Draws: {game.score.draws}"

        cells_html = []
        for cell in sorted(game.board.cells, key=lambda c: c.position):
            label = "" if cell.is_empty() else cell.mark.value
            if cell.mark == Mark.X:
                classes = "cell cell-x"
                style = ' style="color: var(--mark-x)"'
            elif cell.mark == Mark.O:
                classes = "cell cell-o"
                style = ' style="color: var(--mark-o)"'
            else:
                classes = "cell"
                style = ""
            cells_html.append(
                '<form method="post" action="/move" class="cell-form">'
                f'<input type="hidden" name="player" value="{game.current_turn.value}">'
                f'<button type="submit" class="{classes}"{style} name="cell" value="{cell.position}">{html.escape(label, quote=False)}</button>'
                "</form>"
            )

        body = (
            _PAGE.replace("__TURN__", html.escape(turn, quote=False))
            .replace("__STATUS__", status_html)
            .replace("__SCORE__", html.escape(score_text, quote=False))
            .replace("__MESSAGE__", message_html)
            .replace("__CELLS__", "\n".join(cells_html))
        )
        return PageResponse(body=body, status_code=status_code)
