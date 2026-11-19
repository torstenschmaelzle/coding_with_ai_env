"""Activity log per run (`events.jsonl`): what each agent is doing, shown live in the UI feed (ENV-04)."""

# implements: ENV-04

import datetime as dt
import json
from pathlib import Path


class EventLog:
    def __init__(self, path: Path):
        self.path = path

    def log(self, agent: str, phase: str, msg: str, level: str = "info", **extra) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        event = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                 "agent": agent, "phase": phase, "msg": msg, "level": level, **extra}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def read(self, since: int = 0) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(l) for l in lines[since:] if l.strip()]
