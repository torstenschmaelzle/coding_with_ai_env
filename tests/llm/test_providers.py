"""Any key works (ADR 0024): OpenRouter, Anthropic or OpenAI, chosen by the keys that are set, switchable at run time,
each call recorded and priced with its model."""

import json

import httpx
import pytest
from anthropic.types import Message

from env.llm import usage
from env.llm.anthropic_transport import JSON_ONLY, AnthropicTransport, to_anthropic
from env.llm.cache import Ledger
from env.llm.client import LLMClient, Prompt, _decode, _encode
from env.llm.config import LLMConfig, MissingApiKey
from env.llm.providers import default_model, offered, provider_of, wire_name
from env.llm.transport import Completion, LLMError, OpenAITransport, OpenRouterTransport
from tests.llm.test_tool_loop import ANSWER, ask, box, tool_call  # noqa: F401 (box is a fixture)


@pytest.mark.req("NFR-03")
def test_a_model_name_says_its_provider_and_the_lab_model_keeps_its_plain_name():
    assert provider_of("anthropic:claude-opus-5-5") == "anthropic" and wire_name("anthropic:claude-opus-5-5") == "claude-opus-5-5"
    assert provider_of("openai:gpt-5") == "openai" and wire_name("openai:gpt-5") == "gpt-5"
    assert provider_of("deepseek/deepseek-v4.1-flash-1017") == "openrouter"
    assert wire_name("deepseek/deepseek-v4.1-flash:free") == "deepseek/deepseek-v4.1-flash:free", "':' in OpenRouter names"


@pytest.mark.req("NFR-03")
def test_the_first_provider_with_a_key_decides_unless_a_model_is_named(monkeypatch, tmp_path):
    for k in ("OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    none = tmp_path / "none.env"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    cfg = LLMConfig.from_env(none)
    assert cfg.model == "anthropic:tiered" and cfg.provider == "anthropic", "the tiered profile (ADR 0029)"
    assert "sk-ant-secret" not in str(cfg) + repr(cfg) and "providers with a key: anthropic" in str(cfg)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-lab")
    assert LLMConfig.from_env(none).model == "deepseek/deepseek-v4.1-flash-1017", "the lab key comes first (ADR 0004)"
    monkeypatch.setenv("LLM_MODEL", "anthropic:claude-sonnet-5-5")
    assert LLMConfig.from_env(none).model == "anthropic:claude-sonnet-5-5"
    assert default_model({}) == "deepseek/deepseek-v4.1-flash-1017"


@pytest.mark.req("NFR-03", "NFR-04")
def test_only_models_with_a_key_are_offered_and_switching_needs_a_key(tmp_path):
    cfg = LLMConfig(api_key="sk-or", anthropic_api_key="sk-ant", cache_path=tmp_path / "l.sqlite")
    names = [m.name for m in offered(cfg.keys, cfg.model)]
    assert "anthropic:claude-opus-5-5" in names and "anthropic:claude-haiku-5-5" in names
    assert "openai:gpt-5" not in names, "no OpenAI key"
    c = LLMClient(cfg)
    c.use_model("anthropic:claude-sonnet-5-5")
    assert isinstance(c.transport, AnthropicTransport) and cfg.price() == (2.0, 10.0)
    c.use_model("deepseek/deepseek-v4.1-flash-1017")
    assert isinstance(c.transport, OpenRouterTransport)
    with pytest.raises(MissingApiKey, match="OPENAI_API_KEY is not set"):
        c.use_model("openai:gpt-5")
    assert cfg.model == "deepseek/deepseek-v4.1-flash-1017", "a refused switch changes nothing"


# ---------- Anthropic transport with the official SDK (a fake client returns real SDK objects)

def message(*content, stop="end_turn", **usage_):
    return Message.model_validate({"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                                   "content": list(content), "stop_reason": stop, "stop_sequence": None,
                                   "usage": {"input_tokens": 100, "output_tokens": 20, **usage_}})


class FakeAnthropic:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.messages = self

    def create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs)))
        return self.replies.pop(0)


THINK = {"type": "thinking", "thinking": "", "signature": "sig-1"}


@pytest.mark.req("NFR-03", "ENV-05")
def test_anthropic_requests_use_its_own_shape():
    fake = FakeAnthropic(message({"type": "text", "text": ANSWER}, cache_read_input_tokens=900))
    t = AnthropicTransport("k", client=fake)
    c = t.complete("claude-opus-5-5", [{"role": "system", "content": "You design."},
                                       {"role": "user", "content": "Go"}], 0, True, "low")
    [r] = fake.requests
    assert r["system"].startswith("You design.") and r["system"].endswith(JSON_ONLY)
    assert r["messages"] == [{"role": "user", "content": "Go"}] and r["output_config"] == {"effort": "low"}
    assert "temperature" not in r, "current Claude models reject sampling parameters"
    assert r["cache_control"] == {"type": "ephemeral"}, "the stable system prompt is cached"
    assert c.text == ANSWER and c.prompt_tokens == 1000 and c.completion_tokens == 20, "cached input counts"


@pytest.mark.req("ENV-05")
def test_a_refusal_is_an_error_not_an_empty_answer():
    t = AnthropicTransport("k", client=FakeAnthropic(message(stop="refusal")))
    with pytest.raises(LLMError, match="declined"):
        t.complete("claude-opus-5-5", [{"role": "user", "content": "x"}], 0, True)


