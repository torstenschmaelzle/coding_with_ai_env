"""LLMClient: the only door to the LLM (ADR 0009).

Modes (`LLM_MODE`):
- `live`          always call the API, store nothing.
- `record`        always call the API and store the response (to record demo runs).
- `replay`        serve from the cache, call the API only on a miss and store it (development default).
- `replay-strict` serve from the cache, a miss is an error — proves nothing in a demo was silently live.

Each result says whether it was cached, so artefacts get the LIVE / REPLAY provenance badge.
Invalid JSON gets at most `max_repairs` cheap repair calls (NFR-06), then a developer-facing error.
"""

# implements: NFR-03, NFR-04, NFR-06, ENV-05

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from .cache import Ledger, ResponseCache
from .config import LLMConfig
from .transport import BudgetExhausted, Completion, LLMError, OpenRouterTransport, Transport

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
        self._transport = transport
        self.cache = ResponseCache(config.cache_path)
        self.ledger = Ledger(config.cache_path)

    @property
    def transport(self) -> Transport:
        if self._transport is None:  # created lazily: replay-strict runs need no key at all
            self._transport = OpenRouterTransport(self.config.base_url, self.config.require_key())
        return self._transport

    def _key(self, agent: str, prompt: Prompt, schema: type[BaseModel], messages: list[dict]) -> str:
        payload = {"model": self.config.model, "reasoning": self.config.reasoning, "agent": agent, "template": prompt.name, "template_v": prompt.version,
                   "schema": schema.model_json_schema(), "messages": messages}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _complete(self, agent: str, phase: str, prompt: Prompt, slices: dict,
                  schema: type[BaseModel], keys: list[str]) -> tuple[Completion, bool]:
        messages = prompt.messages(slices)
        key = self._key(agent, prompt, schema, messages)
        keys.append(key)
        mode = self.config.mode
        if mode in ("replay", "replay-strict"):
            hit = self.cache.get(key)
            if hit:
                text, pt, ct = hit
                self.ledger.record(agent, phase, prompt.name, True, pt, ct)
                return Completion(text, pt, ct), True
            if mode == "replay-strict":
                raise CacheMiss(f"replay-strict: no recorded response for {agent}/{prompt.name} v{prompt.version}")
        limit = self.config.daily_token_limit
        if limit is not None and self.ledger.tokens_today() >= limit:
            raise BudgetExhausted(f"daily token limit of {limit} reached — resume tomorrow or use replay")
        reasoning = None if self.config.reasoning == "default" else self.config.reasoning
        c = self.transport.complete(self.config.model, messages, 0, True, reasoning)
        self.ledger.record(agent, phase, prompt.name, False, c.prompt_tokens, c.completion_tokens)
        if mode != "live":
            self.cache.put(key, c.text, c.prompt_tokens, c.completion_tokens, self.config.model)
        return c, False

    def call(self, agent: str, prompt: Prompt, slices: dict, schema: type[T], phase: str = "") -> LLMResult[T]:
        keys: list[str] = []  # the call and its repairs: replayed together, or forgotten together
        c, cached = self._complete(agent, phase, prompt, slices, schema, keys)
        pt, ct, text = c.prompt_tokens, c.completion_tokens, c.text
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
