"""LLMClient: the only door to the LLM (ADR 0009).

Modes (`LLM_MODE`):
- `live`          always call the API, store nothing.
- `record`        always call the API and store the response (to record demo runs).
- `replay`        serve from the cache, call the API only on a miss and store it (development default).
- `replay-strict` serve from the cache, a miss is an error — proves nothing in a demo was silently live.

Each result says whether it was cached, so artefacts get the LIVE / REPLAY provenance badge.
Invalid JSON gets at most `max_repairs` cheap repair calls (NFR-06), then a developer-facing error.

Tool loop (ADR 0018): with a `Toolbox`, the call first runs tool rounds WITHOUT JSON mode (DeepSeek ignores tools
in JSON mode, Q27), then asks once for the structured answer WITHOUT tools. The rounds end when the model answers,
or are cut by the step's round cap, the token budget, the time limit, or a call repeated a third time; the cut
never fails the step, it only withdraws the tools. Tool rounds are cached like any call, so a demo replays them.
"""

# implements: NFR-03, NFR-04, NFR-06, ENV-05

import os
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from . import usage
from .cache import Ledger, ResponseCache
from .config import LLMConfig
from .providers import PROVIDERS, provider_of, route, wire_name
from .transport import BudgetExhausted, Completion, LLMError, OpenAITransport, OpenRouterTransport, Transport

if TYPE_CHECKING:
    from env.tools import Toolbox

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
    rounds: int = 0  # tool rounds (ADR 0018)
    tool_calls: list[str] = field(default_factory=list)  # "name(args)" in call order
    stop: str = ""  # why the tool rounds ended: answered | round_cap | token_budget | timeout | stuck

    @property
    def provenance(self) -> str:
        return "REPLAY" if self.cached else "LIVE"


REPAIR = Prompt(
    name="json_repair", version=1,
    system="You fix JSON. Reply with only a JSON object that matches the schema. No prose, no code fences.",
    user="JSON schema:\n{schema}\n\nValidation errors:\n{errors}\n\nInvalid output:\n{output}",
)


TOOL_HINT = ("You may call the tools offered to look things up before you answer. You have at most {rounds} tool "
             "round(s); ask for several tools in ONE round when they do not depend on each other. Stop calling tools as "
             "soon as you can answer: the task, not completeness, decides when you know enough.")
