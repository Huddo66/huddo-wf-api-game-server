"""Official Wordfeud International English rules, tile set, and standard board.

References:
- Official Wordfeud Help (Bertheussen IT AS): https://wordfeud.com/wf/help
- Standard 15x15 Wordfeud board (center star (7, 7) is a plain starting square,
  NOT a Double Word square).
- International English tile set: 104 tiles total (2 blanks), +40 bingo bonus
  for using all 7 tiles, 3 consecutive passes end the game, swaps allowed when
  at least 7 tiles remain in the bag.
"""

from enum import Enum
from typing import Dict, List, Tuple

BOARD_SIZE: int = 15
CENTER: Tuple[int, int] = (7, 7)
RACK_SIZE: int = 7
BINGO_BONUS: int = 40
MAX_CONSECUTIVE_PASSES: int = 3
MIN_BAG_FOR_SWAP: int = 7

ALL_LETTERS: str = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
BLANK: str = "?"

# Official Wordfeud International English letter point values.
LETTER_VALUES: Dict[str, int] = {
    "A": 1,
    "B": 4,
    "C": 4,
    "D": 2,
    "E": 1,
    "F": 4,
    "G": 3,
    "H": 4,
    "I": 1,
    "J": 10,
    "K": 5,
    "L": 1,
    "M": 3,
    "N": 1,
    "O": 1,
    "P": 4,
    "Q": 10,
    "R": 1,
    "S": 1,
    "T": 1,
    "U": 2,
    "V": 4,
    "W": 4,
    "X": 8,
    "Y": 4,
    "Z": 10,
    BLANK: 0,
}

# Official Wordfeud International English tile distribution (104 tiles total).
TILE_DISTRIBUTION: Dict[str, int] = {
    "A": 10,
    "B": 2,
    "C": 2,
    "D": 5,
    "E": 12,
    "F": 2,
    "G": 3,
    "H": 3,
    "I": 9,
    "J": 1,
    "K": 1,
    "L": 4,
    "M": 2,
    "N": 6,
    "O": 7,
    "P": 2,
    "Q": 1,
    "R": 6,
    "S": 5,
    "T": 7,
    "U": 4,
    "V": 2,
    "W": 2,
    "X": 1,
    "Y": 2,
    "Z": 1,
    BLANK: 2,
}

TOTAL_TILES: int = sum(TILE_DISTRIBUTION.values())  # 104

TILE_ORDER: List[str] = list(ALL_LETTERS) + [BLANK]
TILE_INDEX: Dict[str, int] = {tile: idx for idx, tile in enumerate(TILE_ORDER)}


class Premium(Enum):
    """Bonus square multipliers on the Wordfeud board."""

    NONE = 0
    DL = 1  # Double Letter
    TL = 2  # Triple Letter
    DW = 3  # Double Word
    TW = 4  # Triple Word


# Exact 15x15 standard Wordfeud board (8-fold symmetric; center (7, 7) is NONE).
_STANDARD_BOARD_ROWS: Tuple[Tuple[str, ...], ...] = (
    ("TL", "", "", "", "TW", "", "", "DL", "", "", "TW", "", "", "", "TL"),
    ("", "DL", "", "", "", "TL", "", "", "", "TL", "", "", "", "DL", ""),
    ("", "", "DW", "", "", "", "DL", "", "DL", "", "", "", "DW", "", ""),
    ("", "", "", "TL", "", "", "", "DW", "", "", "", "TL", "", "", ""),
    ("TW", "", "", "", "DW", "", "DL", "", "DL", "", "DW", "", "", "", "TW"),
    ("", "TL", "", "", "", "TL", "", "", "", "TL", "", "", "", "TL", ""),
    ("", "", "DL", "", "DL", "", "", "", "", "", "DL", "", "DL", "", ""),
    ("DL", "", "", "DW", "", "", "", "", "", "", "", "DW", "", "", "DL"),
    ("", "", "DL", "", "DL", "", "", "", "", "", "DL", "", "DL", "", ""),
    ("", "TL", "", "", "", "TL", "", "", "", "TL", "", "", "", "TL", ""),
    ("TW", "", "", "", "DW", "", "DL", "", "DL", "", "DW", "", "", "", "TW"),
    ("", "", "", "TL", "", "", "", "DW", "", "", "", "TL", "", "", ""),
    ("", "", "DW", "", "", "", "DL", "", "DL", "", "", "", "DW", "", ""),
    ("", "DL", "", "", "", "TL", "", "", "", "TL", "", "", "", "DL", ""),
    ("TL", "", "", "", "TW", "", "", "DL", "", "", "TW", "", "", "", "TL"),
)

_CODE_TO_PREMIUM: Dict[str, Premium] = {
    "DL": Premium.DL,
    "TL": Premium.TL,
    "DW": Premium.DW,
    "TW": Premium.TW,
}


def _build_premium_map() -> Dict[Tuple[int, int], Premium]:
    premiums: Dict[Tuple[int, int], Premium] = {}
    for r, row in enumerate(_STANDARD_BOARD_ROWS):
        for c, code in enumerate(row):
            if code:
                premiums[(r, c)] = _CODE_TO_PREMIUM[code]
    return premiums


PREMIUM_MAP: Dict[Tuple[int, int], Premium] = _build_premium_map()


def tile_value(tile: str) -> int:
    """Point value of a rack tile ('A'-'Z' or '?')."""
    if tile == BLANK:
        return 0
    return LETTER_VALUES[tile.upper()]
