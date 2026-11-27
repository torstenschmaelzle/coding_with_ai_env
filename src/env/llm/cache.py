"""SQLite response cache and token ledger (one file, `.env-cache/llm.sqlite` by default)."""

# implements: NFR-04

import datetime as dt
import sqlite3
from pathlib import Path

SCHEMA = """
create table if not exists responses (key text primary key, text text, prompt_tokens int, completion_tokens int,
                                      model text, created text);
create table if not exists calls (ts text, agent text, phase text, prompt text, cached int,
                                  prompt_tokens int, completion_tokens int);
"""


def _db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class ResponseCache:
    def __init__(self, path: Path):
        self.path = path

    def get(self, key: str) -> tuple[str, int, int] | None:
        with _db(self.path) as con:
            row = con.execute("select text, prompt_tokens, completion_tokens from responses where key=?", (key,)).fetchone()
        return tuple(row) if row else None

    def put(self, key: str, text: str, prompt_tokens: int, completion_tokens: int, model: str) -> None:
        with _db(self.path) as con:
            con.execute("insert or replace into responses values (?,?,?,?,?,?)",
                        (key, text, prompt_tokens, completion_tokens, model, _now()))

    def delete(self, keys: list[str]) -> None:
        with _db(self.path) as con:
            con.executemany("delete from responses where key=?", [(k,) for k in keys])


class Ledger:
    """Every call, cached or not — feeds the small/medium/large cost table (C6, report)."""

    def __init__(self, path: Path):
        self.path = path

    def record(self, agent: str, phase: str, prompt: str, cached: bool, prompt_tokens: int, completion_tokens: int) -> None:
        with _db(self.path) as con:
            con.execute("insert into calls values (?,?,?,?,?,?,?)",
                        (_now(), agent, phase, prompt, int(cached), prompt_tokens, completion_tokens))

    def tokens_today(self) -> int:
        today = dt.datetime.now(dt.timezone.utc).date().isoformat()
        with _db(self.path) as con:
            (n,) = con.execute("select coalesce(sum(prompt_tokens + completion_tokens), 0) from calls "
                               "where cached = 0 and ts >= ?", (today,)).fetchone()
        return n

    def summary(self) -> list[dict]:
        """Tokens count only live calls (what the budget pays); `cached` counts replays."""
        with _db(self.path) as con:
            rows = con.execute(
                "select agent, phase, count(*), sum(cached), "
                "sum(case when cached = 0 then prompt_tokens else 0 end), "
                "sum(case when cached = 0 then completion_tokens else 0 end) "
                "from calls group by agent, phase order by agent, phase").fetchall()
        keys = ("agent", "phase", "calls", "cached", "prompt_tokens", "completion_tokens")
        return [dict(zip(keys, r)) for r in rows]
