"""Wordfeud agents: Greedy baseline and neural PolicyAgent."""

from __future__ import annotations

import random
from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
import torch

from .board import Board, Move
from .endgame import solve_endgame
from .features import extract_features, quick_leave_heuristic
from .gaddag import GADDAGNode
from .policy_net import WordfeudPolicyNet
from .rules import MIN_BAG_FOR_SWAP
from .simulator import Action, PassAction, PlayAction, SwapAction, compute_leave
from .tile_tracker import TileTracker

_KEEP_PRIORITY: Dict[str, float] = {
    "?": 100.0,
    "S": 30.0,
    "E": 12.0,
    "R": 11.0,
    "T": 10.0,
    "A": 9.0,
    "N": 9.0,
    "I": 8.0,
    "L": 7.0,
}


def _select_diverse(
    ordered_moves: Sequence[Move],
    max_words: int,
    max_variants: int,
    max_total: int,
    already_seen: Optional[Set[Tuple]] = None,
) -> List[Move]:
    word_counts: Dict[str, int] = {}
    selected: List[Move] = []
    seen = already_seen if already_seen is not None else set()
    for move in ordered_moves:
        if len(selected) >= max_total:
            break
        key = (move.start_row, move.start_col, move.direction, move.placements)
        if key in seen:
            continue
        canonical = move.word.upper()
        if canonical not in word_counts:
            if len(word_counts) >= max_words:
                continue
            word_counts[canonical] = 0
        if word_counts[canonical] < max_variants:
            word_counts[canonical] += 1
            seen.add(key)
            selected.append(move)
    return selected


def select_candidates(
    moves: List[Move],
    max_words: int = 15,
    max_variants: int = 3,
    max_total: int = 30,
    rack: Optional[Sequence[str]] = None,
    leave_pool_size: int = 120,
) -> List[Move]:
    """Select diverse candidate moves combining raw score and leave-adjusted value.

    `moves` must already be sorted by raw score descending. When `rack` is
    provided, roughly half the shortlist comes from top raw-scoring moves and
    the other half from top `(move.score + quick_leave_heuristic(leave))` moves
    so blank-preserving, bingo-setup, and defensive plays are always visible to
    the neural network.
    """
    if not moves:
        return []

    if rack is None or max_total < 4:
        return _select_diverse(moves, max_words, max_variants, max_total)

    seen: Set[Tuple] = set()
    raw_quota = max_total // 2
    raw_picks = _select_diverse(
        moves, max_words=max_words, max_variants=max_variants, max_total=raw_quota, already_seen=seen
    )

    pool = moves[:leave_pool_size]
    scored_leave: List[Tuple[float, int, Move]] = []
    for idx, mv in enumerate(pool):
        _, leave = compute_leave(mv, rack)
        scored_leave.append((mv.score + quick_leave_heuristic(leave), -idx, mv))
    scored_leave.sort(key=lambda item: (item[0], item[1]), reverse=True)
    leave_ordered = [item[2] for item in scored_leave]

    leave_quota = max_total - len(raw_picks)
    leave_picks = _select_diverse(
        leave_ordered,
        max_words=max_words,
        max_variants=max_variants,
        max_total=leave_quota,
        already_seen=seen,
    )
    return raw_picks + leave_picks


def choose_swap_tiles(rack: Sequence[str]) -> Tuple[str, ...]:
    """Select poor tiles to swap while keeping blanks, S, and balanced strong letters."""
    if len(rack) < 3:
        return ()
    # Keep up to 2 high-value synergy tiles (blanks, S, or single copies of ERSTANI)
    ranked = sorted(
        enumerate(rack),
        key=lambda item: _KEEP_PRIORITY.get(item[1], 0.0),
        reverse=True,
    )
    kept_indices: Set[int] = set()
    kept_letters: Set[str] = set()
    for idx, tile in ranked:
        if tile == "?":
            kept_indices.add(idx)
            continue
        if len(kept_indices) >= 3:
            break
        if _KEEP_PRIORITY.get(tile, 0.0) >= 8.0 and tile not in kept_letters:
            kept_indices.add(idx)
            kept_letters.add(tile)

    to_swap = tuple(t for idx, t in enumerate(rack) if idx not in kept_indices)
    return to_swap if len(to_swap) >= 3 else ()


class GreedyAgent:
    """Deterministic greedy baseline: always plays the highest-scoring move."""

    def __call__(
        self,
        board: Board,
        rack: List[str],
        legal_moves: List[Move],
        tile_tracker: TileTracker,
        our_score: int,
        opp_score: int,
        turn_number: int,
        bag_remaining: int,
    ) -> Action:
        if not legal_moves:
            return PassAction()
        return PlayAction(legal_moves[0])


