"""Wordfeud 15x15 board representation and tile placement helpers."""

from __future__ import annotations

from typing import Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

from .rules import BOARD_SIZE, CENTER, LETTER_VALUES, PREMIUM_MAP, Premium

_ORTHOGONAL_DIRS: Tuple[Tuple[int, int], ...] = ((-1, 0), (1, 0), (0, -1), (0, 1))


class Tile(NamedTuple):
    """An immutable tile placed on the board."""

    letter: str
    is_blank: bool = False

    def face_value(self) -> int:
        return 0 if self.is_blank else LETTER_VALUES[self.letter]

    def __str__(self) -> str:
        return self.letter.lower() if self.is_blank else self.letter


class Move(NamedTuple):
    """A legal Wordfeud word placement.

    Attributes:
        word: Main word string; lowercase chars represent newly-placed or
            existing blanks ONLY for newly-placed tiles (existing board tiles
            are kept uppercase in `word`, while `placements` records exact
            newly-placed tiles).
        score: Total points scored by this move (main word + cross-words +
            +40 bingo bonus if 7 tiles were played).
        start_row: 0-indexed starting row of the main word.
        start_col: 0-indexed starting column of the main word.
        direction: 'H' (horizontal, left-to-right) or 'V' (vertical, top-to-bottom).
        placements: Sorted tuple of (row, col, letter_upper, is_blank) for
            every tile placed from the player's rack on this turn.
    """

    word: str
    score: int
    start_row: int
    start_col: int
    direction: str
    placements: Tuple[Tuple[int, int, str, bool], ...]

    @property
    def tiles_played(self) -> int:
        return len(self.placements)

    @property
    def end_pos(self) -> Tuple[int, int]:
        ln = len(self.word)
        if self.direction == "H":
            return (self.start_row, self.start_col + ln - 1)
        return (self.start_row + ln - 1, self.start_col)

    def iter_word_cells(self) -> Iterator[Tuple[int, int, str]]:
        dr, dc = (0, 1) if self.direction == "H" else (1, 0)
        for i, ch in enumerate(self.word):
            yield self.start_row + i * dr, self.start_col + i * dc, ch


class Board:
    """Standard 15x15 Wordfeud board."""

    SIZE: int = BOARD_SIZE
    CENTER: Tuple[int, int] = CENTER

    def __init__(
        self,
        premium_map: Optional[Dict[Tuple[int, int], Premium]] = None,
    ) -> None:
        self.grid: List[List[Optional[Tile]]] = [
            [None] * self.SIZE for _ in range(self.SIZE)
        ]
        self.premium_map: Dict[Tuple[int, int], Premium] = (
            PREMIUM_MAP if premium_map is None else premium_map
        )

    def clone(self) -> Board:
        """Return a fast shallow copy of the board (Tile is immutable)."""
        copy = Board(premium_map=self.premium_map)
        copy.grid = [list(row) for row in self.grid]
        return copy

    def in_bounds(self, row: int, col: int) -> bool:
        return 0 <= row < self.SIZE and 0 <= col < self.SIZE

    def is_empty(self, row: int, col: int) -> bool:
        return self.grid[row][col] is None

    def is_occupied(self, row: int, col: int) -> bool:
        return self.grid[row][col] is not None

    def tile_at(self, row: int, col: int) -> Optional[Tile]:
        return self.grid[row][col]

    def letter_at(self, row: int, col: int) -> Optional[str]:
        tile = self.grid[row][col]
        return tile.letter if tile is not None else None

    def premium_at(self, row: int, col: int) -> Premium:
        return self.premium_map.get((row, col), Premium.NONE)

    def place_tile(
        self, row: int, col: int, letter: str, is_blank: bool = False
    ) -> None:
        if not self.in_bounds(row, col):
            raise ValueError(f"Position ({row}, {col}) is out of bounds.")
        self.grid[row][col] = Tile(letter.upper(), is_blank)

    def place_word(
        self,
        word: str,
        row: int,
        col: int,
        direction: str,
        blanks: Optional[Set[int]] = None,
    ) -> None:
        """Place a word directly onto the board (helper for setup/tests)."""
        blanks = blanks or set()
        dr, dc = (0, 1) if direction.upper() == "H" else (1, 0)
        for i, ch in enumerate(word.upper()):
            self.place_tile(
                row + i * dr, col + i * dc, ch, is_blank=(i in blanks)
            )

    def apply_move(self, move: Move) -> Board:
        """Return a new Board with `move.placements` applied."""
        new_board = self.clone()
        for r, c, letter, is_blank in move.placements:
            if new_board.grid[r][c] is not None:
                raise ValueError(f"Cell ({r}, {c}) is already occupied.")
            new_board.grid[r][c] = Tile(letter, is_blank)
        return new_board

    def get_anchors(self) -> Set[Tuple[int, int]]:
        """Return all empty squares orthogonally adjacent to an occupied tile.

        On an empty board, returns {(7, 7)}.
        """
        anchors: Set[Tuple[int, int]] = set()
        for r in range(self.SIZE):
            row = self.grid[r]
            for c in range(self.SIZE):
                if row[c] is not None:
                    continue
                for dr, dc in _ORTHOGONAL_DIRS:
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < self.SIZE and 0 <= nc < self.SIZE:
                        if self.grid[nr][nc] is not None:
                            anchors.add((r, c))
                            break
        if not anchors:
            anchors.add(self.CENTER)
        return anchors

    def occupied_count(self) -> int:
        return sum(
            1
            for row in self.grid
            for tile in row
            if tile is not None
        )

    def is_board_empty(self) -> bool:
        return self.occupied_count() == 0

    def display(self, mark_anchors: bool = False) -> str:
        anchors = self.get_anchors() if mark_anchors else set()

        def cell_str(r: int, c: int) -> str:
            tile = self.grid[r][c]
            if tile is not None:
                ch = tile.letter.lower() if tile.is_blank else tile.letter
                return f" {ch} "
            if (r, c) == self.CENTER:
                return " * "
            if (r, c) in anchors:
                return "** "
            p = self.premium_at(r, c)
            return " . " if p == Premium.NONE else f"{p.name} "

        header = "     " + "".join(f"{c:^4}" for c in range(self.SIZE))
        divider = "    +" + "---+" * self.SIZE
        lines = [header, divider]
        for r in range(self.SIZE):
            cells = "|".join(cell_str(r, c) for c in range(self.SIZE))
            lines.append(f"{r:2d}  |{cells}|")
            lines.append(divider)
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.display()
