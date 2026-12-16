"""Legal GADDAG move generator and independent move validator for Wordfeud."""

from __future__ import annotations

from collections import Counter
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .board import Board, Move
from .gaddag import CONCAT, GADDAG, GADDAGNode
from .rules import (
    ALL_LETTERS,
    BINGO_BONUS,
    BLANK,
    BOARD_SIZE,
    CENTER,
    LETTER_VALUES,
    Premium,
    RACK_SIZE,
)

# Cross-check table entry per (row, col):
# None means NO perpendicular neighbor (any letter valid, cross-word score = 0).
# Otherwise, dict mapping valid uppercase letter -> (existing_perp_sum, has_perp=True).
# Full cross-word score for placing `letter` (with `is_blank`) on `(r, c)` is:
#   (tile_letter_score + existing_perp_sum) * cell_word_mult
_CrossInfo = Optional[Dict[str, int]]


def _apply_cell_premium(
    base_val: int, premium: Premium
) -> Tuple[int, int]:
    """Return (letter_score, word_multiplier) for a newly placed tile."""
    if premium == Premium.DL:
        return base_val * 2, 1
    if premium == Premium.TL:
        return base_val * 3, 1
    if premium == Premium.DW:
        return base_val, 2
    if premium == Premium.TW:
        return base_val, 3
    return base_val, 1


def _compute_cross_checks(
    board: Board,
    root: GADDAGNode,
    perp_dir: str,
) -> List[List[_CrossInfo]]:
    """Precompute valid cross-check letters and perpendicular tile sums.

    `perp_dir` is the direction of the perpendicular cross-words:
      - 'V' when generating horizontal ('H') moves
      - 'H' when generating vertical ('V') moves
    """
    dr, dc = (1, 0) if perp_dir == "V" else (0, 1)
    size = board.SIZE
    grid = board.grid
    table: List[List[_CrossInfo]] = [[None] * size for _ in range(size)]

    for r in range(size):
        for c in range(size):
            if grid[r][c] is not None:
                continue

            has_before = (
                0 <= r - dr < size
                and 0 <= c - dc < size
                and grid[r - dr][c - dc] is not None
            )
            has_after = (
                0 <= r + dr < size
                and 0 <= c + dc < size
                and grid[r + dr][c + dc] is not None
            )
            if not has_before and not has_after:
                table[r][c] = None
                continue

            # Collect consecutive perpendicular letters before and after (r, c)
            before_letters: List[str] = []
            perp_sum = 0
            nr, nc = r - dr, c - dc
            while 0 <= nr < size and 0 <= nc < size and grid[nr][nc] is not None:
                tile = grid[nr][nc]
                assert tile is not None
                before_letters.append(tile.letter)
                perp_sum += 0 if tile.is_blank else LETTER_VALUES[tile.letter]
                nr -= dr
                nc -= dc

            after_letters: List[str] = []
            nr, nc = r + dr, c + dc
            while 0 <= nr < size and 0 <= nc < size and grid[nr][nc] is not None:
                tile = grid[nr][nc]
                assert tile is not None
                after_letters.append(tile.letter)
                perp_sum += 0 if tile.is_blank else LETTER_VALUES[tile.letter]
                nr += dr
                nc += dc

            valid: Dict[str, int] = {}
            for ch in ALL_LETTERS:
                node = root.edges.get(ch)
                if node is None:
                    continue
                ok = True
                for bl in before_letters:
                    node = node.edges.get(bl)
                    if node is None:
                        ok = False
                        break
                if not ok:
                    continue
                node = node.edges.get(CONCAT)
                if node is None:
                    continue
                for al in after_letters:
                    node = node.edges.get(al)
                    if node is None:
                        ok = False
                        break
                if ok and node.terminal:
                    valid[ch] = perp_sum

            table[r][c] = valid

    return table


