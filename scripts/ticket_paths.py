"""Drive every ticket path on a saved test bed (spec D10).

    ticket_paths.py build --save kaffeekasse-p6
    ticket_paths.py run --from kaffeekasse-p6 --path <name>|all

`build` runs the Kaffeekasse description to P7, approving only gates with nothing failed; otherwise it stops and
prints the problems. `run` restores the saved state for each path, drives the ticket through its gates the same
way, and writes `.env-testbeds/<name>/report.md`. It uses the same `RunManager` API as the UI, so a path exercises
the code a developer uses. A saved state is for testing tickets only — never for the final scenarios.
The test bed is restored into the same home it was built in: the saved state holds absolute project paths.
"""

# implements: ENV-60, ENV-61, ENV-64

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BEDS = HERE.parent / ".env-testbeds"
NAME = "Kaffeekasse"


def gate_problems(gate: dict) -> list[str]:
    """What failed on a gate. A gate with problems is never approved by this script."""
    name = gate.get("gate")
    if name == "P1":  # tic-tac-toe run 2026-12-11: an empty REQ-014 was approved here and failed only at P6
        return ([f"P1 {r['id']}: no acceptance criterion" for r in gate.get("requirements") or [] if not r.get("acceptance")]
                + [f"P1 {i['key']}: conflict" for i in gate.get("items") or [] if i.get("status") == "conflict"])
    if name == "P2":  # a finding is not a stop: approve sends it to the DesignAgent (see `advance`)
        return [f"P2 {i['key']}: {i['status']}" for i in gate.get("items") or [] if i.get("status") == "conflict"]
    if name == "P4":
        out = [] if gate.get("check_ok", True) else [
            "P4 import check failed: " + " ".join((gate.get("check_output") or "").split())[-300:]]
        return out + [f"P4 drift: {d}" for d in gate.get("drift") or []]
    if name == "P5":
        out = [f"P5 failing: {f.get('label') or f.get('test') or f}" for f in gate.get("failures") or []]
        return out + [f"P5 blocked: {b}" for b in gate.get("blocked") or []]
    if name == "P6":
        return [f"P6 check failed: {c['name']}" + (f" ({c['detail']})" if c.get("detail") else "")
                for c in gate.get("checks") or [] if not c.get("ok")]
    return []


def home_in_use(home: Path) -> bool:
    db = home / "checkpoints.sqlite"
    if not db.exists():
        return False
    r = subprocess.run(["lsof", "-t", str(db)], capture_output=True, text=True)
    return bool(r.stdout.strip())


