"""ADR 0029: under the tiered Claude profile, the model and the reasoning effort follow the step — Opus where a
mistake is costliest (design, critique, repair), Sonnet for the volume work, Haiku for simple checks."""

import pytest
from pydantic import BaseModel

from env.llm.client import LLMClient, Prompt
from env.llm.config import LLMConfig
from env.llm.providers import HAIKU, OPUS, SONNET, TIERED, route
from env.llm.transport import Completion


class Out(BaseModel):
    ok: bool


@pytest.mark.req("NFR-04")
@pytest.mark.parametrize("agent, prompt, expected", [
    ("DesignAgent", "design.classes", (OPUS, "high")),
    ("DesignCritic", "design.critique", (OPUS, "high")),
    ("RepairAgent", "repair.session", (OPUS, "high")),
    ("CodeAgent", "code.class", (SONNET, "high")),
    ("TestAgent", "test.unit", (SONNET, "medium")),
    ("RequirementsAgent", "requirements.draft", (SONNET, "medium")),
    ("RequirementsAgent", "requirements.check", (HAIKU, "default")),
    ("CodeAgent/json_repair", "json_repair", (HAIKU, "default")),
    ("SomethingNew", "x", (SONNET, "medium")),
])
def test_each_step_gets_its_model_and_effort(agent, prompt, expected):
    assert route(TIERED, agent, prompt) == expected
    assert route("deepseek/deepseek-v4.1-flash-1017", agent, prompt) == ("deepseek/deepseek-v4.1-flash-1017", None)


@pytest.mark.req("NFR-04")
def test_the_client_calls_the_routed_model_and_records_it(tmp_path):
    class Rec:
        def __init__(self):
            self.calls = []

        def complete(self, model, messages, temperature, json_mode, reasoning=None):
            self.calls.append((model, reasoning))
            return Completion('{"ok": true}', 10, 1)
    t = Rec()
    c = LLMClient(LLMConfig(api_key="", anthropic_api_key="k", model=TIERED, mode="live",
                            cache_path=tmp_path / "c.sqlite"), t)
    p = Prompt(name="design.classes", version=1, system="s", user="u")
    c.call("DesignAgent", p, {}, Out)
    c.call("RequirementsAgent", Prompt(name="requirements.check", version=1, system="s", user="u"), {}, Out)
    assert t.calls == [("claude-opus-5-5", "high"), ("claude-haiku-5-5", None)], "wire names, Haiku without effort"
    import sqlite3
    models = [m for (m,) in sqlite3.connect(tmp_path / "c.sqlite").execute("select model from calls order by rowid")]
    assert models == [OPUS, HAIKU], "the ledger prices each call with the model that answered"


@pytest.mark.req("NFR-04")
@pytest.mark.parametrize("agent, prompt, effort", [
    ("DesignAgent", "design.classes", "high"), ("RepairAgent", "repair.session", "high"),
    ("ChangeAnalyst", "change.analyse", "high"), ("CodeAgent", "code.class", "high"),
    ("TestAgent", "test.unit", "medium"), ("RequirementsAgent", "requirements.draft", "medium"),
    ("RequirementsAgent", "requirements.check", "low"), ("CodeAgent/json_repair", "json_repair", "low"),
])
def test_the_lab_key_profile_keeps_its_one_model_and_varies_the_effort(agent, prompt, effort):
    """ADR 0004: the course key allows only DeepSeek V4.1 Flash — so the tier is the reasoning effort."""
    from env.llm.providers import DEEPSEEK, DEEPSEEK_TIERED
    assert route(DEEPSEEK_TIERED, agent, prompt) == (DEEPSEEK, effort)


@pytest.mark.req("NFR-04")
def test_the_lab_key_profile_sends_the_one_model_with_its_effort(tmp_path):
    from env.llm.providers import DEEPSEEK_TIERED

    class Rec:
        def __init__(self):
            self.calls = []

        def complete(self, model, messages, temperature, json_mode, reasoning=None):
            self.calls.append((model, reasoning))
            return Completion('{"ok": true}', 10, 1)
    t = Rec()
    c = LLMClient(LLMConfig(api_key="k", model=DEEPSEEK_TIERED, mode="live", cache_path=tmp_path / "c.sqlite"), t)
    assert c.config.provider == "openrouter"
    c.call("DesignAgent", Prompt(name="design.classes", version=1, system="s", user="u"), {}, Out)
    c.call("TestAgent", Prompt(name="test.unit", version=1, system="s", user="u"), {}, Out)
    assert t.calls == [("deepseek/deepseek-v4.1-flash-1017", "high"), ("deepseek/deepseek-v4.1-flash-1017", "medium")]
