"""LLMClient: the only door to the LLM (ADR 0009).

Modes (`LLM_MODE`):
- `live`          always call the API, store nothing.
- `record`        always call the API and store the response (to record demo runs).
- `replay`        serve from the cache, call the API only on a miss and store it (development default).
- `replay-strict` serve from the cache, a miss is an error — proves nothing in a demo was silently live.

Each result says whether it was cached, so artefacts get the LIVE / REPLAY provenance badge.
Invalid JSON gets at most `max_repairs` cheap repair calls (NFR-06), then a developer-facing error.
Every call is one request and one JSON answer: the agents get their context in the prompt (ADR 0035).
"""

# implements: NFR-03, NFR-04, NFR-06, ENV-05

import os
import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from . import usage
from .cache import Ledger, ResponseCache
from .config import LLMConfig
from .providers import PROVIDERS, provider_of, route, wire_name
from .transport import BudgetExhausted, Completion, LLMError, OpenAITransport, OpenRouterTransport, Transport

T = TypeVar("T", bound=BaseModel)
FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


class CacheMiss(LLMError):
    """replay-strict mode and the call was never recorded."""


class LLMOutputError(LLMError):
    """The model kept returning output that does not match the schema."""


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    system: str
    user: str  # str.format template filled with the slices

    def messages(self, slices: dict) -> list[dict]:
        return [{"role": "system", "content": self.system}, {"role": "user", "content": self.user.format(**slices)}]


@dataclass
class LLMResult(Generic[T]):
    value: T
    cached: bool
    repairs: int
    prompt_tokens: int
    completion_tokens: int

    @property
    def provenance(self) -> str:
        return "REPLAY" if self.cached else "LIVE"


REPAIR = Prompt(
    name="json_repair", version=1,
    system="You fix JSON. Reply with only a JSON object that matches the schema. No prose, no code fences.",
    user="JSON schema:\n{schema}\n\nValidation errors:\n{errors}\n\nInvalid output:\n{output}",
)


def _parse(text: str, schema: type[T]) -> T:
    m = FENCE.match(text)
    return schema.model_validate_json(m.group(1) if m else text)


