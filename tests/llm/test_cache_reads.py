"""Prompt-cache reads (Anthropic) cost a tenth of an input token: the tool budget and the cost count them that way
(ADR 0028; live run 2026-12-05: a repair session stopped at "600k tokens" that were mostly cache reads)."""

import json

import pytest

from env.llm import usage
from env.llm.cache import Ledger
from env.llm.client import LLMClient, Prompt
from env.llm.config import LLMConfig
from env.llm.transport import Completion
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


@pytest.mark.req("NFR-04", "NFR-06")
def test_cache_reads_do_not_use_up_the_tool_budget(tmp_path):
    from env.tools import ToolContext, Toolbox

    class Cached:
        supports_tools = True

        def __init__(self):
            self.n = 0

        def complete(self, model, messages, temperature, json_mode, reasoning=None, tools=None):
            self.n += 1
            if self.n <= 5:  # five tool rounds of 50k prompt tokens, 45k of them read from the cache
                call = {"id": f"c{self.n}", "type": "function",
                        "function": {"name": "list_files", "arguments": json.dumps(
                            {"folder": ["03-code", "04-tests", "05-deploy", "", "03-code/app"][self.n - 1]})}}
                return Completion("", 50_000, 100, tool_calls=[call], cache_read_tokens=45_000)
            return Completion('{"ok": true}', 1_000, 10)
    (tmp_path / "03-code").mkdir()
    t = Cached()
    c = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "c.sqlite"), t)
    box = Toolbox(ToolContext(tmp_path), ("list_files",))
    r = c.call("RepairAgent", Prompt(name="p", version=1, system="s", user="u"), {}, Out, tools=box, max_rounds=10,
               token_budget=100_000)
    assert r.stop == "answered" and r.rounds == 6, "250k counted 250k would stop at round 2; weighted it is ~48k"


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


@pytest.mark.req("NFR-06")
def test_an_agent_that_writes_may_reread_before_it_counts_as_stuck(tmp_path):
    from env.tools import ToolContext, Toolbox
    (tmp_path / "03-code").mkdir()
    reader, writer = Toolbox(ToolContext(tmp_path), ("list_files",)), Toolbox(ToolContext(tmp_path), ("list_files", "write_file"))
    for box in (reader, writer):
        for _ in range(3):
            box.run("list_files", '{"folder": "03-code"}')
    assert reader.stuck and not writer.stuck
    for _ in range(2):
        writer.run("list_files", '{"folder": "03-code"}')
    assert writer.stuck
