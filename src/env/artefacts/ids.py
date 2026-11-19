"""Stable element IDs, assigned by code and never by the LLM (implementation plan §1).

Format `PREFIX-NNN` (at least three digits). Counters live in `model.meta.counters`. A committed ID is never
reused — old commits, change requests and comments keep pointing at the right thing. The counters are part of
the model, so `reset`/`undo` of an unapproved draft hand its IDs out again: they never reached a commit, and a
regenerated draft keeps the same IDs, so prompts (and the replay cache) stay identical (Q21).
New elements in a patch use temporary handles (`$c1`), resolved when the patch is applied.
"""

# implements: ENV-06

import re

ID_RE = re.compile(r"^[A-Z]{2,4}-\d{3,}$")
HANDLE_RE = re.compile(r"^\$[A-Za-z_][A-Za-z0-9_]*$")
PREFIX_RE = re.compile(r"^[A-Z]{2,4}$")


def is_id(value: object) -> bool:
    return isinstance(value, str) and bool(ID_RE.match(value))


def is_handle(value: object) -> bool:
    return isinstance(value, str) and bool(HANDLE_RE.match(value))


class IdAllocator:
    """Hands out the next ID per prefix; `counters` is written back into the model's meta."""

    def __init__(self, counters: dict[str, int]):
        self.counters = dict(counters)

    def next(self, prefix: str) -> str:
        if not PREFIX_RE.match(prefix):
            raise ValueError(f"invalid ID prefix {prefix!r}")
        n = self.counters.get(prefix, 0) + 1
        self.counters[prefix] = n
        return f"{prefix}-{n:03d}"