class PolicyAgent:
    """Neural policy agent backed by WordfeudPolicyNet."""

    def __init__(
        self,
        model: WordfeudPolicyNet,
        device: str = "cpu",
        max_words: int = 16,
        max_variants: int = 3,
        max_total: int = 28,
        epsilon: float = 0.0,
        rng: Optional[random.Random] = None,
        enable_swaps: bool = True,
        gaddag_root: Optional[GADDAGNode] = None,
        use_endgame_solver: bool = True,
        endgame_depth: int = 4,
    ) -> None:
        self.model = model.to(device)
        self.device = device
        self.max_words = max_words
        self.max_variants = max_variants
        self.max_total = max_total
        self.epsilon = epsilon
        self.rng = rng if rng is not None else random.Random(0)
        self.enable_swaps = enable_swaps
        self.gaddag_root = gaddag_root
        self.use_endgame_solver = use_endgame_solver
        self.endgame_depth = int(endgame_depth)

    def rank_moves(
        self,
        board: Board,
        rack: List[str],
        legal_moves: List[Move],
        tile_tracker: TileTracker,
        our_score: int,
        opp_score: int,
        turn_number: int,
    ) -> List[Tuple[Move, float]]:
        candidates = select_candidates(
            legal_moves,
            max_words=self.max_words,
            max_variants=self.max_variants,
            max_total=self.max_total,
            rack=rack,
        )
        if not candidates:
            return []

        expected_feats = getattr(self.model, "n_features", None)
        boards = []
        feats = []
        for mv in candidates:
            _, leave = compute_leave(mv, rack)
            bt, fv = extract_features(
                board, mv, leave, tile_tracker, our_score, opp_score, turn_number
            )
            if expected_feats is not None and len(fv) > expected_feats:
                fv = fv[:expected_feats]
            boards.append(bt)
            feats.append(fv)

        board_batch = torch.from_numpy(np.stack(boards)).to(self.device)
        feat_batch = torch.from_numpy(np.stack(feats)).to(self.device)

        was_training = self.model.training
        self.model.eval()
        with torch.no_grad():
            preds = self.model(board_batch, feat_batch).squeeze(1).cpu().numpy()
        if was_training:
            self.model.train()

        ranked = list(zip(candidates, [float(x) for x in preds]))
        ranked.sort(key=lambda item: -item[1])
        return ranked

    def __call__(
        self,
        board: Board,
        rack: List[str],
        legal_moves: List[Move],
        tile_tracker: TileTracker,
        our_score: int,
        opp_score: int,
        turn_number: int,
        bag_remaining: int,
    ) -> Action:
        if not legal_moves:
            if self.enable_swaps and bag_remaining >= MIN_BAG_FOR_SWAP:
                swap_tiles = choose_swap_tiles(rack)
                if swap_tiles:
                    return SwapAction(swap_tiles)
            return PassAction()

        # Exact alpha-beta endgame solver once the bag is empty (when gaddag_root is available)
        if (
            self.use_endgame_solver
            and self.gaddag_root is not None
            and bag_remaining == 0
            and self.epsilon == 0.0
        ):
            unseen = tile_tracker.unseen_for_player(rack)
            opp_rack: List[str] = []
            for t in sorted(unseen):
                opp_rack.extend([t] * unseen[t])
            sol = solve_endgame(
                board=board,
                gaddag_root=self.gaddag_root,
                our_rack=rack,
                opp_rack=opp_rack,
                legal_moves=legal_moves,
                max_depth=self.endgame_depth,
            )
            return sol.action

        candidates = select_candidates(
            legal_moves,
            max_words=self.max_words,
            max_variants=self.max_variants,
            max_total=self.max_total,
            rack=rack,
        )
        if self.epsilon > 0.0 and len(candidates) > 1 and self.rng.random() < self.epsilon:
            return PlayAction(self.rng.choice(candidates))

        ranked = self.rank_moves(
            board, rack, candidates, tile_tracker, our_score, opp_score, turn_number
        )
        best_move, best_val = ranked[0]

        # Strategic swap when stuck with a weak rack and only low-value plays
        if (
            self.enable_swaps
            and bag_remaining >= MIN_BAG_FOR_SWAP
            and best_move.score < 16
            and best_val < 0.14
            and quick_leave_heuristic(rack) < -6.0
        ):
            swap_tiles = choose_swap_tiles(rack)
            if swap_tiles:
                return SwapAction(swap_tiles)

        return PlayAction(best_move)
