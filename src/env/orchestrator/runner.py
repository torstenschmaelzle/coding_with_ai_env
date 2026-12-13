"""RunManager: starts and resumes runs in background threads; all run state lives in the checkpoint.

Nothing important is kept in memory, so a server restart loses nothing: `view()` reads the pending gate
from the SqliteSaver checkpoint and `resume()` continues it (Spike A, plan §5 W1).
"""

# implements: ENV-01, ENV-02

import atexit
import json
import logging
import re
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from env.agents.code import CodeAgent
from env.agents.critic import DesignCritic
from env.agents.design import DesignAgent
from env.agents.change import ChangeAnalyst
from env.agents.repair import RepairAgent
from env.agents.test import TestAgent
from env.agents.requirements import RequirementsAgent
from env.artefacts.store import ArtefactStore
from env.adapters.python import PythonAdapter
from env.deploy.render import Entry
from env.deploy.verify import RunningApp, start_app
from env.llm.client import LLMClient

from .events import EventLog
from .graph import Deps, build_p1_graph, drift_rows


@dataclass
class RunView:
    run_id: str
    name: str
    status: str  # running | waiting | done | stopped | error
    gate: dict | None = None
    values: dict = field(default_factory=dict)
    error: str | None = None
    checkpoint: str | None = None  # identifies the open gate: a decision for an older gate is refused


@dataclass
class RunInfo:
    run_id: str
    name: str
    created: str = ""


def _server_log(path: Path) -> logging.Logger:
    """The environment's own log (`<home>/server.log`): exceptions with their traceback, which the activity
    feed only shows as one line."""
    logger = logging.getLogger(f"env.server.{path.parent.resolve()}")
    if not any(isinstance(h, logging.FileHandler) and Path(h.baseFilename) == path.resolve() for h in logger.handlers):
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "project"


