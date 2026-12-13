"""Prompt-cache reads (Anthropic) cost a tenth of an input token: the tool budget and the cost count them that way
(ADR 0028; live run 2026-12-05: a repair session stopped at "600k tokens" that were mostly cache reads)."""


import pytest

from env.llm import usage
from env.llm.cache import Ledger
from pydantic import BaseModel


class Out(BaseModel):
    ok: bool


@pytest.mark.req("NFR-04")
def test_cost_and_budget_weigh_a_cache_read_like_its_price(tmp_path):
    assert usage.usd(1_000_000, 0, 2.0, 10.0, cache_read=900_000) == pytest.approx(0.1 * 2 + 0.9 * 0.2)
    assert usage.weighted(100_000, 1_000, cache_read=90_000) == pytest.approx(100_000 - 81_000 + 1_000)
    ledger = Ledger(tmp_path / "l.sqlite")
    with usage.scope("r"):
        ledger.record("RepairAgent", "P5", "repair.session", False, 1_000_000, 0, model="m", cache_read=900_000)
    assert ledger.run_usage("r", price=lambda m: (2.0, 10.0))["total"]["usd"] == pytest.approx(0.38)




@pytest.mark.req("NFR-04")
def test_openrouter_reports_its_cache_hits():
    """Live run 2026-12-05: DeepSeek via OpenRouter cached, but the ledger recorded 0 cache reads."""
    import httpx
    from env.llm.transport import OpenRouterTransport
    body = {"choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 5, "prompt_tokens_details": {"cached_tokens": 900}}}
    t = OpenRouterTransport("https://openrouter.test/api/v1", "k", sleep=lambda s: None,
                            client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))))
    assert t.complete("m", [{"role": "user", "content": "x"}], 0, True).cache_read_tokens == 900


