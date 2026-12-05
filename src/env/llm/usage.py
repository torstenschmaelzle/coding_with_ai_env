"""Who pays for an LLM call: the run and the ticket it was made for (ADR 0021).

The orchestrator sets the scope around each work node (`scope`) and switches the ticket when a ticket starts being
fixed (`set_ticket`); the ledger reads `current()` for every call. A context variable, so concurrent runs in their
own threads never mix, and agents need no extra parameters. Thread pools do not copy the context on their own:
agents that fan out use `ScopedPool`.
"""

# implements: ENV-05

import contextvars
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class Scope:
    run: str | None = None
    ticket: str | None = None


_scope: contextvars.ContextVar[Scope] = contextvars.ContextVar("llm_usage_scope", default=Scope())


def current() -> Scope:
    return _scope.get()


@contextmanager
def scope(run: str | None, ticket: str | None = None):
    token = _scope.set(Scope(run, ticket))
    try:
        yield
    finally:
        _scope.reset(token)


def set_ticket(ticket: str | None) -> None:
    """From here on in this context, calls are made for `ticket` (until the node's scope ends)."""
    _scope.set(Scope(current().run, ticket))


class ScopedPool(ThreadPoolExecutor):
    """A thread pool whose tasks run in a copy of the submitter's context, so their calls keep run and ticket."""

    def submit(self, fn, /, *args, **kwargs):
        return super().submit(contextvars.copy_context().run, fn, *args, **kwargs)


CACHE_READ_SHARE = 0.1  # a prompt token read from the provider's cache costs a tenth of the input price (Anthropic)


def usd(prompt_tokens: int, completion_tokens: int, price_in: float, price_out: float, cache_read: int = 0) -> float:
    """Prices are USD per million tokens; `cache_read` of the prompt tokens came from the provider's cache."""
    full = prompt_tokens - cache_read
    return (full * price_in + cache_read * price_in * CACHE_READ_SHARE + completion_tokens * price_out) / 1_000_000


def weighted(prompt_tokens: int, completion_tokens: int, cache_read: int = 0) -> float:
    """Tokens as they weigh on a budget: a cache read counts like its price."""
    return prompt_tokens - cache_read * (1 - CACHE_READ_SHARE) + completion_tokens