class RunManager:
    def __init__(self, home: Path | str, llm: LLMClient, phases: tuple[str, ...] = ("P1", "P2", "P3", "P4", "P5", "P6"),
                 deploy_mode: str = "auto", seeded_faults: int = 0):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.llm = llm
        conn = sqlite3.connect(self.home / "checkpoints.sqlite", check_same_thread=False)
        deps = Deps(agent=RequirementsAgent(llm), events=self._events,
                    design=DesignAgent(llm) if "P2" in phases else None,
                    code=CodeAgent(llm) if "P4" in phases else None,
                    tests=TestAgent(llm) if "P5" in phases else None,
                    deploy_mode=deploy_mode if "P6" in phases else None,
                    critic=DesignCritic(llm) if "P2" in phases and "P3" in phases else None,
                    repair=RepairAgent(llm) if "P5" in phases else None,
                    change=ChangeAnalyst(llm), seeded_faults=seeded_faults if "P5" in phases else 0)
        self.graph = build_p1_graph(deps, SqliteSaver(conn))
        self._adapter = deps.code.adapter if deps.code else PythonAdapter()
        self._threads: dict[str, threading.Thread] = {}
        self._apps: dict[str, RunningApp] = {}  # generated apps started after P6, by run
        self.log = _server_log(self.home / "server.log")
        atexit.register(self.stop_all_apps)
        self._errors: dict[str, str] = {}
        self._lock = threading.Lock()

    # ---------- runs
    def _index_path(self) -> Path:
        return self.home / "runs.json"

    def list_runs(self) -> list[RunInfo]:
        if not self._index_path().exists():
            return []
        return [RunInfo(**r) for r in json.loads(self._index_path().read_text(encoding="utf-8"))]

    def _events(self, run_id: str) -> EventLog:
        return EventLog(self.home / "runs" / run_id / "events.jsonl")

    def events(self, run_id: str, since: int = 0) -> list[dict]:
        return self._events(run_id).read(since)

    def exists(self, run_id: str) -> bool:
        return any(r.run_id == run_id for r in self.list_runs())

    def start(self, name: str, description: str) -> str:
        run_id = f"{_slug(name)}-{uuid.uuid4().hex[:6]}"
        root = self.home / "projects" / run_id
        store = ArtefactStore(root)
        store.init(name)
        (root / "00-input").mkdir(exist_ok=True)
        (root / "00-input" / "description.md").write_text(description.strip() + "\n", encoding="utf-8")
        runs = [r.__dict__ for r in self.list_runs()] + [{"run_id": run_id, "name": name}]
        self._index_path().write_text(json.dumps(runs, indent=2, ensure_ascii=False), encoding="utf-8")
        self._events(run_id).log("orchestrator", "P1", f"Project '{name}' created")
        self._launch(run_id, {"run_id": run_id, "name": name, "project_root": str(root),
                              "description": description.strip(), "phase": "P1", "round": 1, "clarifications": []})
        return run_id

    def resume(self, run_id: str, message: dict) -> None:
        self._launch(run_id, Command(resume=message))

    def _config(self, run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}

    def _launch(self, run_id: str, payload) -> None:
        with self._lock:
            t = self._threads.get(run_id)
            if t and t.is_alive():
                raise RuntimeError("this run is already working")
            self._errors.pop(run_id, None)

            def work():
                try:
                    self.graph.invoke(payload, self._config(run_id))
                except Exception as e:  # shown in the UI, never swallowed (ENV-05)
                    self.log.exception("run %s stopped", run_id)  # the full traceback, for us (ADR 0015)
                    self._errors[run_id] = f"{type(e).__name__}: {e}"
                    self._events(run_id).log("orchestrator", "-", f"Run stopped: {e}", level="error", kind="error")

            t = threading.Thread(target=work, name=f"run-{run_id}", daemon=True)
            self._threads[run_id] = t
            t.start()

    def wait(self, run_id: str, timeout: float = 30) -> None:
        t = self._threads.get(run_id)
        if t:
            t.join(timeout)

    def p3_rounds(self, run_id: str) -> list[tuple[int, list[dict]]]:
        """Every P3 critique round of the run with its findings, oldest first, from the saved state history: the
        state keeps only the last round, and an applied round-1 finding must stay visible."""
        rounds: dict[int, list[dict]] = {}
        for snap in self.graph.get_state_history(self._config(run_id)):  # newest first
            v = snap.values or {}
            rnd, found = v.get("p3_round") or 0, v.get("p3_findings")
            if rnd and found is not None and rnd not in rounds:
                rounds[rnd] = found
        return sorted(rounds.items())

    def view(self, run_id: str) -> RunView:
        info = next(r for r in self.list_runs() if r.run_id == run_id)
        state = self.graph.get_state(self._config(run_id))
        values = dict(state.values or {})
        t = self._threads.get(run_id)
        if t and t.is_alive():
            return RunView(run_id, info.name, "running", values=values)
        if run_id in self._errors:
            return RunView(run_id, info.name, "error", values=values, error=self._errors[run_id])
        if state.interrupts:
            gate = state.interrupts[0].value
            if isinstance(gate, dict) and gate.get("gate") == "P7" and values.get("project_root"):
                # the code may have been edited by hand since the gate was built: drift is read now (ENV-63)
                gate = {**gate, "drift": drift_rows(values["project_root"], self._adapter)}
            return RunView(run_id, info.name, "waiting", gate=gate, values=values,
                           checkpoint=(state.config or {}).get("configurable", {}).get("checkpoint_id"))
        if state.next:
            return RunView(run_id, info.name, "stopped", values=values)  # crashed mid-node: can be continued
        return RunView(run_id, info.name, "done", values=values)

    def continue_run(self, run_id: str) -> None:
        self._launch(run_id, None)

    # ---------- the generated app (after P6)
    def _entry(self, run_id: str) -> tuple[Path, Entry]:
        values = self.view(run_id).values
        summary = values.get("deploy_summary") or {}
        return Path(values["project_root"]), Entry.from_summary(summary.get("entry")
                                                                or (values.get("code_summary") or {}).get("entry"))

    def start_app(self, run_id: str) -> RunningApp:
        """Start the generated web app and keep it running (stopping an earlier instance first)."""
        self.stop_app(run_id)
        root, entry = self._entry(run_id)
        app = start_app(root, entry)
        self._apps[run_id] = app
        self._events(run_id).log("orchestrator", "P6", f"Started the app: {app.url} (log: {app.log.name})", kind="app_started")
        return app

    def stop_app(self, run_id: str) -> None:
        app = self._apps.pop(run_id, None)
        if app and app.alive():
            app.process.terminate()
            try:
                app.process.wait(5)
            except Exception:  # noqa: BLE001 — never leave it running
                app.process.kill()
            self._events(run_id).log("orchestrator", "P6", "Stopped the app", kind="app_stopped")

    def stop_all_apps(self) -> None:
        for run_id in list(self._apps):
            self.stop_app(run_id)

    def app_status(self, run_id: str) -> dict:
        app = self._apps.get(run_id)
        if not app:
            return {"running": False}
        log = app.log.read_text(encoding="utf-8", errors="replace")[-2000:] if app.log.exists() else ""
        return {"running": app.alive(), "url": app.url, "log": log,
                "exit_code": None if app.alive() else app.process.returncode}
