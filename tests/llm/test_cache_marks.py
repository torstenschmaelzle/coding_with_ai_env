"""Claude over OpenRouter: the system prompt and the newest message carry a cache mark (2026-12-05)."""
import pytest

from env.llm.transport import _anthropic_cache_marks


@pytest.mark.req("ENV-50")
def test_the_system_prompt_and_the_newest_message_are_marked_for_the_cache():
    msgs = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
            {"role": "tool", "tool_call_id": "1", "content": "file text"}]
    out = _anthropic_cache_marks(msgs)
    assert out[0]["content"] == [{"type": "text", "text": "rules", "cache_control": {"type": "ephemeral"}}]
    assert out[3]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert out[1]["content"] == "task" and out[2]["content"] is None, "the rest is left as it was"
    assert msgs[0]["content"] == "rules", "the caller's messages are not changed"


@pytest.mark.req("ENV-50")
def test_claude_stays_with_one_host_and_the_charged_cost_is_read(monkeypatch):
    """A cache lives at one provider: "sort by throughput" hopped between hosts and never hit it."""
    import httpx
    from env.llm.transport import OpenRouterTransport
    sent = []

    def post(self, body):
        sent.append(body)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}],
                                          "usage": {"prompt_tokens": 5, "completion_tokens": 1, "cost": 0.0123,
                                                    "prompt_tokens_details": {"cached_tokens": 4}}})
    monkeypatch.setattr(OpenRouterTransport, "_post", post)
    t = OpenRouterTransport("https://openrouter.ai/api/v1", "k")
    c = t.complete("anthropic/claude-opus-5.5", [{"role": "user", "content": "hi"}], 0, False)
    assert sent[0]["provider"] == {"order": ["anthropic"], "allow_fallbacks": True}
    assert c.cost == 0.0123 and c.cache_read_tokens == 4
    t.complete("deepseek/deepseek-v4.1-flash-1017", [{"role": "user", "content": "hi"}], 0, False)
    assert sent[1]["provider"] == {"sort": "throughput"}
