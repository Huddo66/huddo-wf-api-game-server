"""Public tile tracker for Wordfeud International English (104 tiles)."""

from __future__ import annotations

from typing import Dict, List

import numpy as np

from .rules import BLANK, TILE_DISTRIBUTION, TILE_ORDER

_INITIAL_COUNTS = np.array(
    [TILE_DISTRIBUTION[t] for t in TILE_ORDER], dtype=np.float32
)


class TileTracker:
    """Tracks tiles not yet placed on the board (both racks + tile bag)."""

    def __init__(self) -> None:
        self._counts: Dict[str, int] = dict(TILE_DISTRIBUTION)

    def clone(self) -> TileTracker:
        copy = TileTracker()
        copy._counts = dict(self._counts)
        return copy

    def remove(self, tile: str) -> None:
        """Mark a tile as placed on the board."""
        key = BLANK if tile == BLANK else tile.upper()
        if self._counts.get(key, 0) <= 0:
            raise ValueError(f"Cannot remove tile {key!r}: count is already 0.")
        self._counts[key] -= 1

    def add(self, tile: str) -> None:
        """Undo a removal (e.g., rollback or tests)."""
        key = BLANK if tile == BLANK else tile.upper()
        self._counts[key] = self._counts.get(key, 0) + 1

    def remaining(self) -> Dict[str, int]:
        return {t: c for t, c in self._counts.items() if c > 0}

    def unseen_for_player(self, our_rack: List[str]) -> Dict[str, int]:
        """Return tiles not on the board and not on `our_rack`."""
        unseen = dict(self._counts)
        for tile in our_rack:
            key = BLANK if tile == BLANK else tile.upper()
            unseen[key] = max(0, unseen.get(key, 0) - 1)
        return {t: c for t, c in unseen.items() if c > 0}

    def total_remaining(self) -> int:
        return sum(self._counts.values())

    def to_vector(self) -> np.ndarray:
        """27-dim array of remaining tile counts normalized by initial counts."""
        counts = np.array(
            [self._counts.get(t, 0) for t in TILE_ORDER], dtype=np.float32
        )
        return counts / (_INITIAL_COUNTS + 1e-8)
