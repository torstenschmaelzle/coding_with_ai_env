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
    Provider("openrouter", "OPENROUTER_API_KEY", "deepseek/deepseek-v4.1-flash-1017", "https://openrouter.ai/api/v1"),
    Provider("anthropic", "ANTHROPIC_API_KEY", "anthropic:claude-opus-5-5"),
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
