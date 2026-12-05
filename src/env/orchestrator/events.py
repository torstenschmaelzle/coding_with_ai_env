"""Activity log per run (`events.jsonl`): what each agent is doing, shown live in the UI feed (ENV-04).

Every turning point carries a `kind` (ADR 0015), so the feed can be filtered and the report's tables be
generated instead of copied: phase_started, phase_approved, item_approved, item_changed, change_request,
impact, conflict, check, check_failed, repair_round, ticket_opened, ticket_status, deployed, app_started,
error. Everything else is `activity`.
"""

# implements: ENV-04

import datetime as dt
import json
from pathlib import Path


class EventLog:
    def __init__(self, path: Path):
        self.path = path

    def log(self, agent: str, phase: str, msg: str, level: str = "info", kind: str = "activity", **extra) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from env.llm import usage
        ticket = usage.current().ticket  # the ticket being worked on (ADR 0021), for the ticket's story in P7
        event = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                 "agent": agent, "phase": phase, "msg": msg, "level": level, "kind": kind,
                 **({"ticket": ticket} if ticket else {}), **extra}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def read(self, since: int = 0) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(l) for l in lines[since:] if l.strip()]