@pytest.mark.req("NFR-01", "NFR-03")
def test_a_tool_round_keeps_claudes_thinking_and_sends_all_results_in_one_message():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tool_calls": [tool_call("a", {"id": "X"}), tool_call("b", {}, 2)],
             "provider_content": [THINK, {"type": "tool_use", "id": "call_1", "name": "a", "input": {"id": "X"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "r1"},
            {"role": "tool", "tool_call_id": "call_2", "content": "r2"}]
    out = to_anthropic(msgs)
    assert out[1] == {"role": "assistant", "content": msgs[2]["provider_content"]}, "thinking sent back unchanged"
    assert out[2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "call_1", "content": "r1"},
        {"type": "tool_result", "tool_use_id": "call_2", "content": "r2"}]}


@pytest.mark.req("NFR-01", "NFR-03", "NFR-04")
def test_the_tool_loop_runs_on_claude_and_replays_from_the_cache(tmp_path, box):
    replies = [message(THINK, {"type": "tool_use", "id": "toolu_1", "name": "read_element", "input": {"id": "REQ-001"}},
                       stop="tool_use"),
               message(THINK, {"type": "text", "text": ANSWER})]
    fake = FakeAnthropic(*replies)
    cfg = LLMConfig(anthropic_api_key="k", model="anthropic:claude-opus-5-5", mode="replay",
                    cache_path=tmp_path / "llm.sqlite")
    r = ask(LLMClient(cfg, AnthropicTransport("k", client=fake)), box)
    assert r.value.summary.startswith("REQ-001") and r.rounds == 2
    second = fake.requests[1]
    assert second["tools"][0]["name"] and "input_schema" in second["tools"][0]
    assert second["messages"][1]["content"][0] == THINK, "round 2 carries round 1's thinking block"
    assert second["messages"][2]["content"][0]["type"] == "tool_result"
    from env.tools import ToolContext, Toolbox
    fresh = Toolbox(ToolContext(tmp_path / "p"), ("read_element", "tickets"))  # a new step: no remembered calls
    again = ask(LLMClient(cfg, AnthropicTransport("k", client=FakeAnthropic())), fresh)
    assert again.cached and again.value == r.value, "replayed with the thinking blocks, no call"


@pytest.mark.req("NFR-04")
def test_a_tool_round_with_provider_blocks_survives_the_cache():
    c = Completion("", 5, 1, tool_calls=[tool_call("a", {})], provider_content=[THINK])
    assert _decode(_encode(c), 5, 1) == c


# ---------- OpenAI and OpenRouter

def capture(reply=None):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=reply or {"choices": [{"message": {"content": "{}"}}], "usage": {}})
    return seen, httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.req("NFR-03")
def test_openai_gets_reasoning_effort_and_no_temperature():
    seen, http = capture()
    OpenAITransport("https://api.openai.com/v1", "k", client=http).complete(
        "gpt-5", [{"role": "user", "content": "x", "provider_content": [THINK]}], 0, True, "off")
    [b] = seen
    assert "temperature" not in b and b["reasoning_effort"] == "minimal" and b["model"] == "gpt-5"
    assert b["messages"] == [{"role": "user", "content": "x"}], "Anthropic's blocks never reach another provider"
    seen, http = capture()
    OpenRouterTransport("https://openrouter.ai/api/v1", "k", client=http).complete(
        "deepseek/deepseek-v4.1-flash-1017", [{"role": "user", "content": "x"}], 0, True, "low")
    assert seen[0]["temperature"] == 0 and seen[0]["reasoning"] == {"effort": "low"}, "OpenRouter unchanged"


# ---------- cost per model

@pytest.mark.req("NFR-04", "ENV-05")
def test_a_run_that_switched_models_is_priced_per_model(tmp_path):
    ledger, cfg = Ledger(tmp_path / "l.sqlite"), LLMConfig()
    with usage.scope("run-1"):
        ledger.record("DesignAgent", "P2", "p", False, 1_000_000, 100_000, model="deepseek/deepseek-v4.1-flash-1017")
        ledger.record("DesignAgent", "P2", "p", False, 1_000_000, 100_000, model="anthropic:claude-opus-5-5")
    p2 = ledger.run_usage("run-1", price=cfg.price)["phases"]["P2"]
    assert p2["usd"] == pytest.approx(0.04 + 6.0), "$0.02+$0.02 for DeepSeek, $4+$2 for Opus"
    assert sorted(p2["models"]) == ["anthropic:claude-opus-5-5", "deepseek/deepseek-v4.1-flash-1017"]


@pytest.mark.req("ENV-05")
def test_anthropic_never_gets_an_empty_text_block():
    """Live run 2026-12-03: an analysis failed with 400 "text content blocks must be non-empty" — Claude's own
    tool round held an empty text block, sent back as it was."""
    from env.llm.anthropic_transport import to_anthropic
    msgs = to_anthropic([
        {"role": "user", "content": "Why does it fail?"},
        {"role": "assistant", "content": "", "provider_content": [
            {"type": "text", "text": ""},
            {"type": "tool_use", "id": "t1", "name": "locate_symbol", "input": {"ref": "OP-016"}}]},
        {"role": "tool", "tool_call_id": "t1", "content": ""},
        {"role": "assistant", "content": ""},
        {"role": "user", "content": ""}])
    texts = [b for m in msgs for b in (m["content"] if isinstance(m["content"], list) else
                                       [{"type": "text", "text": m["content"]}]) if b.get("type") == "text"]
    assert texts and all(b["text"].strip() for b in texts), msgs
    assert msgs[1]["content"] == [{"type": "tool_use", "id": "t1", "name": "locate_symbol", "input": {"ref": "OP-016"}}]
    assert msgs[2]["content"][0]["content"], "an empty tool result says so"
