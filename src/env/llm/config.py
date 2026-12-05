"""LLM configuration from environment variables and an optional `.env` file.

The default key is the OpenRouter key the lab gave our group (ADR 0004), read from `OPENROUTER_API_KEY`;
`ANTHROPIC_API_KEY` and `OPENAI_API_KEY` add those providers (ADR 0024, `providers.py`). Keys are never printed:
they are excluded from repr/str and never put into error messages.
"""

# implements: NFR-03

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, get_args

from .providers import CATALOG, PROVIDERS, default_model, provider_of
from .transport import LLMError

Mode = Literal["live", "record", "replay", "replay-strict"]
Reasoning = Literal["off", "low", "medium", "high", "default"]
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1017"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"


class MissingApiKey(LLMError):
    """No key configured; shown to the developer like any other LLM error (ENV-05)."""


def _read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


AGENT_REASONING = {"RepairAgent": "high", "DesignAgent": "high", "DesignCritic": "high"}


def parse_agent_reasoning(text: str | None) -> dict[str, str]:
    """`RepairAgent=high,DesignAgent=medium` → dict; None → the defaults; "" → none."""
    if text is None:
        return dict(AGENT_REASONING)
    out = {}
    for part in text.split(","):
        name, _, level = part.partition("=")
        if name.strip() and level.strip():
            out[name.strip()] = level.strip()
    return out


@dataclass
class LLMConfig:
    api_key: str = field(default="", repr=False)  # OpenRouter
    anthropic_api_key: str = field(default="", repr=False)
    openai_api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    mode: Mode = "replay"
    cache_path: Path = Path(".env-cache/llm.sqlite")
    daily_token_limit: int | None = None  # tokens of non-cached calls per UTC day; None = only the provider's limit
    max_repairs: int = 2
    # Tool loop limits (ADR 0018): the round cap is per agent step (registry.py); these hold for every step.
    tool_token_budget: int = 60_000  # prompt + completion tokens of one call's tool rounds
    tool_timeout: float = 120.0  # seconds for one call's tool rounds
    # Hidden reasoning tokens were ~95 % of DeepSeek's completion tokens (live run 2026-11-15): a 700-token
    # answer cost 11.8k tokens and minutes. "off" disables reasoning, "default" sends nothing.
    reasoning: Reasoning = "low"
    # Per agent (ADR 0028): the steps where thinking pays get more of it. "agent=level,agent=level"
    # in LLM_REASONING_AGENTS; an empty string turns it off (every agent uses `reasoning`).
    agent_reasoning: dict = field(default_factory=lambda: dict(AGENT_REASONING))
    # USD per million tokens, for the cost shown per phase and ticket (ADR 0021). Default: OpenRouter's list
    # price of deepseek-v4.1-flash-1017 on 2026-12-01; set LLM_PRICE_IN / LLM_PRICE_OUT for another model.
    price_in: float = 0.02  # used for a model that is not in the catalog (LLM_PRICE_IN / LLM_PRICE_OUT)
    price_out: float = 0.20

    def reasoning_for(self, agent: str) -> str:
        """The effort of one agent's calls; its JSON repairs (`Agent/json_repair`) think as much as the agent."""
        return self.agent_reasoning.get(agent.split("/")[0], self.reasoning)

    def __post_init__(self) -> None:
        for level in [*self.agent_reasoning.values()]:
            if level not in get_args(Reasoning):
                raise ValueError(f"LLM reasoning must be one of {get_args(Reasoning)}, got {level!r}")
        if self.reasoning not in get_args(Reasoning):
            raise ValueError(f"LLM reasoning must be one of {get_args(Reasoning)}, got {self.reasoning!r}")
        if self.mode not in get_args(Mode):
            raise ValueError(f"LLM mode must be one of {get_args(Mode)}, got {self.mode!r}")
        self.cache_path = Path(self.cache_path)

    def __str__(self) -> str:
        keys = ", ".join(p for p, k in self.keys.items() if k) or "none"
        return (f"LLMConfig(model={self.model}, mode={self.mode}, reasoning={self.reasoning}, "
                f"key={'set' if self.keys.get(self.provider) else 'missing'}, providers with a key: {keys})")

    @property
    def keys(self) -> dict[str, str]:
        return {"openrouter": self.api_key, "anthropic": self.anthropic_api_key, "openai": self.openai_api_key}

    @property
    def provider(self) -> str:
        return provider_of(self.model)

    def price(self, model: str | None = None) -> tuple[float, float]:
        """USD per million input / output tokens of `model` (default: the current one)."""
        m = CATALOG.get(model or self.model)
        return (m.price_in, m.price_out) if m else (self.price_in, self.price_out)

    @classmethod
    def from_env(cls, dotenv: Path | str = ".env") -> "LLMConfig":
        file = _read_dotenv(Path(dotenv))

        def get(key: str, default: str | None = None) -> str | None:
            return os.environ.get(key, file.get(key, default))

        limit = get("LLM_DAILY_TOKEN_LIMIT")
        keys = {name: get(p.key_env, "") or "" for name, p in PROVIDERS.items()}
        return cls(
            api_key=keys["openrouter"], anthropic_api_key=keys["anthropic"], openai_api_key=keys["openai"],
            model=get("LLM_MODEL") or default_model(keys),
            base_url=get("OPENROUTER_BASE_URL", DEFAULT_BASE_URL),
            mode=get("LLM_MODE", "replay"),
            cache_path=Path(get("LLM_CACHE_PATH", ".env-cache/llm.sqlite")),
            daily_token_limit=int(limit) if limit else None,
            reasoning=get("LLM_REASONING", "low"),
            agent_reasoning=parse_agent_reasoning(get("LLM_REASONING_AGENTS")),
            price_in=float(get("LLM_PRICE_IN", "0.02")),
            price_out=float(get("LLM_PRICE_OUT", "0.20")),
        )

    def require_key(self, provider: str | None = None) -> str:
        provider = provider or self.provider
        key = self.keys.get(provider, "")
        if not key:
            hint = " — copy .env.example to .env and add the lab key" if provider == "openrouter" else ""
            raise MissingApiKey(f"{PROVIDERS[provider].key_env} is not set{hint}")
        return key
