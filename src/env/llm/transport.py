"""HTTP transport to OpenAI-compatible chat completions APIs: OpenRouter (the lab key) and OpenAI (ADR 0024).
Anthropic has its own transport (`anthropic_transport.py`, official SDK).

Transient failures (timeouts, connection errors, 429 rate limits, 5xx, an empty body) are retried with
exponential backoff, at most `retries` times, honouring `Retry-After`. A live demo must not die on one
hiccup of the provider, but a real outage still surfaces quickly as an `LLMError` (ENV-05).
402 (credit / daily budget used up) is never retried: it becomes `BudgetExhausted` at once (ADR 0009).

Every attempt has a total `deadline`. httpx's own timeout only bounds the wait between two bytes, and OpenRouter keeps a
slow request alive with blank lines, so a stuck call never timed out (live run 2026-12-02: one call took 9 minutes).
"""

# implements: NFR-03, ENV-05

import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

import httpx


def _anthropic_cache_marks(messages: list[dict]) -> list[dict]:
    """Claude over OpenRouter caches only what is marked. Mark the system prompt and the newest message: a tool
    loop re-sends the whole conversation each round, and the part already sent is then read from the cache at a
    tenth of the input price (2026-12-05: a RepairAgent session sends 100k+ tokens per round)."""
    out = [dict(m) for m in messages]
    marks = [i for i, m in enumerate(out) if m.get("role") == "system"][:1] + [len(out) - 1]
    for i in dict.fromkeys(marks):
        m = out[i]
        if isinstance(m.get("content"), str) and m["content"]:
            m["content"] = [{"type": "text", "text": m["content"], "cache_control": {"type": "ephemeral"}}]
    return out


class LLMError(RuntimeError):
    """The provider failed; the message is safe to show to the developer (no key)."""


class BudgetExhausted(LLMError):
    """Daily budget used up: the orchestrator stops at a gate with reason=budget_exhausted (ADR 0009)."""


@dataclass
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int
    tool_calls: list[dict] = field(default_factory=list)  # [{id, type, function: {name, arguments}}] (ADR 0018)
    # the provider's own content blocks of a tool round (Anthropic: thinking + tool_use), sent back unchanged in the
    # next round; None for providers that need nothing beyond text and tool_calls
    provider_content: list[dict] | None = None
    # prompt tokens served from the provider's prompt cache (part of prompt_tokens): they cost a tenth (Anthropic),
    # so the tool budget and the cost count them that way (ADR 0028; live run 2026-12-05)
    cache_read_tokens: int = 0
    cost: float | None = None  # what the provider charged in USD (OpenRouter reports it), when known


class Transport(Protocol):
    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool,
                 reasoning: str | None = None) -> Completion: ...
    # A transport that can send tools sets `supports_tools = True` and accepts `tools=[...]` (ADR 0018).


RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class Deadline(httpx.TimeoutException):
    """An attempt ran past its total deadline (retried like any timeout)."""


