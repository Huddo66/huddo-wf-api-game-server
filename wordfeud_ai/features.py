"""Wordfeud board tensor and scalar feature extraction.

Board tensor: (33, 15, 15) float32
  0..25 : letter A..Z present on board after candidate move
  26    : blank tile indicator
  27    : Wordfeud DL square
  28    : Wordfeud TL square
  29    : Wordfeud DW square
  30    : Wordfeud TW square
  31    : newly placed tiles on this move
  32    : anchor squares after this move

Feature vector: (72,) float32
  0..26  : rack leave counts (A..Z, ?) / 7
  27..53 : remaining tiles in Wordfeud 104-tile pool normalized by initial count
  54     : immediate move score / 100
  55     : tiles played this move / 7
  56     : end_row / 14
  57     : end_col / 14
  58     : direction (0 = H, 1 = V)
  59     : word length / 15
  60     : turn number / 20
  61     : occupied tiles on board / 104
  62     : (our_score - opp_score) / 100
  63     : opp_score / 500
  64     : newly exposed empty TW squares adjacent to placed tiles / 4
  65     : newly exposed empty DW squares adjacent to placed tiles / 4
  66     : newly exposed empty TL squares adjacent to placed tiles / 4
  67     : leave vowel ratio (0..1)
  68     : leave vowel/consonant imbalance |V - C| / 7
  69     : duplicate tile count in leave / 6
  70     : Q without U in leave (0 or 1)
  71     : quick Wordfeud leave-synergy heuristic / 30
"""

from __future__ import annotations

from typing import Dict, Sequence, Set, Tuple

import numpy as np

from .board import Board, Move
from .rules import BOARD_SIZE, PREMIUM_MAP, Premium, RACK_SIZE, TILE_INDEX, TOTAL_TILES
from .tile_tracker import TileTracker

N_BOARD_CHANNELS: int = 33
N_FEATURES: int = 72
SCORE_FEATURE_INDEX: int = 54  # immediate move score / 100

_VOWELS: Set[str] = {"A", "E", "I", "O", "U"}

# Fast Wordfeud International English single-tile leave priors (in rough points).
_TILE_LEAVE_PRIOR: Dict[str, float] = {
    "?": 22.0,
    "S": 7.5,
    "E": 3.5,
    "R": 3.0,
    "T": 2.5,
    "A": 2.0,
    "N": 2.0,
    "I": 1.5,
    "L": 1.5,
    "D": 1.0,
    "O": 0.5,
    "H": 1.0,
    "C": 0.5,
    "M": 0.5,
    "P": 0.5,
    "G": 0.0,
    "B": -0.5,
    "F": -0.5,
    "Y": -0.5,
    "K": -0.5,
    "X": 1.5,
    "U": -1.5,
    "W": -2.5,
    "V": -4.0,
    "J": -2.0,
    "Z": 1.0,
    "Q": -6.5,
}

_PREMIUM_CHANNEL: Dict[Premium, int] = {
    Premium.DL: 27,
    Premium.TL: 28,
    Premium.DW: 29,
    Premium.TW: 30,
}


def quick_leave_heuristic(leave: Sequence[str]) -> float:
    """Fast O(len(leave)) Wordfeud rack-leave value prior in approximate points."""
    if not leave:
        return 0.0
    total = 0.0
    vowels = 0
    consonants = 0
    counts: Dict[str, int] = {}
    for t in leave:
        total += _TILE_LEAVE_PRIOR.get(t, 0.0)
        counts[t] = counts.get(t, 0) + 1
        if t in _VOWELS:
            vowels += 1
        elif t != "?":
            consonants += 1

    # Duplicate penalty (except blanks)
    for t, cnt in counts.items():
        if t != "?" and cnt > 1:
            total -= 3.0 * (cnt - 1)

    # Q without U penalty
    if counts.get("Q", 0) > 0 and counts.get("U", 0) == 0:
        total -= 7.0

    # Vowel/consonant balance penalty when leave has 3+ non-blank tiles
    n_non_blank = vowels + consonants
    if n_non_blank >= 3:
        imbalance = abs(vowels - consonants)
        if imbalance >= 2:
            total -= 1.8 * (imbalance - 1)

    return total


