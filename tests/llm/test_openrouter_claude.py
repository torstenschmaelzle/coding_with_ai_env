"""Claude over an OpenRouter key (2026-12-05: the developer bought an OpenRouter key; no Anthropic key)."""
import pytest

from env.llm.providers import CATALOG, offered, provider_of, route


@pytest.mark.req("ENV-50")
def test_the_tiered_claude_profile_routes_each_agent_to_openrouters_claude():
    assert route("openrouter:claude-tiered", "DesignAgent", "design.classes") == ("anthropic/claude-opus-5.5", "high")
    assert route("openrouter:claude-tiered", "CodeAgent", "code.class") == ("anthropic/claude-sonnet-5.5", "high")
    assert route("openrouter:claude-tiered", "CodeAgent/json_repair", "x")[0] == "anthropic/claude-haiku-5.5"
    assert provider_of("anthropic/claude-opus-5.5") == "openrouter" == provider_of("openrouter:claude-tiered")


@pytest.mark.req("ENV-50")
def test_every_routed_claude_has_a_price_so_the_repair_budget_holds():
    for agent in ("RequirementsAgent", "DesignAgent", "CodeAgent", "TestAgent", "RepairAgent", "x/json_repair"):
        model, _ = route("openrouter:claude-tiered", agent, "p")
        assert CATALOG[model].price_in > 0, model


@pytest.mark.req("ENV-50")
def test_an_openrouter_key_offers_the_claude_profile():
    names = [m.name for m in offered({"openrouter": "k"}, "openrouter:tiered")]
    assert "openrouter:claude-tiered" in names and "anthropic:tiered" not in names
