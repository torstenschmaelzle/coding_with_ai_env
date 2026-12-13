"""ENV-64: on drift the developer chooses the direction of repair — code from design, or design from code."""
from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_tickets import deployed


def drifted(tmp_path):
    """A deployed project whose code grew a method the design does not have (a hand edit, a code ticket)."""
    m, run, view, t = deployed(tmp_path)
    booking = Path(view.values["project_root"]) / "03-code" / "app" / "booking.py"
    booking.write_text(booking.read_text() + "\n    def extend(self, minutes: int) -> None:\n        pass\n")
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "a placeholder so the gate is drawn again"})
    view = to_gate(m, run, "P7")
    return m, run, view, t


@pytest.mark.req("ENV-64", "ENV-63", "C2")
def test_the_ticket_queue_shows_the_drift_and_both_directions(tmp_path):
    m, run, view, _ = drifted(tmp_path)
    drift = view.gate["drift"]
    assert any("extend" in d["message"] and d["kind"] == "missing_in_design" for d in drift), drift
    assert next(d for d in drift if "extend" in d["message"])["file"] == "app/booking.py"
    assert "repair_drift" in view.gate["options"]


@pytest.mark.req("ENV-64", "C2")
def test_code_from_design_opens_a_code_ticket_on_the_drifted_file_and_reviews_it(tmp_path):
    m, run, view, t = drifted(tmp_path)
    calls = len(t.calls)
    m.resume(run, {"action": "repair_drift", "fields": {"direction": "code_from_design"}})
    view = to_gate(m, run, "P4")
    model = ArtefactStore(view.values["project_root"]).load()
    ticket = next(c for c in model.changes.values() if c.text.startswith("Bring the code in line"))
    assert ticket.kind == "code" and ticket.target == "app/booking.py" and "extend" in ticket.text
    assert [c["prompt"] for c in t.calls[calls:]] [:1] == ["code.all"], "the CodeAgent changes the file"
    assert any(i["key"] == "app/booking.py" and ticket.id in (i["note"] or "") for i in view.gate["items"])


@pytest.mark.req("ENV-64", "C2")
def test_design_from_code_opens_a_design_ticket_with_the_differences(tmp_path):
    m, run, view, t = drifted(tmp_path)
    m.resume(run, {"action": "repair_drift", "fields": {"direction": "design_from_code"}})
    m.wait(run)
    model = ArtefactStore(m.view(run).values["project_root"]).load()
    ticket = next(c for c in model.changes.values() if c.text.startswith("Bring the design in line"))
    assert ticket.kind == "design" and "extend" in ticket.text
    booking = next(k for k, c in model.classes.items() if c.name == "Booking")
    assert ticket.seeds == [booking] and "nothing else" in ticket.text, \
        "only the drifted class (tic-tac-toe 2026-12-12: one method changed 24 elements)"
    assert ticket.impact_summary, "it is worked at once: the DesignAgent's change is analysed for its impact"
    assert ticket.source == "drift"
    assert not [k for k in ticket.marks if k.startswith(("03-code/", "04-tests/"))], \
        "the code is the source here: no file or test is redone (tic-tac-toe 2026-12-12: 12 files, 13 test modules)"


@pytest.mark.req("ENV-63", "ENV-64", "C2")
def test_a_hand_edit_shows_as_drift_without_any_action(tmp_path):
    """Tic-tac-toe 2026-12-12: the developer added a method by hand while P7 waited; drift was computed only when
    the gate was built, so P7 never showed it and offered no repair. P7 reads the code again when it is shown."""
    m, run, view, _ = deployed(tmp_path)
    assert not view.gate["drift"]
    booking = Path(view.values["project_root"]) / "03-code" / "app" / "booking.py"
    booking.write_text(booking.read_text() + "\n    def extend(self, minutes: int) -> None:\n        pass\n")
    drift = m.view(run).gate["drift"]  # no action, only looking again
    assert any("extend" in d["message"] for d in drift), drift
