import json

import pytest
from pydantic import BaseModel

from env.llm.client import CacheMiss, LLMClient, LLMOutputError, Prompt
from env.llm.config import LLMConfig
from env.llm.transport import BudgetExhausted, Completion


class Questions(BaseModel):
    questions: list[str]


PROMPT = Prompt(name="clarify", version=1, system="You ask clarifying questions.",
                user="Description:\n{description}")


class FakeTransport:
    def __init__(self, *texts, error=None):
        self.texts = list(texts)
        self.calls = []
        self.error = error

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        self.calls.append({"model": model, "messages": messages, "temperature": temperature, "json_mode": json_mode})
        if self.error:
            raise self.error
        return Completion(text=self.texts.pop(0), prompt_tokens=100, completion_tokens=20)


def client(tmp_path, transport, mode="replay", limit=None):
    cfg = LLMConfig(api_key="sk-or-secret", mode=mode, cache_path=tmp_path / "llm.sqlite", daily_token_limit=limit)
    return LLMClient(cfg, transport)


GOOD = json.dumps({"questions": ["How long may a booking last?"]})


def call(c, description="room booking"):
    return c.call("RequirementsAgent", PROMPT, {"description": description}, Questions, phase="P1")


@pytest.mark.req("NFR-03")
def test_replay_calls_api_once_then_serves_from_cache(tmp_path):
    t = FakeTransport(GOOD)
    c = client(tmp_path, t)
    first, second = call(c), call(c)
    assert first.value == second.value == Questions(questions=["How long may a booking last?"])
    assert (first.cached, second.cached) == (False, True)
    assert (first.provenance, second.provenance) == ("LIVE", "REPLAY")
    assert len(t.calls) == 1
    assert t.calls[0]["temperature"] == 0 and t.calls[0]["json_mode"] is True


@pytest.mark.req("NFR-03")
def test_replay_strict_never_goes_live(tmp_path):
    call(client(tmp_path, FakeTransport(GOOD)))  # record it
    t = FakeTransport()
    strict = client(tmp_path, t, mode="replay-strict")
    assert call(strict).cached is True
    with pytest.raises(CacheMiss):
        call(strict, description="something never recorded")
    assert t.calls == []


def test_live_mode_ignores_cache_and_does_not_store(tmp_path):
    t = FakeTransport(GOOD, GOOD)
    live = client(tmp_path, t, mode="live")
    assert [call(live).cached, call(live).cached] == [False, False]
    with pytest.raises(CacheMiss):
        call(client(tmp_path, FakeTransport(), mode="replay-strict"))


def test_record_mode_always_calls_and_overwrites(tmp_path):
    t = FakeTransport(GOOD, json.dumps({"questions": ["newer"]}))
    rec = client(tmp_path, t, mode="record")
    call(rec)
    assert call(rec).value.questions == ["newer"]
    assert call(client(tmp_path, FakeTransport(), mode="replay-strict")).value.questions == ["newer"]


def test_cache_key_depends_on_prompt_version_and_input(tmp_path):
    t = FakeTransport(GOOD, GOOD, GOOD)
    c = client(tmp_path, t)
    call(c)
    call(c, description="other")
    c.call("RequirementsAgent", Prompt(**{**PROMPT.__dict__, "version": 2}), {"description": "room booking"},
           Questions, phase="P1")
    assert len(t.calls) == 3


@pytest.mark.req("ENV-05", "NFR-06")
def test_invalid_json_is_repaired_at_most_twice(tmp_path):
    t = FakeTransport("Sure! {questions: [oops", "```json\n" + GOOD + "\n```")
    result = call(client(tmp_path, t))
    assert result.value.questions == ["How long may a booking last?"]
    assert result.repairs == 1
    repair_prompt = t.calls[1]["messages"][-1]["content"]
    assert "Sure! {questions: [oops" in repair_prompt and "questions" in repair_prompt

    t = FakeTransport("bad", "still bad", "nope")
    with pytest.raises(LLMOutputError, match="2 repair"):
        call(client(tmp_path, t), description="x")
    assert len(t.calls) == 3


@pytest.mark.req("NFR-04")
def test_ledger_counts_tokens_per_agent_and_phase(tmp_path):
    c = client(tmp_path, FakeTransport(GOOD))
    call(c)
    call(c)
    [row] = c.ledger.summary()
    assert row == {"agent": "RequirementsAgent", "phase": "P1", "calls": 2, "cached": 1,
                   "prompt_tokens": 100, "completion_tokens": 20}


@pytest.mark.req("NFR-03")
def test_daily_token_limit_raises_budget_exhausted_before_calling(tmp_path):
    t = FakeTransport(GOOD, GOOD)
    c = client(tmp_path, t, limit=100)
    call(c)  # 120 tokens used >= limit of 100
    with pytest.raises(BudgetExhausted):
        call(c, description="another")
    assert len(t.calls) == 1
    assert call(c).cached is True, "replays still work when the budget is exhausted"


def test_budget_error_from_provider_propagates(tmp_path):
    with pytest.raises(BudgetExhausted):
        call(client(tmp_path, FakeTransport(error=BudgetExhausted("daily limit"))))


def test_api_key_never_shown(tmp_path):
    c = client(tmp_path, FakeTransport(GOOD))
    assert "sk-or-secret" not in repr(c.config)
    assert "sk-or-secret" not in str(c.config)


@pytest.mark.req("NFR-04")
def test_reasoning_level_is_part_of_the_cache_key(tmp_path):
    """A replay must never serve an answer produced with a different reasoning setting."""
    from env.llm.client import LLMClient, Prompt
    from env.llm.config import LLMConfig
    from pydantic import BaseModel

    class Out(BaseModel):
        a: int

    seen = []

    class T:
        def complete(self, model, messages, temperature, json_mode, reasoning=None):
            from env.llm.transport import Completion
            seen.append(reasoning)
            return Completion('{"a": 1}', 1, 1)
    p = Prompt("x", 1, "[prompt:x] s", "u")
    for level in ("low", "off", "low"):
        LLMClient(LLMConfig(api_key="k", mode="replay", cache_path=tmp_path / "c.sqlite", reasoning=level), T()).call("A", p, {}, Out)
    assert seen == ["low", "off"], "second 'low' call is a cache hit, 'off' is not"


@pytest.mark.req("ENV-05", "NFR-04")
def test_an_answer_that_stays_invalid_is_not_replayed(tmp_path):
    """Review 2026-11-19: the invalid answer and its failed repairs stayed in the cache, so in replay mode
    "retry" at the error gate served the same failure forever."""
    with pytest.raises(LLMOutputError):
        call(client(tmp_path, FakeTransport("bad", "still bad", "nope")))
    t = FakeTransport(GOOD)
    assert call(client(tmp_path, t)).value.questions == ["How long may a booking last?"]
    assert len(t.calls) == 1, "the retry asks the model again"
    assert call(client(tmp_path, FakeTransport(), mode="replay-strict")).cached, "a good answer is still recorded"