class OpenRouterTransport:
    supports_tools = True

    def __init__(self, base_url: str, api_key: str, client: httpx.Client | None = None, timeout: float = 120,
                 retries: int = 3, backoff: float = 1.0, sleep: Callable[[float], None] = time.sleep,
                 deadline: float = 1800, clock: Callable[[], float] = time.monotonic):
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = client or httpx.Client(timeout=timeout)
        self._retries = retries
        self._backoff = backoff
        self._sleep = sleep
        self._deadline, self._clock = deadline, clock
        self.retried = 0  # total retries so far (shown in the activity feed / ledger)

    def _wait(self, attempt: int, r: httpx.Response | None) -> None:
        delay = self._backoff * 2 ** attempt
        if r is not None and (ra := r.headers.get("retry-after", "")).replace(".", "", 1).isdigit():
            delay = min(float(ra), 30.0)
        self.retried += 1
        self._sleep(delay)

    def _deadline_for(self, attempt: int) -> float:
        """The time every attempt gets. The deadline only catches a call that hangs, so it is far above any healthy
        answer: a shorter one cut off long answers and asked again (live runs 2026-12-11: a ~200 s repair answer cut
        at 180 s four times; a critique that took 17 minutes in retries)."""
        return self._deadline

    def _post(self, body: dict, attempt: int = 0) -> httpx.Response:
        """POST with a total deadline: the body is read chunk by chunk and the attempt is given up once it runs
        longer than its deadline, however steadily the provider keeps the connection alive."""
        start, deadline = self._clock(), self._deadline_for(attempt)
        with self._client.stream("POST", self._url, json=body, headers=self._headers) as r:
            chunks = []
            for chunk in r.iter_bytes():  # decoded (gzip) here: the Response below must not decode it again
                chunks.append(chunk)
                if self._clock() - start > deadline:
                    raise Deadline(f"no complete answer within {deadline:.0f} s")
            headers = [(k, v) for k, v in r.headers.multi_items() if k.lower() not in ("content-encoding", "content-length")]
            return httpx.Response(r.status_code, headers=headers, content=b"".join(chunks), request=r.request)

    def _body(self, model: str, messages: list[dict], temperature: float, reasoning: str | None) -> dict:
        # the fastest host of the model: DeepSeek on its slowest OpenRouter hosts wrote ~10 tokens/s, so one repair
        # call took 24 minutes (live run 2026-12-02)
        body: dict = {"model": model, "messages": messages, "temperature": temperature,
                      "provider": {"sort": "throughput"}, "usage": {"include": True}}
        limit = int(os.environ.get("ENV_LLM_MAX_OUT", "64000") or 0)  # a whole app in one answer (ADR 0034)
        if limit and model.startswith("deepseek/"):
            # a bound on one answer: Flash sometimes reasons in a loop until 131 072 tokens (20 minutes, 2026-12-05);
            # a cut-off answer is not valid JSON and takes the normal repair path
            body["max_tokens"] = limit
        cap = float(os.environ.get("ENV_OR_MAX_OUT", "0.30") or 0)
        if model.startswith("deepseek/") and cap:
            # the fastest host UNDER a price cap: "throughput" alone picked a host at $2.42 per M output tokens for
            # a model listed at $0.20 — ten times the price; capped, a host at $0.25 wrote ~130 tokens/s (2026-12-05)
            # and hosts that are slow right now are skipped: one whole-file answer took ten minutes on one (2026-12-05)
            body["provider"] = {"sort": "throughput", "max_price": {"prompt": round(cap / 4, 4), "completion": cap},
                                "preferred_min_throughput": {"p90": 50}}
        if model.startswith("anthropic/"):
            # stay with one host: a cache lives at one provider, and "throughput" switched between Anthropic,
            # Google and others, so every round started with an empty cache (2026-12-05)
            body["provider"] = {"order": ["anthropic"], "allow_fallbacks": True}
        if reasoning == "off":  # OpenRouter unified reasoning parameter
            body["reasoning"] = {"enabled": False}
        elif reasoning in ("low", "medium", "high"):
            body["reasoning"] = {"effort": reasoning}
        return body

    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool,
                 reasoning: str | None = None, tools: list[dict] | None = None) -> Completion:
        messages = [{k: v for k, v in m.items() if k != "provider_content"} for m in messages]
        if model.startswith("anthropic/"):
            messages = _anthropic_cache_marks(messages)
        body = self._body(model, messages, temperature, reasoning)
        if tools:
            body["tools"] = tools
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        cut_off = False
        spent = [0, 0, 0.0]  # tokens and cost of answers asked for again: they are paid for and count
        for attempt in range(self._retries + 1):
            last = attempt == self._retries
            try:
                r = self._post(body, attempt)
            except httpx.HTTPError as e:
                if last:
                    raise LLMError(f"cannot reach the LLM provider after {attempt + 1} attempt(s): "
                                   f"{type(e).__name__}") from None
                self._wait(attempt, None)
                continue
            if r.status_code == 402 or r.status_code == 403 and re.search(r"budget|credit|quota", _message(r), re.I):
                # 402 = credits; 403 = a workspace / key spending limit (OpenRouter, live run 2026-12-02)
                raise BudgetExhausted(f"LLM budget exhausted ({r.status_code}): {_message(r)}")
            if r.status_code in RETRY_STATUS and not last:
                self._wait(attempt, r)
                continue
            if r.status_code >= 400:
                raise LLMError(f"LLM provider error {r.status_code}: {_message(r)}")
            data = r.json()
            choices = data.get("choices") or []
            message = (choices[0].get("message") or {}) if choices else {}
            text, calls = message.get("content"), message.get("tool_calls") or []
            if not text and not calls and not last:  # providers occasionally return an empty completion
                self._wait(attempt, None)
                continue
            if choices and choices[0].get("finish_reason") == "length" and not cut_off and not last:
                # cut off at the output cap: asked once more, a fresh answer usually ends. Departure board
                # 2026-12-12 (CR-006): two repair answers reasoned to 64 000 tokens, were applied as "changed
                # nothing", and the code ticket was left with its rounds used up
                cut_off = True
                u = data.get("usage") or {}
                spent[0] += int(u.get("prompt_tokens", 0))
                spent[1] += int(u.get("completion_tokens", 0))
                spent[2] += float(u.get("cost") or 0)
                continue
            usage = data.get("usage") or {}
            return Completion(text=text or "",
                              prompt_tokens=int(usage.get("prompt_tokens", 0)) + spent[0],
                              completion_tokens=int(usage.get("completion_tokens", 0)) + spent[1],
                              # OpenAI and OpenRouter report cache hits here (DeepSeek caches automatically)
                              cache_read_tokens=int((usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                                                    or 0),
                              cost=float(usage["cost"]) + spent[2] if usage.get("cost") is not None else None,
                              tool_calls=[{"id": c.get("id", f"call_{i}"), "type": "function",
                                           "function": {"name": c["function"]["name"],
                                                        "arguments": c["function"].get("arguments") or "{}"}}
                                          for i, c in enumerate(calls) if c.get("function")])
        raise AssertionError("unreachable")


class OpenAITransport(OpenRouterTransport):
    """OpenAI's own API: same request shape; reasoning models take no `temperature` (only the default) and set their
    depth with `reasoning_effort`. 402 does not occur; an exhausted quota is a 429 with `insufficient_quota`."""

    def _body(self, model: str, messages: list[dict], temperature: float, reasoning: str | None) -> dict:
        body: dict = {"model": model, "messages": messages}
        if reasoning in ("off", "low", "medium", "high"):
            body["reasoning_effort"] = "minimal" if reasoning == "off" else reasoning
        return body


def _message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:300]
    except ValueError:
        return r.text[:300]
