import json

import httpx
import pytest

from env.llm.transport import BudgetExhausted, LLMError, OpenRouterTransport


def transport(handler):
    return OpenRouterTransport("https://openrouter.test/api/v1", "sk-or-secret",
                               client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_sends_openai_compatible_request_and_parses_usage():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})

    c = transport(handler).complete("deepseek/x", [{"role": "user", "content": "hi"}], 0, True)
    assert (c.text, c.prompt_tokens, c.completion_tokens) == ("{}", 7, 3)
    assert seen["auth"] == "Bearer sk-or-secret"
    assert seen["url"] == "https://openrouter.test/api/v1/chat/completions"
    assert seen["body"]["model"] == "deepseek/x" and seen["body"]["temperature"] == 0
    assert seen["body"]["response_format"] == {"type": "json_object"}


@pytest.mark.req("NFR-03")
def test_payment_required_means_budget_exhausted():
    t = transport(lambda r: httpx.Response(402, json={"error": {"message": "daily limit reached"}}))
    with pytest.raises(BudgetExhausted, match="daily limit"):
        t.complete("m", [], 0, False)


@pytest.mark.req("ENV-05")
def test_other_errors_are_reported_without_the_key():
    t = transport(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(LLMError) as e:
        t.complete("m", [], 0, False)
    assert "500" in str(e.value) and "sk-or-secret" not in str(e.value)
