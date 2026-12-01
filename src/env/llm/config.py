"""LLM configuration from environment variables and an optional `.env` file.

The key is the OpenRouter key the lab gave our group (ADR 0004). It is read from `OPENROUTER_API_KEY`
and never printed: it is excluded from repr/str and never put into error messages.
"""

# implements: NFR-03

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, get_args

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


@dataclass
class LLMConfig:
    api_key: str = field(default="", repr=False)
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
    # USD per million tokens, for the cost shown per phase and ticket (ADR 0021). Default: OpenRouter's list
    # price of deepseek-v4.1-flash-1017 on 2026-12-01; set LLM_PRICE_IN / LLM_PRICE_OUT for another model.
    price_in: float = 0.02
    price_out: float = 0.20

    def __post_init__(self) -> None:
        if self.reasoning not in get_args(Reasoning):
            raise ValueError(f"LLM reasoning must be one of {get_args(Reasoning)}, got {self.reasoning!r}")
        if self.mode not in get_args(Mode):
            raise ValueError(f"LLM mode must be one of {get_args(Mode)}, got {self.mode!r}")
        self.cache_path = Path(self.cache_path)

    def __str__(self) -> str:
        return (f"LLMConfig(model={self.model}, mode={self.mode}, reasoning={self.reasoning}, "
                f"key={'set' if self.api_key else 'missing'})")

    @classmethod
    def from_env(cls, dotenv: Path | str = ".env") -> "LLMConfig":
        file = _read_dotenv(Path(dotenv))

        def get(key: str, default: str | None = None) -> str | None:
            return os.environ.get(key, file.get(key, default))

        limit = get("LLM_DAILY_TOKEN_LIMIT")
        return cls(
            api_key=get("OPENROUTER_API_KEY", "") or "",
            model=get("LLM_MODEL", DEFAULT_MODEL),
            base_url=get("OPENROUTER_BASE_URL", DEFAULT_BASE_URL),
            mode=get("LLM_MODE", "replay"),
            cache_path=Path(get("LLM_CACHE_PATH", ".env-cache/llm.sqlite")),
            daily_token_limit=int(limit) if limit else None,
            reasoning=get("LLM_REASONING", "low"),
            price_in=float(get("LLM_PRICE_IN", "0.02")),
            price_out=float(get("LLM_PRICE_OUT", "0.20")),
        )

    def require_key(self) -> str:
        if not self.api_key:
            raise MissingApiKey("OPENROUTER_API_KEY is not set — copy .env.example to .env and add the lab key")
        return self.api_key
