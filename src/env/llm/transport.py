"""HTTP transport to OpenRouter's OpenAI-compatible chat completions API."""

# implements: NFR-03, ENV-05

from dataclasses import dataclass
from typing import Protocol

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
    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool) -> Completion: ...


class OpenRouterTransport:
    def __init__(self, base_url: str, api_key: str, client: httpx.Client | None = None, timeout: float = 120):
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = client or httpx.Client(timeout=timeout)

    def complete(self, model: str, messages: list[dict], temperature: float, json_mode: bool) -> Completion:
        body: dict = {"model": model, "messages": messages, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            r = self._client.post(self._url, json=body, headers=self._headers)
        except httpx.HTTPError as e:
            raise LLMError(f"cannot reach the LLM provider: {type(e).__name__}") from None
        if r.status_code == 402:
            raise BudgetExhausted(f"LLM budget exhausted (402): {_message(r)}")
        if r.status_code >= 400:
            raise LLMError(f"LLM provider error {r.status_code}: {_message(r)}")
        data = r.json()
        usage = data.get("usage") or {}
        return Completion(text=data["choices"][0]["message"]["content"] or "",
                          prompt_tokens=int(usage.get("prompt_tokens", 0)),
                          completion_tokens=int(usage.get("completion_tokens", 0)))


def _message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:300]
    except ValueError:
        return r.text[:300]