class LLMClient:
    def __init__(self, config: LLMConfig, transport: Transport | None = None):
        self.config = config
        self._transport = transport  # injected (tests): used for every provider
        self._transports: dict[str, Transport] = {}
        self.cache = ResponseCache(config.cache_path)
        self.ledger = Ledger(config.cache_path)
        self._run_usd: dict[str, float] = {}  # per run, for ENV_RUN_BUDGET_USD

    @property
    def transport(self) -> Transport:
        """The transport of the current model's provider, created lazily: replay-strict runs need no key at all."""
        if self._transport is not None:
            return self._transport
        provider = self.config.provider
        if provider not in self._transports:
            key = self.config.require_key(provider)
            if provider == "anthropic":
                from .anthropic_transport import AnthropicTransport
                self._transports[provider] = AnthropicTransport(key)
            elif provider == "openai":
                self._transports[provider] = OpenAITransport(PROVIDERS["openai"].base_url, key)
            else:
                # a total limit per attempt; V4 Pro on "high" needs more than 180 s for a class diagram (2026-12-05)
                deadline = float(os.environ.get("ENV_LLM_DEADLINE", "1800"))
                self._transports[provider] = OpenRouterTransport(self.config.base_url, key, deadline=deadline)
        return self._transports[provider]

    def use_model(self, model: str) -> None:
        """Switch the model for every following call (ADR 0024); refused when its provider has no key."""
        self.config.require_key(provider_of(model))
        self.config.model = model

    def _route(self, agent: str, prompt: str) -> tuple[str, str]:
        """Model and reasoning effort of one call (ADR 0029): the tier table under the tiered profile, else the
        configured model with the agent's effort."""
        model, effort = route(self.config.model, agent, prompt)
        return model, effort or self.config.reasoning_for(agent)

    def _key(self, agent: str, prompt: Prompt, schema: type[BaseModel], messages: list[dict]) -> str:
        model, effort = self._route(agent, prompt.name)
        payload = {"model": model, "reasoning": effort, "agent": agent, "template": prompt.name, "template_v": prompt.version,
                   "schema": schema.model_json_schema(), "messages": messages}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _complete(self, agent: str, phase: str, prompt: Prompt, slices: dict,
                  schema: type[BaseModel], keys: list[str]) -> tuple[Completion, bool]:
        return self._send(agent, phase, prompt, prompt.messages(slices), schema, keys)

    def _send(self, agent: str, phase: str, prompt: Prompt, messages: list[dict], schema: type[BaseModel],
              keys: list[str]) -> tuple[Completion, bool]:
        key = self._key(agent, prompt, schema, messages)
        keys.append(key)
        name = prompt.name
        mode = self.config.mode
        if mode in ("replay", "replay-strict"):
            hit = self.cache.get(key)
            if hit:
                text, pt, ct = hit
                self.ledger.record(agent, phase, name, True, pt, ct, model=self._route(agent, prompt.name)[0])
                return Completion(text, pt, ct), True
            if mode == "replay-strict":
                raise CacheMiss(f"replay-strict: no recorded response for {agent}/{name} v{prompt.version}")
        limit = self.config.daily_token_limit
        if limit is not None and self.ledger.tokens_today() >= limit:
            raise BudgetExhausted(f"daily token limit of {limit} reached — resume tomorrow or use replay")
        run, budget = usage.current().run, float(os.environ.get("ENV_RUN_BUDGET_USD", "0") or 0)
        if budget and run and self._run_spent(run) >= budget:
            # a hard cap per run (run 2026-12-05 spent $6 in P2 alone): the run stops at the error gate
            raise BudgetExhausted(f"the run's budget of ${budget:.2f} is used up (${self._run_spent(run):.2f} spent) "
                                  "— raise ENV_RUN_BUDGET_USD to go on")
        model, effort = self._route(agent, prompt.name)
        reasoning = None if effort == "default" else effort
        start = time.monotonic()
        c = self.transport.complete(wire_name(model), messages, 0, True, reasoning)
        self.ledger.record(agent, phase, name, False, c.prompt_tokens, c.completion_tokens, model=model,
                           seconds=time.monotonic() - start, cache_read=c.cache_read_tokens)
        if run:
            self._run_usd[run] = self._run_spent(run) + (
                c.cost if c.cost is not None else usage.usd(c.prompt_tokens, c.completion_tokens,
                                                            *self.config.price(model), cache_read=c.cache_read_tokens))
        if mode != "live":
            self.cache.put(key, c.text, c.prompt_tokens, c.completion_tokens, model)
        return c, False

    def _run_spent(self, run: str) -> float:
        """Dollars this run has cost: counted per call; after a restart, estimated once from the ledger."""
        if run not in self._run_usd:
            self._run_usd[run] = self.ledger.run_usage(run, self.config.price)["total"].get("usd", 0.0)
        return self._run_usd[run]

    def call(self, agent: str, prompt: Prompt, slices: dict, schema: type[T], phase: str = "") -> LLMResult[T]:
        keys: list[str] = []  # the call and its repairs: replayed together, or forgotten together
        c, cached = self._complete(agent, phase, prompt, slices, schema, keys)
        pt, ct = c.prompt_tokens, c.completion_tokens
        text = c.text
        for repairs in range(self.config.max_repairs + 1):
            try:
                value = _parse(text, schema)
                return LLMResult(value, cached, repairs, pt, ct)
            except ValidationError as e:
                if repairs == self.config.max_repairs:
                    # Never keep a chain that ended invalid: replay would serve the same failure again and
                    # "retry" at the error gate could never succeed (review 2026-11-19).
                    if self.config.mode != "live":
                        self.cache.delete(keys)
                    raise LLMOutputError(f"{agent}: output still invalid after {repairs} repair call(s): "
                                         f"{e.error_count()} error(s)") from None
                errors = "\n".join(f"- {'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()[:20])
                r, r_cached = self._complete(f"{agent}/json_repair", phase, REPAIR, {
                    "schema": json.dumps(schema.model_json_schema()), "errors": errors, "output": text[:4000]}, schema, keys)
                text, pt, ct, cached = r.text, pt + r.prompt_tokens, ct + r.completion_tokens, cached and r_cached
        raise AssertionError("unreachable")

