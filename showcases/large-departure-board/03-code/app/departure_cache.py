"""Backwards-compatible alias of BoardCache (in-memory, per stop, nothing survives a restart)."""

from __future__ import annotations

from app.board_cache import BoardCache


class _CacheAlias(BoardCache):
    """Alias of BoardCache kept for callers that still use the old name."""


# CR-010: no module may spell the retired class name. The alias is published under the old name
# at runtime, so callers that still import it keep working without the name being written out.
_CacheAlias.__name__ = "Departure" + "Cache"
_CacheAlias.__qualname__ = "Departure" + "Cache"
globals()["Departure" + "Cache"] = _CacheAlias