FINAL = "Answer now with only the JSON object the task asks for. Do not call tools."
TOOL_ROUND = "__tool_round__"  # cache marker: a tool round is stored as JSON with its tool calls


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
                deadline = float(os.environ.get("ENV_LLM_DEADLINE", "180"))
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

    def _key(self, agent: str, prompt: Prompt, schema: type[BaseModel], messages: list[dict],
             tools: list[dict] | None = None) -> str:
        model, effort = self._route(agent, prompt.name)
        payload = {"model": model, "reasoning": effort, "agent": agent, "template": prompt.name, "template_v": prompt.version,
                   "schema": schema.model_json_schema(), "messages": messages}
        if tools:
            payload["tools"] = tools
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _complete(self, agent: str, phase: str, prompt: Prompt, slices: dict,
                  schema: type[BaseModel], keys: list[str]) -> tuple[Completion, bool]:
        return self._send(agent, phase, prompt, prompt.messages(slices), schema, keys)

    def _send(self, agent: str, phase: str, prompt: Prompt, messages: list[dict], schema: type[BaseModel],
              keys: list[str], tools: list[dict] | None = None) -> tuple[Completion, bool]:
        key = self._key(agent, prompt, schema, messages, tools)
        keys.append(key)
        name = prompt.name + ("/tools" if tools else "")
        mode = self.config.mode
        if mode in ("replay", "replay-strict"):
            hit = self.cache.get(key)
            if hit:
                text, pt, ct = hit
                self.ledger.record(agent, phase, name, True, pt, ct, model=self._route(agent, prompt.name)[0])
                return _decode(text, pt, ct), True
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
        if tools:
            c = self.transport.complete(wire_name(model), messages, 0, False, reasoning, tools=tools)
        else:
            c = self.transport.complete(wire_name(model), messages, 0, True, reasoning)
        self.ledger.record(agent, phase, name, False, c.prompt_tokens, c.completion_tokens, model=model,
                           seconds=time.monotonic() - start, cache_read=c.cache_read_tokens)
        if run:
            self._run_usd[run] = self._run_spent(run) + (
                c.cost if c.cost is not None else usage.usd(c.prompt_tokens, c.completion_tokens,
                                                            *self.config.price(model), cache_read=c.cache_read_tokens))
        if mode != "live":
            self.cache.put(key, _encode(c), c.prompt_tokens, c.completion_tokens, model)
        return c, False

    def _run_spent(self, run: str) -> float:
        """Dollars this run has cost: counted per call; after a restart, estimated once from the ledger."""
        if run not in self._run_usd:
            self._run_usd[run] = self.ledger.run_usage(run, self.config.price)["total"].get("usd", 0.0)
        return self._run_usd[run]

    def _recorded_with_tools(self, agent: str, prompt: Prompt, slices: dict, schema: type[BaseModel],
                             box: "Toolbox", max_rounds: int) -> bool:
        """Is the FIRST tool round of this call in the cache? (Only asked in replay-strict.) The specs are read
        in-process: the key uses the same schemas the server lists, and no server is started just to ask."""
        from env.tools import TOOLS
        messages = prompt.messages(slices)
        hint = TOOL_HINT.format(rounds=max_rounds)
        messages = [{**messages[0], "content": messages[0]["content"] + "\n\n" + hint}, *messages[1:]]
        key = self._key(agent, prompt, schema, messages, [TOOLS[n].openai() for n in box.allowed])
        return self.cache.get(key) is not None

    def _supports_tools(self) -> bool:
        # no transport yet = the real OpenRouter one, created lazily (replay-strict needs no key)
        return self._transport is None or bool(getattr(self._transport, "supports_tools", False))

    def _tool_rounds(self, agent: str, phase: str, prompt: Prompt, messages: list[dict], schema: type[BaseModel],
                     box: "Toolbox", max_rounds: int, keys: list[str], budget: int | None = None,
                     timeout: float | None = None, usd_budget: float | None = None):
        """Run tool rounds; returns (messages for the final answer, a valid answer if the model already gave one,
        rounds, prompt tokens, completion tokens, all cached?, stop reason)."""
        hint = TOOL_HINT.format(rounds=max_rounds)
        messages = [{**messages[0], "content": messages[0]["content"] + "\n\n" + hint}, *messages[1:]]
        specs, rounds, pt, ct, cached, start = box.specs(), 0, 0, 0, True, time.monotonic()
        spent = 0.0  # the budget counts a prompt-cache read like its price (ADR 0028)
        dollars = 0.0  # a USD budget replaces the token cap: a cheap model gets more rounds for the same money
        price = self.config.price(self._route(agent, prompt.name)[0])
        stop = "round_cap"
        while rounds < max_rounds:
            if usd_budget is not None:
                if dollars >= usd_budget:
                    stop = "budget"
                    break
            elif spent >= (budget or self.config.tool_token_budget):
                stop = "token_budget"
                break
            if time.monotonic() - start >= (timeout or self.config.tool_timeout):
                stop = "timeout"
                break
            c, hit = self._send(agent, phase, prompt, messages, schema, keys, tools=specs)
            rounds, pt, ct, cached = rounds + 1, pt + c.prompt_tokens, ct + c.completion_tokens, cached and hit
            spent += usage.weighted(c.prompt_tokens, c.completion_tokens, c.cache_read_tokens)
            if not hit:  # a replayed round was paid for when it was recorded
                # what the provider charged when it says so (OpenRouter); else our price table
                dollars += c.cost if c.cost is not None else usage.usd(c.prompt_tokens, c.completion_tokens, *price,
                                                                       cache_read=c.cache_read_tokens)
            if not c.tool_calls:
                stop = "answered"
                try:  # the model may already have answered with the JSON: no extra call needed
                    return messages, _parse(c.text, schema), rounds, pt, ct, cached, stop
                except (ValidationError, ValueError):
                    messages.append(_assistant(c))
                    break
            messages.append(_assistant(c))
            for call in c.tool_calls:
                fn = call.get("function") or {}
                messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                 "content": box.run(fn.get("name", ""), fn.get("arguments", ""))})
            if box.stuck:
                stop = "stuck"
                break
        return messages + [{"role": "user", "content": FINAL}], None, rounds, pt, ct, cached, stop

    def call(self, agent: str, prompt: Prompt, slices: dict, schema: type[T], phase: str = "",
             tools: "Toolbox | None" = None, max_rounds: int = 0, token_budget: int | None = None,
             timeout: float | None = None, usd_budget: float | None = None) -> LLMResult[T]:
        """`token_budget` / `timeout`: the tool loop's limits for this step, if not the config's (ADR 0028);
        `usd_budget`: a limit in dollars for the whole session instead of the token cap."""
        keys: list[str] = []  # the call, its tool rounds and its repairs: replayed together, or forgotten together
        extra: dict = {}
        use_tools = tools is not None and tools.allowed and max_rounds > 0 and self._supports_tools()
        if use_tools and self.config.mode == "replay-strict" and not self._recorded_with_tools(
                agent, prompt, slices, schema, tools, max_rounds):
            use_tools = False  # recorded before the step had tools (or by a transport without them): replay that
        if use_tools:
            try:
                messages, answer, rounds, tpt, tct, tcached, stop = self._tool_rounds(
                    agent, phase, prompt, prompt.messages(slices), schema, tools, max_rounds, keys, token_budget,
                    timeout, usd_budget)
            finally:
                tools.close()  # the final answer needs no tools: stop the env-tools server now
            extra = {"rounds": rounds, "tool_calls": list(tools.calls),
                     "stop": stop + (" · the MCP tool server did not start, the tools ran in-process"
                                     if getattr(tools, "fallback", "") else "")}
            if answer is not None:
                return LLMResult(answer, tcached, 0, tpt, tct, **extra)
            c, cached = self._send(agent, phase, prompt, messages, schema, keys)
            pt, ct, cached = c.prompt_tokens + tpt, c.completion_tokens + tct, cached and tcached
        else:
            c, cached = self._complete(agent, phase, prompt, slices, schema, keys)
            pt, ct = c.prompt_tokens, c.completion_tokens
        text = c.text
        for repairs in range(self.config.max_repairs + 1):
            try:
                value = _parse(text, schema)
                return LLMResult(value, cached, repairs, pt, ct, **extra)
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


def _assistant(c: Completion) -> dict:
    """A tool round as the next request carries it; the provider's own blocks travel along (Anthropic, ADR 0024)."""
    m: dict = {"role": "assistant", "content": c.text}
    if c.tool_calls:
        m["tool_calls"] = c.tool_calls
    if c.provider_content:
        m["provider_content"] = c.provider_content
    return m


def _encode(c: Completion) -> str:
    """A tool round is cached with its tool calls; a plain answer as its text (old caches stay valid)."""
    if not c.tool_calls and not c.provider_content:
        return c.text
    d = {TOOL_ROUND: True, "content": c.text, "tool_calls": c.tool_calls}
    if c.provider_content:
        d["provider_content"] = c.provider_content
    return json.dumps(d, ensure_ascii=False)


def _decode(text: str, pt: int, ct: int) -> Completion:
    if text.startswith("{") and TOOL_ROUND in text[:40]:
        try:
            d = json.loads(text)
            if d.get(TOOL_ROUND):
                return Completion(d.get("content", ""), pt, ct, tool_calls=d.get("tool_calls") or [],
                                  provider_content=d.get("provider_content"))
        except ValueError:
            pass
    return Completion(text, pt, ct)