def generate_moves(
    board: Board,
    root: GADDAGNode,
    rack: Sequence[str],
) -> List[Move]:
    """Generate all unique legal Wordfeud moves for `rack` on `board`.

    Returns moves deterministically sorted by:
      (-score, word, start_row, start_col, direction, placements)
    """
    rack_list = [BLANK if ch == BLANK else ch.upper() for ch in rack]
    if not rack_list:
        return []

    anchors = sorted(board.get_anchors())
    cross_v = _compute_cross_checks(board, root, "V")  # for horizontal moves
    cross_h = _compute_cross_checks(board, root, "H")  # for vertical moves

    raw_moves: List[Move] = []
    checked_h: Set[Tuple[int, int]] = set()
    checked_v: Set[Tuple[int, int]] = set()

    for anchor in anchors:
        r, c = anchor
        # Horizontal pass: start at rightmost consecutive occupied tile from anchor
        nc = c + 1
        while nc < board.SIZE and board.grid[r][nc] is not None:
            nc += 1
        start_h = (r, nc - 1)
        _extend(
            board=board,
            node=root,
            rack=rack_list,
            pos=start_h,
            rightmost=start_h,
            backward=True,
            direction="H",
            cross_table=cross_v,
            checked=checked_h,
            current_word="",
            main_score=0,
            word_mult=1,
            cross_total=0,
            placements=(),
            results=raw_moves,
        )
        checked_h.add(anchor)

        # Vertical pass: start at bottommost consecutive occupied tile from anchor
        nr = r + 1
        while nr < board.SIZE and board.grid[nr][c] is not None:
            nr += 1
        start_v = (nr - 1, c)
        _extend(
            board=board,
            node=root,
            rack=rack_list,
            pos=start_v,
            rightmost=start_v,
            backward=True,
            direction="V",
            cross_table=cross_h,
            checked=checked_v,
            current_word="",
            main_score=0,
            word_mult=1,
            cross_total=0,
            placements=(),
            results=raw_moves,
        )
        checked_v.add(anchor)

    # Deduplicate by exact set of tile placements.
    # For 1-tile plays that form both an H word and a V word, both passes
    # produce the exact same placement and exact same total score; keeping
    # the canonical deterministic entry avoids duplicate actions.
    raw_moves.sort(
        key=lambda m: (
            -m.score,
            m.word,
            m.start_row,
            m.start_col,
            m.direction,
            m.placements,
        )
    )
    seen_placements: Set[Tuple[Tuple[int, int, str, bool], ...]] = set()
    unique_moves: List[Move] = []
    for mv in raw_moves:
        if mv.placements not in seen_placements:
            seen_placements.add(mv.placements)
            unique_moves.append(mv)

    return unique_moves


