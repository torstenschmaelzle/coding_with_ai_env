"""HTTP transport to OpenRouter's OpenAI-compatible chat completions API.

Transient failures (timeouts, connection errors, 429 rate limits, 5xx, an empty body) are retried with
exponential backoff, at most `retries` times, honouring `Retry-After`. A live demo must not die on one
hiccup of the provider, but a real outage still surfaces quickly as an `LLMError` (ENV-05).
402 (credit / daily budget used up) is never retried: it becomes `BudgetExhausted` at once (ADR 0009).
"""

# implements: NFR-03, ENV-05

import time
from dataclasses import dataclass
from typing import Callable, Protocol

import httpx


class LLMError(RuntimeError):
    """The provider failed; the message is safe to show to the developer (no key)."""


class BudgetExhausted(LLMError):
    """Daily budget used up: the orchestrator stops at a gate with reason=budget_exhausted (ADR 0009)."""


@dataclass
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int


class Transport(Protocol):
    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool,
                 reasoning: str | None = None) -> Completion: ...


RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class OpenRouterTransport:
    def __init__(self, base_url: str, api_key: str, client: httpx.Client | None = None, timeout: float = 120,
                 retries: int = 3, backoff: float = 1.0, sleep: Callable[[float], None] = time.sleep):
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = client or httpx.Client(timeout=timeout)
        self._retries = retries
        self._backoff = backoff
        self._sleep = sleep
        self.retried = 0  # total retries so far (shown in the activity feed / ledger)

    def _wait(self, attempt: int, r: httpx.Response | None) -> None:
        delay = self._backoff * 2 ** attempt
        if r is not None and (ra := r.headers.get("retry-after", "")).replace(".", "", 1).isdigit():
            delay = min(float(ra), 30.0)
        self.retried += 1
        self._sleep(delay)

    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool,
                 reasoning: str | None = None) -> Completion:
        body: dict = {"model": model, "messages": messages, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if reasoning == "off":  # OpenRouter unified reasoning parameter
            body["reasoning"] = {"enabled": False}
        elif reasoning in ("low", "medium", "high"):
            body["reasoning"] = {"effort": reasoning}
        for attempt in range(self._retries + 1):
            last = attempt == self._retries
            try:
                r = self._client.post(self._url, json=body, headers=self._headers)
            except httpx.HTTPError as e:
                if last:
                    raise LLMError(f"cannot reach the LLM provider after {attempt + 1} attempt(s): "
                                   f"{type(e).__name__}") from None
                self._wait(attempt, None)
                continue
            if r.status_code == 402:
                raise BudgetExhausted(f"LLM budget exhausted (402): {_message(r)}")
            if r.status_code in RETRY_STATUS and not last:
                self._wait(attempt, r)
                continue
            if r.status_code >= 400:
                raise LLMError(f"LLM provider error {r.status_code}: {_message(r)}")
            data = r.json()
            choices = data.get("choices") or []
            text = (choices[0].get("message") or {}).get("content") if choices else None
            if not text and not last:  # providers occasionally return an empty completion
                self._wait(attempt, None)
                continue
            usage = data.get("usage") or {}
            return Completion(text=text or "",
                              prompt_tokens=int(usage.get("prompt_tokens", 0)),
                              completion_tokens=int(usage.get("completion_tokens", 0)))
        raise AssertionError("unreachable")


def _message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:300]
    except ValueError:
        return r.text[:300]
