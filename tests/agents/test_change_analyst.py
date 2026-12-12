"""The ChangeAnalyst's view of what was agreed (final run 2026-12-12)."""
import pytest

from env.agents.change import ChangeAnalyst
from env.artefacts.model import Clarification, Meta, ProjectModel
from tests.fakes import scripted_llm


@pytest.mark.req("ENV-60")
def test_the_analyst_sees_the_p1_answers_and_calls_a_crash_a_bug(tmp_path):
    """Departure board 2026-12-12: CLR-011 said which station name the API gets; the bug against it was called a
    requirement change. Tic-tac-toe the same day: an HTTP 500 was called a requirement change."""
    llm, t = scripted_llm(tmp_path, {"change.analyse": [
        {"level": "bug", "target": "app/main.py", "seeds": [], "reason": "a 500 is a defect"}]})
    model = ProjectModel(meta=Meta(name="board"), clarifications={"CLR-011": Clarification(
        id="CLR-011", name="Station name", question="What does the API get?", answer="the exact station name")})
    r = ChangeAnalyst(llm).analyse(model, "POST /move with bad JSON gives 500", "P7", [], tmp_path, deployed=True)
    assert r.value.level == "bug"
    [call] = t.calls
    system, user = call["messages"][0]["content"], call["messages"][1]["content"]
    assert "CLR-011: What does the API get? — the exact station name" in user
    assert "HTTP 500 is always a bug" in system