def _count_opened_premiums(
    board_before: Board,
    board_after: Board,
    move: Move,
) -> Tuple[int, int, int]:
    """Count empty TW, DW, TL squares newly adjacent to tiles placed on this move."""
    opened_tw = 0
    opened_dw = 0
    opened_tl = 0
    seen: Set[Tuple[int, int]] = set()
    grid_before = board_before.grid
    grid_after = board_after.grid

    for r, c, _, _ in move.placements:
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nr, nc = r + dr, c + dc
            if not (0 <= nr < BOARD_SIZE and 0 <= nc < BOARD_SIZE):
                continue
            if (nr, nc) in seen or grid_after[nr][nc] is not None:
                continue
            prem = PREMIUM_MAP.get((nr, nc))
            if prem not in (Premium.TW, Premium.DW, Premium.TL):
                continue
            seen.add((nr, nc))
            # Check whether this premium square was ALREADY adjacent to a board tile before
            already_open = False
            for br, bc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ar, ac = nr + br, nc + bc
                if 0 <= ar < BOARD_SIZE and 0 <= ac < BOARD_SIZE:
                    if grid_before[ar][ac] is not None:
                        already_open = True
                        break
            if not already_open:
                if prem is Premium.TW:
                    opened_tw += 1
                elif prem is Premium.DW:
                    opened_dw += 1
                elif prem is Premium.TL:
                    opened_tl += 1

    return opened_tw, opened_dw, opened_tl


def _build_premium_planes() -> np.ndarray:
    planes = np.zeros((4, BOARD_SIZE, BOARD_SIZE), dtype=np.float32)
    for (r, c), prem in PREMIUM_MAP.items():
        ch = _PREMIUM_CHANNEL.get(prem)
        if ch is not None:
            planes[ch - 27, r, c] = 1.0
    return planes


_STATIC_PREMIUM_PLANES: np.ndarray = _build_premium_planes()


def extract_features(
    board: Board,
    move: Move,
    leave: Sequence[str],
    tile_tracker: TileTracker,
    our_score: int,
    opp_score: int,
    turn_number: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """Extract (board_tensor, feature_vec) for a Wordfeud candidate move."""
    board_after = board.apply_move(move)
    tensor = np.zeros((N_BOARD_CHANNELS, BOARD_SIZE, BOARD_SIZE), dtype=np.float32)
    tensor[27:31] = _STATIC_PREMIUM_PLANES

    grid = board_after.grid
    for r in range(BOARD_SIZE):
        row = grid[r]
        for c in range(BOARD_SIZE):
            tile = row[c]
            if tile is not None:
                tensor[ord(tile.letter) - ord("A"), r, c] = 1.0
                if tile.is_blank:
                    tensor[26, r, c] = 1.0

    for r, c, _, _ in move.placements:
        tensor[31, r, c] = 1.0

    for r, c in board_after.get_anchors():
        tensor[32, r, c] = 1.0

    leave_counts = np.zeros(27, dtype=np.float32)
    vowels = 0
    consonants = 0
    dup_count = 0
    seen_leave: Dict[str, int] = {}
    for t in leave:
        leave_counts[TILE_INDEX[t]] += 1.0
        seen_leave[t] = seen_leave.get(t, 0) + 1
        if t in _VOWELS:
            vowels += 1
        elif t != "?":
            consonants += 1
    for t, cnt in seen_leave.items():
        if t != "?" and cnt > 1:
            dup_count += cnt - 1
    leave_counts /= float(RACK_SIZE)

    n_non_blank = vowels + consonants
    vowel_ratio = (vowels / float(n_non_blank)) if n_non_blank > 0 else 0.0
    vc_imbalance = abs(vowels - consonants) / float(RACK_SIZE)
    q_no_u = 1.0 if (seen_leave.get("Q", 0) > 0 and seen_leave.get("U", 0) == 0) else 0.0
    leave_prior = quick_leave_heuristic(leave) / 30.0

    opened_tw, opened_dw, opened_tl = _count_opened_premiums(board, board_after, move)
    remaining_vec = tile_tracker.to_vector()

    end_r, end_c = move.end_pos
    scalars = np.array(
        [
            move.score / 100.0,
            move.tiles_played / float(RACK_SIZE),
            end_r / 14.0,
            end_c / 14.0,
            1.0 if move.direction == "V" else 0.0,
            len(move.word) / 15.0,
            turn_number / 20.0,
            board.occupied_count() / float(TOTAL_TILES),
            (our_score - opp_score) / 100.0,
            opp_score / 500.0,
            opened_tw / 4.0,
            opened_dw / 4.0,
            opened_tl / 4.0,
            vowel_ratio,
            vc_imbalance,
            dup_count / 6.0,
            q_no_u,
            leave_prior,
        ],
        dtype=np.float32,
    )

    feature_vec = np.concatenate([leave_counts, remaining_vec, scalars])
    return tensor, feature_vec
