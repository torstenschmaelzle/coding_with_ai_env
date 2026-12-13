"""Which LLM providers the environment can talk to, which models it offers, and what they cost (ADR 0024).

A model is named `provider:model` — `anthropic:claude-opus-5-5`, `openai:gpt-5`. A name without a known provider
prefix is an OpenRouter model, so the lab model keeps its plain name (and the demo cache, keyed on the name, stays
valid): `deepseek/deepseek-v4.1-flash-1017`.

Without `LLM_MODEL`, the first provider whose key is set decides: OpenRouter (the lab key, ADR 0004), then
Anthropic, then OpenAI. The developer can switch between the offered models at any time (UI header).
"""

# implements: NFR-03, NFR-04

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    key_env: str
    default_model: str
    base_url: str = ""


PROVIDERS = {p.name: p for p in (
    Provider("openrouter", "OPENROUTER_API_KEY", "openrouter:tiered", "https://openrouter.ai/api/v1"),
    Provider("anthropic", "ANTHROPIC_API_KEY", "anthropic:tiered"),
    Provider("openai", "OPENAI_API_KEY", "openai:gpt-5", "https://api.openai.com/v1"),
)}


@dataclass(frozen=True)
class Model:
    name: str  # as configured: provider prefix, except for OpenRouter
    label: str
    price_in: float  # USD per million tokens (list price on 2026-12-02)
    price_out: float


CATALOG = {m.name: m for m in (
    Model("deepseek/deepseek-v4.1-flash-1017", "DeepSeek V4.1 Flash (lab key)", 0.02, 0.20),
    Model("openrouter:tiered", "DeepSeek Flash, tiered — reasoning effort by task", 0.02, 0.20),
    Model("openrouter:deepseek-mixed", "DeepSeek mixed — V4 Pro for design, code and repair; Flash for the rest", 0.89, 1.51),
    Model("deepseek/deepseek-v4-pro", "DeepSeek V4 Pro", 0.89, 1.51),
    Model("anthropic:tiered", "Claude, tiered — Opus · Sonnet · Haiku by task", 2.00, 10.00),
    Model("openrouter:claude-tiered", "Claude via OpenRouter, tiered — Opus · Sonnet · Haiku by task", 2.00, 10.00),
    Model("anthropic/claude-opus-5.5", "Claude Opus 5.5 (OpenRouter)", 4.00, 20.00),
    Model("anthropic/claude-sonnet-5.5", "Claude Sonnet 5.5 (OpenRouter)", 2.00, 10.00),
    Model("anthropic/claude-haiku-5.5", "Claude Haiku 5.5 (OpenRouter)", 0.10, 0.50),
    Model("anthropic:claude-opus-5-5", "Claude Opus 5.5", 4.00, 20.00),
    Model("anthropic:claude-sonnet-5-5", "Claude Sonnet 5.5", 2.00, 10.00),
    Model("anthropic:claude-haiku-5-5", "Claude Haiku 5.5", 0.10, 0.50),
    Model("openai:gpt-5", "GPT-5", 1.25, 10.00),
)}


def provider_of(model: str) -> str:
    """`anthropic:claude-opus-5-5` -> anthropic; an OpenRouter name may contain ':' itself (`…:free`)."""
    prefix, sep, _ = model.partition(":")
    return prefix if sep and prefix in PROVIDERS else "openrouter"


def wire_name(model: str) -> str:
    """The name the provider's API expects (without our prefix)."""
    return model.partition(":")[2] if provider_of(model) != "openrouter" else model


def default_model(keys: dict[str, str]) -> str:
    for name, p in PROVIDERS.items():
        if keys.get(name):
            return p.default_model
    return PROVIDERS["openrouter"].default_model


def offered(keys: dict[str, str], current: str) -> list[Model]:
    """The models the developer can switch to: those of the providers with a key, and the current one."""
    out = [m for m in CATALOG.values() if keys.get(provider_of(m.name))]
    if current not in {m.name for m in out}:
        out.insert(0, CATALOG.get(current) or Model(current, current, 0.0, 0.0))
    return out


