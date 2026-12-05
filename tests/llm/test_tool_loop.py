"""The tool loop of LLMClient (ADR 0018): tool rounds without JSON mode, then one structured answer without tools;
stopped by the model answering, the round cap, the token budget, the time limit or a repeated call."""

import json

import pytest
from pydantic import BaseModel

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient, Prompt
from env.llm.config import LLMConfig
from env.llm.transport import Completion
from env.tools import ToolContext, Toolbox


class Summary(BaseModel):
    summary: str


PROMPT = Prompt(name="analyse", version=1, system="You analyse a design.", user="Question: {q}")
ANSWER = json.dumps({"summary": "REQ-001 is about booking"})


def tool_call(name, args, n=1):
    return {"id": f"call_{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


class ToolTransport:
    supports_tools = True

    def __init__(self, *replies, tokens=100):
        self.replies, self.calls, self.tokens = list(replies), [], tokens

    def complete(self, model, messages, temperature, json_mode, reasoning=None, tools=None):
        self.calls.append({"messages": [dict(m) for m in messages], "json_mode": json_mode, "tools": tools})
        r = self.replies.pop(0)
        if isinstance(r, list):  # a tool round
            return Completion("", self.tokens, 10, tool_calls=r)
        return Completion(r, self.tokens, 10)


@pytest.fixture
def box(tmp_path):
    ArtefactStore(tmp_path / "p").init("Demo")
    return Toolbox(ToolContext(tmp_path / "p"), ("read_element", "tickets"))


def client(tmp_path, t, **cfg):
    return LLMClient(LLMConfig(api_key="x", mode=cfg.pop("mode", "replay"), cache_path=tmp_path / "llm.sqlite", **cfg), t)


def ask(c, box, rounds=8, q="What is REQ-001?"):
    return c.call("FailureAnalyst", PROMPT, {"q": q}, Summary, phase="P6", tools=box, max_rounds=rounds)


@pytest.mark.req("NFR-01", "ENV-04")
def test_tools_run_then_one_structured_answer_without_tools(tmp_path, box):
    t = ToolTransport([tool_call("read_element", {"id": "REQ-001"}), tool_call("tickets", {}, 2)], "Done looking.", ANSWER)
    r = ask(client(tmp_path, t), box)
    assert r.value.summary.startswith("REQ-001") and r.rounds == 2 and r.stop == "answered"
    assert r.tool_calls == ['read_element({"id": "REQ-001"})', "tickets({})"]
    tool_round, final = t.calls[0], t.calls[-1]
    assert tool_round["json_mode"] is False and tool_round["tools"], "DeepSeek ignores tools in JSON mode (Q27)"
    assert final["json_mode"] is True and final["tools"] is None
    sent = [m for m in final["messages"] if m["role"] == "tool"]
    assert len(sent) == 2 and "no element REQ-001" in sent[0]["content"] and "no tickets" in sent[1]["content"]


@pytest.mark.req("NFR-06")
def test_an_answer_that_is_already_valid_json_needs_no_extra_call(tmp_path, box):
    t = ToolTransport(ANSWER)
    r = ask(client(tmp_path, t), box)
    assert r.value.summary and len(t.calls) == 1 and r.rounds == 1 and r.tool_calls == []


@pytest.mark.req("NFR-01", "ENV-05")
def test_the_round_cap_forces_an_answer(tmp_path, box):
    t = ToolTransport(*[[tool_call("read_element", {"id": f"REQ-00{i}"})] for i in range(1, 4)], ANSWER)
    r = ask(client(tmp_path, t), box, rounds=3)
    assert r.rounds == 3 and r.stop == "round_cap" and len(t.calls) == 4 and t.calls[-1]["tools"] is None


@pytest.mark.req("NFR-01")
def test_the_same_call_again_is_named_and_a_third_time_ends_the_loop(tmp_path, box):
    same = [tool_call("read_element", {"id": "REQ-001"})]
    t = ToolTransport(same, same, same, same, ANSWER)
    r = ask(client(tmp_path, t), box)
    assert r.stop == "stuck" and r.rounds == 3
    second = [m for m in t.calls[2]["messages"] if m["role"] == "tool"][-1]["content"]
    assert second.startswith("You already called read_element")


@pytest.mark.req("NFR-04")
def test_the_token_budget_withdraws_the_tools(tmp_path, box):
    t = ToolTransport([tool_call("tickets", {})], [tool_call("tickets", {"state": "open"}, 2)], ANSWER, tokens=5000)
    r = ask(client(tmp_path, t, tool_token_budget=6000), box)
    assert r.stop == "token_budget" and r.rounds == 2 and t.calls[-1]["tools"] is None


@pytest.mark.req("NFR-04")
def test_the_time_limit_withdraws_the_tools(tmp_path, box):
    t = ToolTransport(ANSWER)
    r = ask(client(tmp_path, t, tool_timeout=0), box)
    assert r.stop == "timeout" and r.rounds == 0 and t.calls[0]["tools"] is None


@pytest.mark.req("NFR-02")
def test_a_tool_the_step_may_not_use_is_refused(tmp_path, box):
    t = ToolTransport([tool_call("what_if", {"ids": ["REQ-001"]})], ANSWER)
    ask(client(tmp_path, t), box)
    refused = [m for m in t.calls[-1]["messages"] if m["role"] == "tool"][0]["content"]
    assert "not available to you" in refused


@pytest.mark.req("NFR-03")
def test_tool_rounds_are_replayed_from_the_cache(tmp_path, box):
    t = ToolTransport([tool_call("tickets", {})], "ok", ANSWER)
    first = ask(client(tmp_path, t), box)
    again = ToolTransport()
    second = ask(client(tmp_path, again, mode="replay-strict"), Toolbox(box.ctx, box.allowed))
    assert second.value == first.value and second.cached and again.calls == []
    assert second.tool_calls == first.tool_calls


@pytest.mark.req("NFR-03")
def test_a_transport_without_tools_gets_a_plain_structured_call(tmp_path, box):
    class Plain:
        def __init__(self):
            self.calls = []

        def complete(self, model, messages, temperature, json_mode, reasoning=None):
            self.calls.append(json_mode)
            return Completion(ANSWER, 10, 10)
    t = Plain()
    r = ask(client(tmp_path, t), box)
    assert r.value.summary and t.calls == [True] and r.rounds == 0


@pytest.mark.req("NFR-03")
def test_replay_strict_serves_a_call_recorded_without_tools(tmp_path, box):
    """Recorded by a transport without tool support (or before the step had tools): replay must not miss."""
    class Plain:
        def complete(self, model, messages, temperature, json_mode, reasoning=None):
            return Completion(ANSWER, 10, 10)
    recorded = ask(client(tmp_path, Plain(), mode="record"), box)
    replayed = ask(LLMClient(LLMConfig(api_key="", mode="replay-strict", cache_path=tmp_path / "llm.sqlite")), box)
    assert replayed.value == recorded.value and replayed.cached and replayed.rounds == 0


@pytest.mark.req("NFR-04")
def test_a_dollar_budget_ends_the_session_and_replaces_the_token_cap(tmp_path, box):
    """A session with a USD budget runs past the token cap (a cheap model gets room) and stops at the dollars:
    1M prompt tokens at $2/M are $2 a round, so a $5 budget allows three rounds."""
    t = ToolTransport(*[[tool_call("read_element", {"id": f"REQ-00{i}"})] for i in range(1, 4)], ANSWER,
                      tokens=1_000_000)
    c = client(tmp_path, t, tool_token_budget=6000, price_in=2.0, price_out=0.0, model="test/priced-model")
    r = c.call("FailureAnalyst", PROMPT, {"q": "?"}, Summary, phase="P6", tools=box, max_rounds=10, usd_budget=5.0)
    assert r.stop == "budget" and r.rounds == 3 and t.calls[-1]["tools"] is None


@pytest.mark.req("NFR-04")
def test_a_replayed_round_costs_nothing_against_the_dollar_budget(tmp_path, box):
    rounds = [[tool_call("read_element", {"id": f"REQ-00{i}"})] for i in range(1, 3)]
    first = client(tmp_path, ToolTransport(*rounds, ANSWER, tokens=1_000_000), price_in=2.0, price_out=0.0, model="test/priced-model")
    first.call("FailureAnalyst", PROMPT, {"q": "?"}, Summary, phase="P6", tools=box, max_rounds=10, usd_budget=5.0)
    again = client(tmp_path, ToolTransport(tokens=1), price_in=2.0, price_out=0.0, model="test/priced-model")  # everything from the cache
    fresh = Toolbox(ToolContext(tmp_path / "p"), ("read_element", "tickets"))  # a new session: no call history
    r = again.call("FailureAnalyst", PROMPT, {"q": "?"}, Summary, phase="P6", tools=fresh, max_rounds=10,
                   usd_budget=0.5)
    assert r.stop == "answered" and r.rounds == 3


@pytest.mark.req("NFR-04")
def test_the_dollar_budget_counts_what_the_provider_charged(tmp_path, box):
    """2026-12-05: our price table said $0.80 for a day OpenRouter billed $10. When the provider reports the
    cost of a call, that is what the budget counts: $2 a round here, though the table prices it at nothing."""
    class Charged(ToolTransport):
        def complete(self, *a, **k):
            c = super().complete(*a, **k)
            c.cost = 2.0
            return c
    t = Charged(*[[tool_call("read_element", {"id": f"REQ-00{i}"})] for i in range(1, 4)], ANSWER, tokens=10)
    c = client(tmp_path, t, price_in=0.0, price_out=0.0, model="test/priced-model")
    r = c.call("FailureAnalyst", PROMPT, {"q": "?"}, Summary, phase="P6", tools=box, max_rounds=10, usd_budget=5.0)
    assert r.stop == "budget" and r.rounds == 3