def _extend(
    board: Board,
    node: GADDAGNode,
    rack: List[str],
    pos: Tuple[int, int],
    rightmost: Tuple[int, int],
    backward: bool,
    direction: str,
    cross_table: List[List[_CrossInfo]],
    checked: Set[Tuple[int, int]],
    current_word: str,
    main_score: int,
    word_mult: int,
    cross_total: int,
    placements: Tuple[Tuple[int, int, str, bool], ...],
    results: List[Move],
) -> None:
    dr, dc = (1, 0) if direction == "V" else (0, 1)
    if backward:
        dr, dc = -dr, -dc
    r, c = pos
    in_bounds = 0 <= r < board.SIZE and 0 <= c < board.SIZE

    if in_bounds:
        new_rightmost = (
            rightmost if backward else (rightmost[0] + dr, rightmost[1] + dc)
        )
        tile = board.grid[r][c]
        if tile is not None:
            letter = tile.letter
            nxt = node.edges.get(letter)
            if nxt is not None:
                l_score = 0 if tile.is_blank else LETTER_VALUES[letter]
                new_word = (
                    (letter + current_word)
                    if backward
                    else (current_word + letter)
                )
                _extend(
                    board,
                    nxt,
                    rack,
                    (r + dr, c + dc),
                    new_rightmost,
                    backward,
                    direction,
                    cross_table,
                    checked,
                    new_word,
                    main_score + l_score,
                    word_mult,
                    cross_total,
                    placements,
                    results,
                )
            # Cannot stop or cross CONCAT while sitting on an occupied square
            return

        # Empty square: try placing a tile from rack unless already checked
        if (r, c) not in checked:
            premium = board.premium_at(r, c)
            cross_info = cross_table[r][c]
            seen_rack: Set[str] = set()
            for idx, rack_tile in enumerate(rack):
                if rack_tile in seen_rack:
                    continue
                seen_rack.add(rack_tile)
                is_blank = rack_tile == BLANK
                candidates = ALL_LETTERS if is_blank else rack_tile
                remaining = rack[:idx] + rack[idx + 1 :]

                for letter in candidates:
                    nxt = node.edges.get(letter)
                    if nxt is None:
                        continue
                    if cross_info is not None:
                        perp_sum = cross_info.get(letter)
                        if perp_sum is None:
                            continue
                    else:
                        perp_sum = None

                    base_val = 0 if is_blank else LETTER_VALUES[letter]
                    l_score, cell_wm = _apply_cell_premium(base_val, premium)

                    if perp_sum is not None:
                        c_score = (l_score + perp_sum) * cell_wm
                    else:
                        c_score = 0

                    ch_repr = letter.lower() if is_blank else letter
                    new_word = (
                        (ch_repr + current_word)
                        if backward
                        else (current_word + ch_repr)
                    )
                    new_placements = placements + ((r, c, letter, is_blank),)
                    _extend(
                        board,
                        nxt,
                        remaining,
                        (r + dr, c + dc),
                        new_rightmost,
                        backward,
                        direction,
                        cross_table,
                        checked,
                        new_word,
                        main_score + l_score,
                        word_mult * cell_wm,
                        cross_total + c_score,
                        new_placements,
                        results,
                    )

    # Can only switch direction or record a terminal word if at least 1 rack
    # tile has been placed AND the current square is empty or out of bounds.
    if placements:
        if backward:
            concat_node = node.edges.get(CONCAT)
            if concat_node is not None:
                rr, rc = rightmost
                # Step one cell forward from rightmost (note: -dr, -dc is forward)
                _extend(
                    board,
                    concat_node,
                    rack,
                    (rr - dr, rc - dc),
                    rightmost,
                    False,
                    direction,
                    cross_table,
                    checked,
                    current_word,
                    main_score,
                    word_mult,
                    cross_total,
                    placements,
                    results,
                )
        elif node.terminal:
            total_score = main_score * word_mult + cross_total
            if len(placements) == RACK_SIZE:
                total_score += BINGO_BONUS
            ln = len(current_word)
            if direction == "H":
                start_row = rightmost[0]
                start_col = rightmost[1] - ln + 1
            else:
                start_row = rightmost[0] - ln + 1
                start_col = rightmost[1]
            sorted_placements = tuple(sorted(placements))
            results.append(
                Move(
                    word=current_word,
                    score=total_score,
                    start_row=start_row,
                    start_col=start_col,
                    direction=direction,
                    placements=sorted_placements,
                )
            )


