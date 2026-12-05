"""Cost per run, phase and ticket (ADR 0021): the ledger books every call to the run and ticket in scope."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from env.llm import usage
from env.llm.cache import Ledger
from env.llm.config import LLMConfig


@pytest.mark.req("ENV-05")
def test_calls_are_booked_to_the_run_and_ticket_in_scope(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite")
    with usage.scope("run-1"):
        ledger.record("DesignAgent", "P2", "design.classes", False, 1000, 100)
        usage.set_ticket("CR-001")
        ledger.record("DesignAgent", "P2", "design.classes", True, 2000, 200)
    with usage.scope("run-1", "CR-001"):
        ledger.record("DesignCritic", "P3", "design.critique", False, 500, 50)
    ledger.record("PingAgent", "", "ping", False, 1, 1)  # outside any run
    u = ledger.run_usage("run-1")
    assert u["total"] == {"calls": 3, "cached": 1, "prompt_tokens": 3500, "completion_tokens": 350, "models": []}
    assert u["phases"]["P2"]["calls"] == 2 and u["phases"]["P3"]["prompt_tokens"] == 500
    assert u["tickets"] == {"CR-001": {"calls": 2, "cached": 1, "prompt_tokens": 2500, "completion_tokens": 250,
                                       "models": []}}
    assert usage.current() == usage.Scope(), "the scope ends with the block"


@pytest.mark.req("ENV-05")
def test_a_scoped_pool_keeps_run_and_ticket_a_plain_pool_does_not(tmp_path):
    with usage.scope("run-2", "CR-007"):
        with usage.ScopedPool(max_workers=3) as pool:
            scoped = set(pool.map(lambda _: usage.current(), range(6)))
        with ThreadPoolExecutor(max_workers=3) as pool:
            plain = set(pool.map(lambda _: usage.current(), range(6)))
    assert scoped == {usage.Scope("run-2", "CR-007")}
    assert plain == {usage.Scope()}, "why agents must use ScopedPool"


@pytest.mark.req("ENV-05")
def test_an_older_cache_file_gets_the_new_columns(tmp_path):
    path = tmp_path / "old.sqlite"
    con = sqlite3.connect(path)
    con.execute("create table calls (ts text, agent text, phase text, prompt text, cached int, prompt_tokens int, "
                "completion_tokens int)")
    con.execute("insert into calls values ('2026-11-20', 'A', 'P1', 'p', 0, 10, 1)")
    con.commit()
    con.close()
    ledger = Ledger(path)
    with usage.scope("run-3"):
        ledger.record("A", "P1", "p", False, 10, 1)
    assert ledger.run_usage("run-3")["total"]["calls"] == 1
    assert sum(r["calls"] for r in ledger.summary()) == 2, "old rows are kept"


@pytest.mark.req("ENV-05")
def test_usd_uses_the_configured_price_per_million_tokens(monkeypatch, tmp_path):
    assert usage.usd(1_000_000, 100_000, 0.02, 0.20) == pytest.approx(0.04)
    monkeypatch.setenv("LLM_PRICE_IN", "1.5")
    monkeypatch.setenv("LLM_PRICE_OUT", "3")
    cfg = LLMConfig.from_env(tmp_path / "none.env")
    assert (cfg.price_in, cfg.price_out) == (1.5, 3.0)
    assert (LLMConfig().price_in, LLMConfig().price_out) == (0.02, 0.20)
