"""Spec D10: the ticket-path driver approves a gate only when nothing on it failed, and never copies a test bed
while a server uses that home."""

import sqlite3
import subprocess
import sys

import pytest

import ticket_paths as tp


@pytest.mark.req("ENV-60")
def test_gate_problems_refuses_failed_import_check():
    gate = {"gate": "P4", "check_ok": False, "check_output": "ModuleNotFoundError: app.x", "drift": [], "stubs": []}
    assert any("import" in p for p in tp.gate_problems(gate))
    gate = {"gate": "P4", "check_ok": True, "drift": ["class BalanceService is in the design, not in the code"],
            "stubs": []}
    assert tp.gate_problems(gate) == ["P4 drift: class BalanceService is in the design, not in the code"]


@pytest.mark.req("ENV-60")
def test_gate_problems_passes_clean_p5():
    assert tp.gate_problems({"gate": "P5", "failures": [], "blocked": []}) == []
    assert tp.gate_problems({"gate": "P5", "failures": [{"label": "TST-001 test_x"}], "blocked": []})
    assert tp.gate_problems({"gate": "P6", "checks": [{"name": "home page loads", "ok": False, "detail": "500",
                                                       "blocking": True}]}) == ["P6 check failed: home page loads (500)"]
    assert tp.gate_problems({"gate": "P2"}) == [] and tp.gate_problems({"gate": "P3"}) == []


@pytest.mark.req("ENV-60")
def test_save_refuses_when_home_in_use(tmp_path):
    home = tmp_path / "home"
    (home / "projects" / "r1").mkdir(parents=True)
    sqlite3.connect(home / "checkpoints.sqlite").close()
    (home / "runs.json").write_text('[{"id": "r1"}]')
    holder = subprocess.Popen([sys.executable, "-c",
                               f"import time; f = open({str(home / 'checkpoints.sqlite')!r}, 'rb'); time.sleep(30)"])
    try:
        import time
        for _ in range(50):
            if tp.home_in_use(home):
                break
            time.sleep(0.1)
        with pytest.raises(SystemExit, match="in use"):
            tp.save(home, tmp_path / "beds", "kaffeekasse-p6")
    finally:
        holder.kill()
    holder.wait()
    tp.save(home, tmp_path / "beds", "kaffeekasse-p6")
    assert (tmp_path / "beds/kaffeekasse-p6/projects/r1").is_dir()
    restored = tmp_path / "home2"
    tp.restore(tmp_path / "beds", "kaffeekasse-p6", restored, guard=False)
    assert (restored / "runs.json").read_text() == '[{"id": "r1"}]'


@pytest.mark.req("ENV-60")
def test_reject_path_drives_the_real_run_manager(tmp_path):
    from tests.orchestrator.test_tickets import deployed
    m, run, view, t = deployed(tmp_path)
    out = tp.drive_path(m, run, {"open": {"kind": "requirement", "text": "Members can pay by card."}, "reject": True})
    assert out["problems"] == [] and out["end"].endswith("rejected")


@pytest.mark.req("ENV-60")
def test_build_and_restore_refuse_a_home_outside_the_test_beds(tmp_path):
    with pytest.raises(SystemExit, match="test beds"):
        tp.guard_home(tmp_path / ".env-home")
    tp.guard_home(tp.BEDS / "_home")


@pytest.mark.req("ENV-60")
def test_gate_problems_refuses_a_p2_finding():
    gate = {"gate": "P2", "items": [{"key": "class", "status": "finding"}, {"key": "use_case", "status": "approved"}]}
    assert tp.gate_problems(gate) == ["P2 class: finding"]

