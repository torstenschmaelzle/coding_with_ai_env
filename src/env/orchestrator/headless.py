"""Headless driver: runs the same graph as the web UI, answering gates from a script (plan §9.1).

Used by `env run` (batch showcase runs, recording the replay cache without clicking), by end-to-end tests
of the environment, and by Spike B. The UI and this driver both only call `RunManager.resume`, so a
scripted run exercises exactly the code path a developer uses.

Script (JSON, every key optional):
    {"answers": [["2 h", null], ["24 h before"]],   # per question round; null = take the assumption
     "P1": "approve",                               # or "reject", or {"action": "revise", "feedback": "..."}
     "max_gates": 20}
Defaults: questions are skipped (assumptions taken), every review gate is approved, error gates stop.
"""

# implements: ENV-01, ENV-02

import time
from dataclasses import dataclass, field

from .runner import RunManager, RunView


@dataclass
class Transcript:
    run_id: str
    status: str
    steps: list[str] = field(default_factory=list)
    final: RunView | None = None


def _wait(manager: RunManager, run_id: str, timeout: float) -> RunView:
    deadline = time.monotonic() + timeout
    while True:
        manager.wait(run_id, timeout=1)
        view = manager.view(run_id)
        if view.status != "running" or time.monotonic() > deadline:
            return view


def drive(manager: RunManager, run_id: str, script: dict | None = None, timeout: float = 600) -> Transcript:
    script = script or {}
    rounds = list(script.get("answers", []))
    out = Transcript(run_id, "running")
    for _ in range(int(script.get("max_gates", 20))):
        view = _wait(manager, run_id, timeout)
        if view.status != "waiting":
            out.status, out.final = view.status, view
            if view.error:
                out.steps.append(f"stopped: {view.error}")
            return out
        gate = view.gate or {}
        name = gate.get("gate")
        if name == "P7":  # deployed and running: the run waits for tickets — for a script that is the end
            out.steps.append("P7: deployed, waiting for tickets")
            out.status, out.final = "done", view
            return out
        if name == "P1.questions":
            answers = rounds.pop(0) if rounds else None
            msg = {"action": "answer", "answers": answers} if answers else {"action": "skip"}
            out.steps.append(f"P1.questions: {len(gate.get('questions', []))} question(s) → "
                             + ("answered" if answers else "assumptions taken"))
        elif name == "error":
            out.steps.append(f"error gate ({gate.get('reason')}): {gate.get('message')}")
            out.status, out.final = "error_gate", view
            return out
        else:
            choice = script.get(name, "approve")
            msg = choice if isinstance(choice, dict) else {"action": choice}
            out.steps.append(f"{name}: {msg['action']}")
        manager.resume(run_id, msg)
    out.status, out.final = "too_many_gates", manager.view(run_id)
    return out