# The tiered Claude profile (ADR 0029): the model and the reasoning effort follow how hard and how costly a mistake
# in the step is. Keys: "Agent" or "Agent:prompt" (a step of that agent); "json_repair" for every format repair.
OPUS, SONNET, HAIKU = "anthropic:claude-opus-5-5", "anthropic:claude-sonnet-5-5", "anthropic:claude-haiku-5-5"
TIERED = "anthropic:tiered"
TIERS: dict[str, tuple[str, str]] = {
    "RequirementsAgent": (SONNET, "medium"),            # understand the developer; not deep logic
    "RequirementsAgent:requirements.check": (HAIKU, "default"),  # compare short texts, many calls
    "DesignAgent": (OPUS, "high"),                      # everything is generated from the design
    "DesignCritic": (OPUS, "high"),                     # judgement over the whole design
    "CodeAgent": (SONNET, "high"),                      # much code: fast and good enough with thinking
    "TestAgent": (SONNET, "medium"),                    # follows the acceptance criteria
    "RepairAgent": (OPUS, "high"),                      # diagnosis across many files: the costliest mistakes
    "FailureAnalyst": (SONNET, "high"),
    "ChangeAnalyst": (SONNET, "high"),                  # where a change starts: judgement, little output                 # the split repair (ENV_REPAIR=split)
    "json_repair": (HAIKU, "default"),                  # fixes JSON syntax only
}
TIER_DEFAULT = (SONNET, "medium")

# The same idea on the course's lab key (ADR 0004: one model only): the effort follows the step instead of the model.
DEEPSEEK, DEEPSEEK_TIERED = "deepseek/deepseek-v4.1-flash-1017", "openrouter:tiered"
DEEPSEEK_EFFORT: dict[str, str] = {
    "RequirementsAgent": "medium", "RequirementsAgent:requirements.check": "low",
    "DesignAgent": "high", "DesignCritic": "high", "CodeAgent": "high", "TestAgent": "medium",
    "RepairAgent": "high", "FailureAnalyst": "high", "ChangeAnalyst": "high", "json_repair": "low",
    # the one-call steps (ADR 0034) write a whole app, all tests or whole files: their budget goes into the files.
    # Room booking 2026-12-06 at "high": all three answers reasoned until the 32 000-token cap and came back cut off
    "CodeAgent:code.all": "low", "TestAgent:test.all": "low", "RepairAgent:repair.oneshot": "medium",
}


# The tiered Claude profile over an OpenRouter key: the same table, with OpenRouter's model names.
OR_CLAUDE_TIERED = "openrouter:claude-tiered"
OR_NAMES = {OPUS: "anthropic/claude-opus-5.5", SONNET: "anthropic/claude-sonnet-5.5", HAIKU: "anthropic/claude-haiku-5.5"}


# DeepSeek mixed (2026-12-05): the large V4 Pro where a mistake is costly (everything is generated from the design;
# the repair diagnoses across files), Flash where the step follows given text. Effort as in DEEPSEEK_EFFORT.
DEEPSEEK_PRO, DEEPSEEK_MIXED = "deepseek/deepseek-v4-pro", "openrouter:deepseek-mixed"
PRO_AGENTS = {"DesignAgent", "DesignCritic", "CodeAgent", "RepairAgent", "FailureAnalyst", "ChangeAnalyst"}


def route(model: str, agent: str, prompt: str) -> tuple[str, str | None]:
    """The model and reasoning one call uses: the tier table under the tiered profile, else (model, None) — None
    leaves the effort to the configuration."""
    base = agent.split("/")[0]
    if model == OR_CLAUDE_TIERED:
        claude, effort = route(TIERED, agent, prompt)
        return OR_NAMES[claude], effort
    if model == DEEPSEEK_MIXED:
        flash, effort = route(DEEPSEEK_TIERED, agent, prompt)
        return (DEEPSEEK_PRO if base in PRO_AGENTS and not agent.endswith("/json_repair") else flash), effort
    if model == DEEPSEEK_TIERED:
        key = "json_repair" if agent.endswith("/json_repair") else f"{base}:{prompt}"
        return DEEPSEEK, DEEPSEEK_EFFORT.get(key) or DEEPSEEK_EFFORT.get(base) or "medium"
    if model != TIERED:
        return model, None
    if agent.endswith("/json_repair"):
        return TIERS["json_repair"]
    return TIERS.get(f"{base}:{prompt}") or TIERS.get(base) or TIER_DEFAULT
