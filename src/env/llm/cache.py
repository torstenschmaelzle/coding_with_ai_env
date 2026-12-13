"""SQLite response cache and token ledger (one file, `.env-cache/llm.sqlite` by default)."""

# implements: NFR-04

import datetime as dt
import sqlite3
from pathlib import Path

from . import usage

SCHEMA = """
create table if not exists responses (key text primary key, text text, prompt_tokens int, completion_tokens int,
                                      model text, created text);
create table if not exists calls (ts text, agent text, phase text, prompt text, cached int,
                                  prompt_tokens int, completion_tokens int, run text, ticket text, model text);
"""
CALL_COLUMNS = {"run": "text", "ticket": "text", "model": "text", "seconds": "real", "cache_read": "int"}  # ADR 0021, 0024; added to older cache files on open


def _db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    have = {r[1] for r in con.execute("pragma table_info(calls)")}
    for col, typ in CALL_COLUMNS.items():
        if col not in have:
            try:
                con.execute(f"alter table calls add column {col} {typ}")  # names from the constant above, not input
            except sqlite3.OperationalError as e:  # parallel calls: another thread added it between check and alter
                if "duplicate column" not in str(e):
                    raise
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

    def record(self, agent: str, phase: str, prompt: str, cached: bool, prompt_tokens: int, completion_tokens: int,
               model: str | None = None, seconds: float | None = None, cache_read: int = 0) -> None:
        """`seconds`: how long a live call took (None for a replay), so slow calls can be found afterwards."""
        s = usage.current()  # the run and ticket this call is made for (ADR 0021)
        with _db(self.path) as con:
            con.execute("insert into calls (ts, agent, phase, prompt, cached, prompt_tokens, completion_tokens, run, "
                        "ticket, model, seconds, cache_read) values (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (_now(), agent, phase, prompt, int(cached), prompt_tokens, completion_tokens, s.run, s.ticket,
                         model, None if seconds is None else round(seconds, 1), cache_read))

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

    def run_usage(self, run: str, price=None) -> dict:
        """Tokens of one run by phase (the phase of the agent that made the call) and by ticket. Replayed calls
        count with the tokens they cost when they were recorded; `cached` says how many were replayed. With
        `price(model) -> (USD in, USD out per million)`, each bucket also gets `usd` — per model, so a run that
        switched models mid-way is priced right (ADR 0024) — and the `models` it used."""
        with _db(self.path) as con:
            rows = con.execute("select phase, ticket, model, count(*), sum(cached), sum(prompt_tokens), "
                               "sum(completion_tokens), sum(coalesce(cache_read, 0)) from calls where run = ? "
                               "group by phase, ticket, model",
                               (run,)).fetchall()
        out: dict = {"phases": {}, "tickets": {}, "total": _zero()}
        for phase, ticket, model, n, cached, pt, ct, cr in rows:
            row = {"calls": n, "cached": cached or 0, "prompt_tokens": pt or 0, "completion_tokens": ct or 0}
            if price:
                pin, pout = price(model)
                row["usd"] = usage.usd(pt or 0, ct or 0, pin, pout, cr or 0)
            for bucket in [out["phases"].setdefault(phase or "", _zero()), out["total"]] + \
                    ([out["tickets"].setdefault(ticket, _zero())] if ticket else []):
                for k, v in row.items():
                    bucket[k] = bucket.get(k, 0) + v
                if model and model not in bucket["models"]:
                    bucket["models"].append(model)
        return out


def _zero() -> dict:
    return {"calls": 0, "cached": 0, "prompt_tokens": 0, "completion_tokens": 0, "models": []}