def validate_and_score_move(
    board: Board,
    gaddag: GADDAG,
    rack: Sequence[str],
    placements: Sequence[Tuple[int, int, str, bool]],
) -> Tuple[bool, int, str]:
    """Independent legality and scoring verifier for Wordfeud placements.

    Returns (is_valid, score, reason_or_main_word).
    Used in tests and sanity checks to cross-verify GADDAG move generation.
    """
    if not placements:
        return False, 0, "no placements"

    # 1. Check bounds, empty cells, unique positions, and rack ownership
    rack_counter = Counter(BLANK if c == BLANK else c.upper() for c in rack)
    placed_map: Dict[Tuple[int, int], Tuple[str, bool]] = {}
    for r, c, letter, is_blank in placements:
        if not board.in_bounds(r, c):
            return False, 0, f"out of bounds ({r}, {c})"
        if board.is_occupied(r, c):
            return False, 0, f"cell occupied ({r}, {c})"
        if (r, c) in placed_map:
            return False, 0, f"duplicate cell ({r}, {c})"
        lu = letter.upper()
        if len(lu) != 1 or lu not in ALL_LETTERS:
            return False, 0, f"invalid letter {letter!r}"
        needed = BLANK if is_blank else lu
        if rack_counter[needed] <= 0:
            return False, 0, f"missing rack tile {needed!r}"
        rack_counter[needed] -= 1
        placed_map[(r, c)] = (lu, is_blank)

    rows = {r for r, _ in placed_map}
    cols = {c for _, c in placed_map}
    if len(rows) > 1 and len(cols) > 1:
        return False, 0, "placements not collinear"

    # Determine direction (for 1-tile play, prefer H if it forms an H word, else V)
    def _has_tile(rr: int, cc: int) -> bool:
        if not board.in_bounds(rr, cc):
            return False
        return board.is_occupied(rr, cc) or (rr, cc) in placed_map

    if len(placements) == 1:
        r0, c0 = next(iter(placed_map))
        has_h = _has_tile(r0, c0 - 1) or _has_tile(r0, c0 + 1)
        has_v = _has_tile(r0 - 1, c0) or _has_tile(r0 + 1, c0)
        if not has_h and not has_v:
            return False, 0, "single tile forms no 2+ letter word"
        direction = "H" if has_h else "V"
    elif len(rows) == 1:
        direction = "H"
    else:
        direction = "V"

    # 2. Check contiguity along main line
    if direction == "H":
        r_fixed = next(iter(rows))
        c_min, c_max = min(cols), max(cols)
        for cc in range(c_min, c_max + 1):
            if not _has_tile(r_fixed, cc):
                return False, 0, "gap in horizontal word"
    else:
        c_fixed = next(iter(cols))
        r_min, r_max = min(rows), max(rows)
        for rr in range(r_min, r_max + 1):
            if not _has_tile(rr, c_fixed):
                return False, 0, "gap in vertical word"

    # 3. Check connectivity
    if board.is_board_empty():
        if CENTER not in placed_map:
            return False, 0, "first move must cover center (7, 7)"
        if len(placements) < 2:
            return False, 0, "first move must be at least 2 letters"
    else:
        touches_existing = False
        for r, c in placed_map:
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if board.in_bounds(nr, nc) and board.is_occupied(nr, nc):
                    touches_existing = True
                    break
            if touches_existing:
                break
        if not touches_existing:
            return False, 0, "move does not connect to existing tiles"

    # Helper to extract & score a contiguous word passing through (sr, sc)
    def _extract_word(sr: int, sc: int, wdir: str) -> Tuple[str, int]:
        dr, dc = (0, 1) if wdir == "H" else (1, 0)
        r, c = sr, sc
        while _has_tile(r - dr, c - dc):
            r -= dr
            c -= dc
        letters: List[str] = []
        w_sum = 0
        w_mult = 1
        while _has_tile(r, c):
            if (r, c) in placed_map:
                lu, is_blank = placed_map[(r, c)]
                base = 0 if is_blank else LETTER_VALUES[lu]
                ls, wm = _apply_cell_premium(base, board.premium_at(r, c))
                w_sum += ls
                w_mult *= wm
                letters.append(lu)
            else:
                tile = board.tile_at(r, c)
                assert tile is not None
                w_sum += tile.face_value()
                letters.append(tile.letter)
            r += dr
            c += dc
        return "".join(letters), w_sum * w_mult

    # 4. Validate and score main word + all cross-words
    sample_r, sample_c = next(iter(placed_map))
    main_word, main_pts = _extract_word(sample_r, sample_c, direction)
    if len(main_word) < 2 or not gaddag.contains(main_word):
        return False, 0, f"invalid main word {main_word!r}"

    total_score = main_pts
    perp_dir = "V" if direction == "H" else "H"
    for r, c in placed_map:
        cw, c_pts = _extract_word(r, c, perp_dir)
        if len(cw) >= 2:
            if not gaddag.contains(cw):
                return False, 0, f"invalid cross word {cw!r}"
            total_score += c_pts

    if len(placements) == RACK_SIZE:
        total_score += BINGO_BONUS

    return True, total_score, main_word
