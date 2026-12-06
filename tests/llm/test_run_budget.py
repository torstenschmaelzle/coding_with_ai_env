"""A hard dollar cap per run (ENV_RUN_BUDGET_USD): run 2026-12-05 spent $6 in the design phase alone, with no
limit anywhere but the provider's daily one."""
import pytest
from pydantic import BaseModel

from env.agents.prompts import load_prompt
from env.llm import usage
from env.llm.transport import BudgetExhausted
from tests.fakes import scripted_llm


def slots(text: str) -> dict:
    return {"description": text, "answered": "(none)", "max_rounds": 2, "platform": "web", "round": 1}


class Answer(BaseModel):
    questions: list = []
    ready: bool = True


@pytest.mark.req("NFR-06")
def test_a_run_stops_calling_the_model_once_its_budget_is_spent(tmp_path, monkeypatch):
    monkeypatch.setenv("ENV_RUN_BUDGET_USD", "0.0001")
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [{"questions": [], "ready": True}]})
    prompt = load_prompt("requirements.clarify")
    with usage.scope("run-a"):
        llm.call("RequirementsAgent", prompt, slots("x"), Answer, phase="P1")
        llm._run_usd["run-a"] = 1.0  # what the provider charged so far
        with pytest.raises(BudgetExhausted, match="budget"):
            llm.call("RequirementsAgent", prompt, slots("y"), Answer, phase="P1")
    with usage.scope("run-b"):  # another run has its own budget
        llm.call("RequirementsAgent", prompt, slots("z"), Answer, phase="P1")
    assert len(t.calls) == 2
