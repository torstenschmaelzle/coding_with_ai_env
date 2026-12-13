"""GameRepository: In-memory repository for the single game and score.

Kept as a compatibility name for :class:`app.game_store.GameStore`; both names refer to the
same class so that either can be constructed and passed to :class:`app.game_service.GameService`.
"""

from __future__ import annotations

from app.game_store import GameStore

GameRepository = GameStore
