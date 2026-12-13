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


@pytest.mark.req("ENV-50")
def test_deepseek_mixed_uses_pro_where_mistakes_are_costly_and_flash_elsewhere():
    pro, flash = "deepseek/deepseek-v4-pro", "deepseek/deepseek-v4.1-flash-1017"
    for agent in ("DesignAgent", "DesignCritic", "CodeAgent", "RepairAgent"):
        assert route("openrouter:deepseek-mixed", agent, "p")[0] == pro, agent
    for agent in ("RequirementsAgent", "TestAgent", "CodeAgent/json_repair"):
        assert route("openrouter:deepseek-mixed", agent, "p")[0] == flash, agent
    assert route("openrouter:deepseek-mixed", "DesignAgent", "p")[1] == "high"
    assert CATALOG[pro].price_in > 0 and "openrouter:deepseek-mixed" in [m.name for m in offered({"openrouter": "k"}, "x")]
