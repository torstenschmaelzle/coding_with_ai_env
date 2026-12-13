"""ADR 0028: reasoning effort per agent — the repair and design steps think harder than the rest."""

import pytest

from env.llm.client import LLMClient, Prompt
from env.llm.config import AGENT_REASONING, LLMConfig, parse_agent_reasoning
from env.llm.transport import Completion
from pydantic import BaseModel


class Out(BaseModel):
    ok: bool


class Recorder:
    def __init__(self):
        self.reasoning = []

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        self.reasoning.append(reasoning)
        return Completion('{"ok": true}', 10, 1)


@pytest.mark.req("NFR-04")
def test_each_agent_calls_with_its_own_reasoning_effort(tmp_path):
    t = Recorder()
    c = LLMClient(LLMConfig(api_key="x", mode="replay", cache_path=tmp_path / "c.sqlite"), t)
    p = Prompt(name="p", version=1, system="s", user="u")
    c.call("RepairAgent", p, {}, Out)
    c.call("TestAgent", p, {}, Out)
    c.call("RepairAgent", p, {}, Out)  # cached
    assert t.reasoning == ["high", "low"], "a different effort is a different cache entry, the same one replays"


@pytest.mark.req("NFR-04")
def test_the_efforts_are_configurable_and_can_be_switched_off(monkeypatch, tmp_path):
    assert parse_agent_reasoning(None) == AGENT_REASONING
    assert parse_agent_reasoning("") == {}
    assert parse_agent_reasoning("RepairAgent=medium, TestAgent=high") == {"RepairAgent": "medium", "TestAgent": "high"}
    monkeypatch.setenv("LLM_REASONING_AGENTS", "")
    cfg = LLMConfig.from_env(tmp_path / "none.env")
    assert cfg.reasoning_for("RepairAgent") == cfg.reasoning == "low"
    assert LLMConfig().reasoning_for("RepairAgent/json_repair") == "high", "its repairs think as much"
    with pytest.raises(ValueError):
        LLMConfig(agent_reasoning={"RepairAgent": "very"})