def _copy(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in src.glob("checkpoints.sqlite*"):
        shutil.copy2(f, dst / f.name)
    if (src / "runs.json").exists():
        shutil.copy2(src / "runs.json", dst / "runs.json")
    if (src / "projects").is_dir():
        shutil.copytree(src / "projects", dst / "projects", symlinks=True)


def guard_home(home: Path) -> None:
    """`build` and `restore` replace the home folder: only one inside the test beds, never the environment's real
    home with every run in it (review 2026-12-11)."""
    if not Path(home).resolve().is_relative_to(BEDS.resolve()):
        raise SystemExit(f"{home} is outside the test beds ({BEDS}): refusing to replace it")


def save(home: Path, beds: Path, name: str) -> None:
    if home_in_use(home):
        raise SystemExit(f"{home} is in use by a running server: stop it before saving the test bed")
    _copy(home, beds / name)


def restore(beds: Path, name: str, home: Path, guard: bool = True) -> None:
    if guard:
        guard_home(home)
    if home_in_use(home):
        raise SystemExit(f"{home} is in use by a running server: stop it before restoring a test bed")
    if not (beds / name).is_dir():
        raise SystemExit(f"no saved test bed {name!r} in {beds}")
    _copy(beds / name, home)


def scenario_mode(env) -> str:
    """A final scenario shows what the model does now: never answers replayed from the cache (tic-tac-toe 2026-12-11,
    Kaffeekasse 2026-12-06: the default `replay` mode served an older run's answers). `record` asks the model and
    keeps the answers for a later replay; `live` is kept when asked for."""
    return "live" if env.get("LLM_MODE") == "live" else "record"


def _manager(home: Path, mode: str | None = None):
    import os
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.orchestrator.runner import RunManager
    config = LLMConfig.from_env()
    if mode:
        config.mode = mode
    return RunManager(home, LLMClient(config), deploy_mode=os.environ.get("DEPLOY_MODE", "auto"),
                      seeded_faults=int(os.environ.get("SEEDED_FAULTS", "4")))


def _wait(m, run: str, timeout: float = 4 * 3600):
    """Until the run leaves "running". Not 30 minutes: room booking rerun 2026-12-12 spent 12 + 5 + 10 minutes in
    three seeded-fault calls of one P5 pass, the driver gave up mid-call and the round was redone after --resume."""
    deadline = time.monotonic() + timeout
    while True:
        m.wait(run, timeout=2)
        v = m.view(run)
        if v.status != "running" or time.monotonic() > deadline:
            return v


P3_ROUNDS = 3  # as many refinement rounds as P3 offers (MAX_P3_ROUNDS)


def advance(m, run: str, until: str = "P7", max_gates: int = 40) -> dict:
    """Approve gates that show no problem until `until`; stop at the first gate with one. The one decision the driver
    takes as the developer: it confirms a test drop the RepairAgent proposed, and lists each one in `decisions`."""
    from env.testing.runner import set_aside
    passed, rounds, retried, decisions, applied = [], 0, {}, [], 0

    def out(end: str, problems: list | None = None) -> dict:
        return {"passed": passed, "end": end, "problems": problems or [], "rounds": rounds, "decisions": decisions}

    for _ in range(max_gates):
        v = _wait(m, run)
        gate = v.gate or {}
        name, options = gate.get("gate"), gate.get("options")
        rounds += int(((gate.get("repair") or {}).get("rounds")) or 0)
        if v.status != "waiting":
            return out(f"{v.status}: {v.error or ''}".strip(": "))
        if name == until:
            return out(until)
        if name == "P1.questions":
            m.resume(run, {"action": "skip"})
            continue
        if name == "error":
            return out("error gate", [str(gate.get("message"))])
        aside = set_aside(v.values.get("project_root") or "") if "drop_set_aside" in (options or []) else {}
        if aside:
            from env.orchestrator.graph import test_ids_in_files
            tid, p = next(iter(sorted(aside.items())))
            note = f"{name}: dropped {tid} as the RepairAgent proposed ({p.get('reason', '')})"
            if note in decisions:  # the gate refused it: the proposal is still there
                return out(f"stopped at {name}", [f"{name}: dropping {tid} as proposed changed nothing"])
            decisions.append(note)
            module = test_ids_in_files(Path(v.values["project_root"])).get(tid, "").removeprefix("04-tests/")
            m.resume(run, {"action": "drop_set_aside", "item": module, "fields": {"test": tid}})
            continue
        # a finding the critic marks as not affecting the app is a diagram note: never applied (2026-12-11)
        found = [f for f in gate.get("findings") or [] if f.get("source") == "rules" or f.get("affects_app", True)]
        if name == "P3" and found and "apply" in (options or []) and applied < P3_ROUNDS:
            # a developer applies the refinement: every finding of the round, as the P3 gate offers (tic-tac-toe
            # 2026-12-11: approving unapplied, the critic's 8 points never changed the design)
            applied += 1
            passed.append("P3 (apply)")
            decisions.append(f"P3: applied {len(found)} refinement finding(s): "
                             + ", ".join(f"{f.get('key')} {f.get('kind', '')}".strip() for f in found))
            m.resume(run, {"action": "apply", "items": [f["key"] for f in found], "feedback": ""})
            continue
        problems = gate_problems(gate)
        if problems and "repair" in (options or []) and not retried.get(name):
            retried[name] = True  # what a developer may press once: the system repairs again on its own
            passed.append(f"{name} (repair again)")
            m.resume(run, {"action": "repair"})
            continue
        if not problems and options is not None and "approve" not in options:
            problems = [f"{name} offers no approve (options: {', '.join(options)})"]
        if problems:
            return out(f"stopped at {name}", problems)
        passed.append(name)
        # P2: approve gives the DesignAgent up to three fix attempts for the consistency findings, then approves
        # with what is left as notes (tic-tac-toe 2026-12-11: stopping instead meant the agent never saw "GameService is in no
        # component"). Both are reported, so nothing is approved unseen.
        found = [f.get("message", "") for i in gate.get("items") or [] if name == "P2" and i.get("status") == "finding"
                 for f in i.get("findings") or []]
        since = len(m.events(run)) if found else 0
        if found:
            decisions.append(f"P2: approve sent {len(found)} consistency finding(s) to the DesignAgent ("
                             + "; ".join(found) + ")")
        m.resume(run, {"action": "approve"})
        if found:
            _wait(m, run)
            decisions += [f"P2: left as a note after its fix attempts: {e['msg']}" for e in m.events(run, since)
                          if e.get("phase") == "P2" and str(e.get("msg", "")).startswith("Note (")]
    return out("too many gates")


def _cost(m, run: str, since: int) -> int:
    return sum(int(e.get("tokens") or 0) for e in m.events(run, since))


def _ticket(m, run: str) -> dict | None:
    rows = (m.view(run).gate or {}).get("tickets") or []
    return max(rows, key=lambda r: r["id"]) if rows else None


def _add_public_method(root: Path) -> str:
    """The hand edit for the drift paths: one public method the design does not have."""
    target = next(p for p in sorted((root / "03-code" / "app").rglob("*.py")) if "class " in p.read_text())
    text = target.read_text()
    cls = next(line for line in text.splitlines() if line.startswith("class "))
    target.write_text(text.replace(cls, cls + "\n    def export_csv(self) -> str:\n        return \"\"\n", 1))
    return str(target.relative_to(root))


def drive_path(m, run: str, spec: dict) -> dict:
    since = len(m.events(run))
    if "drift" in spec:
        root = Path(m.view(run).values["project_root"])
        _add_public_method(root)
        m.resume(run, {"action": "repair_drift", "fields": {"direction": spec["drift"]}})
    else:
        o = spec["open"]
        m.resume(run, {"action": "open_ticket", "fields": {"kind": o["kind"]}, "feedback": o["text"]})
        v = _wait(m, run)
        t = _ticket(m, run)
        if t is None:
            return {"passed": [], "end": "no ticket opened", "problems": [], "rounds": 0, "cost": _cost(m, run, since)}
        if spec.get("reject"):
            m.resume(run, {"action": "reject_ticket", "item": t["id"], "feedback": "not now"})
            _wait(m, run)
            t = _ticket(m, run)
            return {"passed": [], "end": f"{t['id']} {t['state']}", "problems": [] if t["state"] == "rejected" else
                    [f"expected rejected, got {t['state']}"], "rounds": 0, "cost": _cost(m, run, since)}
        if t.get("suggested_kind") and t["suggested_kind"] != t.get("kind"):
            # the ChangeAnalyst objects to the kind: a developer reads that before working the ticket (tic-tac-toe
            # 2026-12-11: a "code" ticket for new visible behaviour was worked although the ticket said otherwise)
            return {"passed": [], "end": f"stopped at P7 · {t['id']} {t['state']}", "rounds": 0,
                    "problems": [f"the ChangeAnalyst thinks {t['id']} is a {t['suggested_kind']} change, not "
                                 f"{t.get('kind')}: {t.get('suggestion', '')}"], "cost": _cost(m, run, since)}
        m.resume(run, {"action": "work_ticket", "item": t["id"]})
    out = advance(m, run)
    t = _ticket(m, run)
    if spec.get("undo") and t and out["end"] == "P7":
        m.resume(run, {"action": "undo_ticket", "item": t["id"]})
        _wait(m, run)
        t = _ticket(m, run)
    out["end"] += f" · {t['id']} {t['state']}" if t else ""
    out["cost"] = _cost(m, run, since)
    return out


def next_ticket(ticket_file: Path, first: str | None, done: set) -> tuple[str, dict] | None:
    """The next ticket to open, read from the file just now: a ticket taken out of the file (or the file emptied)
    while the run works is never opened (tic-tac-toe 2026-12-11: the list was read once and ran on)."""
    todo = tickets_from(json.loads(Path(ticket_file).read_text()), first)
    return next(((n, spec) for n, spec in todo.items() if n not in done), None)


def tickets_from(tickets: dict, first: str | None) -> dict:
    """The tickets from `first` on (all without one): a resumed scenario does not open a ticket twice."""
    names = list(tickets)
    return {n: tickets[n] for n in names[names.index(first):]} if first else dict(tickets)


def scenario(home: Path, description: Path, ticket_file: Path, resume: bool = False, first: str | None = None) -> int:
    """A final scenario: one clean run, no saved state, no rewind. Build to P7, then each ticket in order on the same
    run. Stops at the first gate with a problem (never approved blind) and says so in the report."""
    guard_home(home)
    if home.exists() and home_in_use(home):
        raise SystemExit(f"{home} is in use by a running server")
    import os
    mode = scenario_mode(os.environ)
    print(f"LLM mode: {mode} (a scenario never replays cached answers)", flush=True)
    if resume:  # the same run, continued at the gate where it waits (the driver stopped, not the run)
        m, run = _manager(home, mode), _run_id(home, name=None)
        if m.view(run).status == "stopped":
            m.continue_run(run)
    else:
        if home.exists():
            shutil.rmtree(home)
        m = _manager(home, mode)
        text = description.read_text()
        run = m.start(text.split(":", 1)[0].split(".", 1)[0][:40] or "Scenario", text)
    rows = ["| step | gates passed | end state | rounds | tokens | developer decisions | problems |",
            "|---|---|---|---|---|---|---|"]
    out = advance(m, run)
    out["cost"] = _cost(m, run, 0)
    report = home / "report.md"
    earlier = report.read_text() + "\n(driver resumed)\n\n" if resume and report.exists() else ""

    def row(name, o):
        rows.append(f"| {name} | {', '.join(o['passed']) or '—'} | {o['end']} | {o['rounds']} | {o['cost']} | "
                    + ("; ".join(o.get("decisions") or []).replace("|", "/") or "—") + " | "
                    + ("; ".join(o["problems"]).replace("|", "/")[:600] or "—") + " |")
        print(rows[-1], flush=True)
        report.write_text(earlier or f"# Scenario {home.name} — run {run}\n\n")
        with report.open("a") as f:
            f.write("\n".join(rows) + "\n")

    row("build", out)
    if out["end"] != "P7":
        m.stop_all_apps()
        return 1
    done: set = set()
    while nxt := next_ticket(ticket_file, first, done):
        name, spec = nxt
        done.add(name)
        o = drive_path(m, run, spec)
        row(name, o)
        if not o["end"].startswith("P7"):
            break
    m.stop_all_apps()
    return 0


def _run_id(home: Path, name: str | None = NAME) -> str:
    """The newest run called `name` in this home; with name=None the newest run (a scenario home has only one)."""
    runs = json.loads((home / "runs.json").read_text())
    return next(r["run_id"] for r in reversed(runs) if name is None or r.get("name") == name)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--home", default=str(HERE.parent / ".env-testbeds" / "_home"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--save", required=True)
    s = sub.add_parser("scenario", help="one clean run: build, then every ticket in order on the same run")
    s.add_argument("--name", required=True)
    s.add_argument("--description", required=True)
    s.add_argument("--tickets", required=True)
    s.add_argument("--resume", action="store_true", help="continue the scenario's run where it waits")
    s.add_argument("--from", dest="first", help="the first ticket to open (after --resume)")
    r = sub.add_parser("run")
    r.add_argument("--from", dest="bed", required=True)
    r.add_argument("--path", default="all")
    a = ap.parse_args(argv)
    home = Path(a.home)
    sys.path.insert(0, str(HERE.parent / "src"))
    if a.cmd == "scenario":
        return scenario(BEDS / a.name, Path(a.description), Path(a.tickets), a.resume, a.first)
    guard_home(home)
    if a.cmd == "build":
        if home.exists():
            if home_in_use(home):
                raise SystemExit(f"{home} is in use by a running server")
            shutil.rmtree(home)
        m = _manager(home)
        run = m.start(NAME, (HERE / "ticket_paths" / "kaffeekasse.md").read_text())
        out = advance(m, run)
        print(json.dumps(out, indent=2))
        if out["end"] != "P7":
            return 1
        m.stop_all_apps()
        del m
        save(home, BEDS, a.save)
        print(f"saved {BEDS / a.save}")
        return 0
    paths = json.loads((HERE / "ticket_paths" / "tickets.json").read_text())
    names = list(paths) if a.path == "all" else [a.path]
    rows = ["| path | gates passed | end state | rounds | tokens | problems |", "|---|---|---|---|---|---|"]
    for name in names:
        restore(BEDS, a.bed, home)
        m = _manager(home)
        run = _run_id(home)
        if m.view(run).status == "stopped":  # a saved state waits at P7; only a crashed node is continued
            m.continue_run(run)
        out = drive_path(m, run, paths[name])
        m.stop_all_apps()
        rows.append(f"| {name} | {', '.join(out['passed']) or '—'} | {out['end']} | {out['rounds']} | {out['cost']} | "
                    + ("; ".join(out["problems"]).replace("|", "/")[:400] or "—") + " |")
        print(rows[-1], flush=True)
    (BEDS / a.bed / "report.md").write_text("\n".join(rows) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
