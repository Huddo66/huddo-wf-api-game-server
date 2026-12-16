"""Deterministic Monte Carlo rollout agent for Wordfeud International English.

Takes the top-K candidates ranked by WordfeudPolicyNet (or raw score + leave
prior if no neural model is supplied), samples unseen opponent racks using
Common Random Numbers (CRN) from TileTracker, and evaluates each candidate by
simulating opponent replies (and optionally our 2nd-ply follow-up with drawn
tiles). When the bag is empty, the opponent's rack is 100% known so the rollout
collapses to a single exact deterministic evaluation.
"""

from __future__ import annotations

import random
from typing import List, Optional, Sequence, Tuple

from .agents import PolicyAgent, choose_swap_tiles, select_candidates
from .board import Board, Move
from .endgame import solve_endgame
from .features import quick_leave_heuristic
from .gaddag import GADDAGNode
from .move_generator import generate_moves
from .policy_net import WordfeudPolicyNet
from .rules import MIN_BAG_FOR_SWAP, RACK_SIZE, tile_value
from .simulator import Action, PassAction, PlayAction, SwapAction, compute_leave
from .tile_tracker import TileTracker


def _expand_unseen(unseen_counts: dict[str, int]) -> List[str]:
    pool: List[str] = []
    for tile in sorted(unseen_counts):
        pool.extend([tile] * unseen_counts[tile])
    return pool


class RolloutAgent:
    """Neural-guided Monte Carlo rollout agent (1-ply or 2-ply CRN lookahead)."""

    def __init__(
        self,
        gaddag_root: GADDAGNode,
        model: Optional[WordfeudPolicyNet] = None,
        device: str = "cpu",
        top_k: int = 5,
        n_rollouts: int = 4,
        plies: int = 1,
        gamma: float = 0.70,
        neural_weight: float = 0.20,
        max_candidates: int = 28,
        enable_swaps: bool = True,
        use_endgame_solver: bool = True,
        endgame_depth: int = 4,
        seed: int = 0,
    ) -> None:
        self.gaddag_root = gaddag_root
        self.model = model.to(device) if model is not None else None
        self.device = device
        self.top_k = max(1, int(top_k))
        self.n_rollouts = max(1, int(n_rollouts))
        self.plies = 2 if plies >= 2 else 1
        self.gamma = float(gamma)
        self.neural_weight = float(neural_weight)
        self.max_candidates = int(max_candidates)
        self.enable_swaps = bool(enable_swaps)
        self.use_endgame_solver = bool(use_endgame_solver)
        self.endgame_depth = int(endgame_depth)
        self.seed = int(seed)
        self._policy = (
            PolicyAgent(
                model=self.model,
                device=device,
                max_total=max_candidates,
                epsilon=0.0,
                enable_swaps=enable_swaps,
            )
            if self.model is not None
            else None
        )

    def _shortlist(
        self,
        board: Board,
        rack: List[str],
        legal_moves: List[Move],
        tile_tracker: TileTracker,
        our_score: int,
        opp_score: int,
        turn_number: int,
    ) -> List[Tuple[Move, float]]:
        if self._policy is not None:
            ranked = self._policy.rank_moves(
                board, rack, legal_moves, tile_tracker, our_score, opp_score, turn_number
            )
            return ranked[: self.top_k]

        cands = select_candidates(legal_moves, max_total=self.max_candidates, rack=rack)
        scored: List[Tuple[Move, float]] = []
        for mv in cands:
            _, leave = compute_leave(mv, rack)
            scored.append((mv, (mv.score + quick_leave_heuristic(leave)) / 100.0))
        scored.sort(key=lambda item: -item[1])
        return scored[: self.top_k]

    def _evaluate_candidate(
        self,
        board: Board,
        rack: List[str],
        mv: Move,
        neural_val: float,
        samples: Sequence[Tuple[List[str], List[str]]],
        bag_remaining: int,
        unseen_points: int,
    ) -> float:
        _, leave = compute_leave(mv, rack)

        # Exact terminal rack-out when bag is empty
        if bag_remaining == 0 and not leave:
            return float(mv.score + 2 * unseen_points)

        board_after = board.apply_move(mv)
        leave_val = quick_leave_heuristic(leave) if bag_remaining > 0 else -float(
            sum(tile_value(t) for t in leave)
        )
        needed = min(RACK_SIZE - len(leave), bag_remaining)

        total_sim = 0.0
        for opp_rack, bag_draw_pool in samples:
            opp_moves = generate_moves(board_after, self.gaddag_root, opp_rack)
            if opp_moves:
                opp_best = opp_moves[0]
                opp_pts = float(opp_best.score)
                opp_emptied = bag_remaining == 0 and opp_best.tiles_played == len(opp_rack)
                if opp_emptied:
                    # Opponent racks out and takes 2x our remaining leave points
                    opp_pts += 2.0 * sum(tile_value(t) for t in leave)
                    total_sim += mv.score - opp_pts
                    continue

                if self.plies == 2:
                    board_after_opp = board_after.apply_move(opp_best)
                    next_rack = list(leave) + list(bag_draw_pool[:needed])
                    our_replies = generate_moves(
                        board_after_opp, self.gaddag_root, next_rack
                    )
                    if our_replies:
                        reply = our_replies[0]
                        _, reply_leave = compute_leave(reply, next_rack)
                        rem_bag_after = max(0, bag_remaining - needed - opp_best.tiles_played)
                        if rem_bag_after == 0 and not reply_leave:
                            reply_val = float(reply.score) + 2.0 * sum(
                                tile_value(t) for t in opp_rack
                            ) * 0.5
                        else:
                            reply_val = float(reply.score) + 0.5 * quick_leave_heuristic(
                                reply_leave
                            )
                    else:
                        reply_val = 0.0
                    total_sim += mv.score - opp_pts + self.gamma * reply_val
                else:
                    total_sim += mv.score - opp_pts + leave_val
            else:
                # Opponent forced to pass
                if self.plies == 2:
                    next_rack = list(leave) + list(bag_draw_pool[:needed])
                    our_replies = generate_moves(board_after, self.gaddag_root, next_rack)
                    reply_val = float(our_replies[0].score) if our_replies else 0.0
                    total_sim += mv.score + self.gamma * reply_val
                else:
                    total_sim += mv.score + leave_val

        sim_mean = total_sim / float(len(samples))
        if self._policy is not None and self.neural_weight > 0.0:
            return (1.0 - self.neural_weight) * sim_mean + self.neural_weight * (
                neural_val * 100.0
            )
        return sim_mean

    def rank_moves(
        self,
        board: Board,
        rack: List[str],
        legal_moves: List[Move],
        tile_tracker: TileTracker,
        our_score: int,
        opp_score: int,
        turn_number: int,
        bag_remaining: int,
    ) -> List[Tuple[Move, float]]:
        shortlist = self._shortlist(
            board, rack, legal_moves, tile_tracker, our_score, opp_score, turn_number
        )
        if not shortlist:
            return []
        if len(shortlist) == 1:
            return [(shortlist[0][0], float(shortlist[0][0].score))]

        unseen_pool = _expand_unseen(tile_tracker.unseen_for_player(rack))
        unseen_points = sum(tile_value(t) for t in unseen_pool)
        opp_rack_size = min(RACK_SIZE, len(unseen_pool))

        # Common Random Numbers across all candidate moves for low-variance comparison.
        # When bag is empty, opponent's rack is 100% known -> 1 exact deterministic sample.
        n_samples = 1 if bag_remaining == 0 else self.n_rollouts
        rng = random.Random(
            self.seed * 100_003 + turn_number * 1_009 + our_score * 31 + opp_score * 7
        )
        samples: List[Tuple[List[str], List[str]]] = []
        for _ in range(n_samples):
            perm = list(unseen_pool)
            if bag_remaining > 0:
                rng.shuffle(perm)
            samples.append((perm[:opp_rack_size], perm[opp_rack_size:]))

        evaluated: List[Tuple[Move, float]] = []
        for mv, nval in shortlist:
            val = self._evaluate_candidate(
                board=board,
                rack=rack,
                mv=mv,
                neural_val=nval,
                samples=samples,
                bag_remaining=bag_remaining,
                unseen_points=unseen_points,
            )
            evaluated.append((mv, val))

        evaluated.sort(key=lambda item: -item[1])
        return evaluated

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

        # Exact alpha-beta endgame solver once the bag is empty (perfect information)
        if self.use_endgame_solver and bag_remaining == 0:
            opp_rack = _expand_unseen(tile_tracker.unseen_for_player(rack))
            sol = solve_endgame(
                board=board,
                gaddag_root=self.gaddag_root,
                our_rack=rack,
                opp_rack=opp_rack,
                legal_moves=legal_moves,
                max_depth=self.endgame_depth,
            )
            return sol.action

        ranked = self.rank_moves(
            board=board,
            rack=rack,
            legal_moves=legal_moves,
            tile_tracker=tile_tracker,
            our_score=our_score,
            opp_score=opp_score,
            turn_number=turn_number,
            bag_remaining=bag_remaining,
        )
        best_move, best_val = ranked[0]

        if (
            self.enable_swaps
            and bag_remaining >= MIN_BAG_FOR_SWAP
            and best_move.score < 16
            and best_val < -10.0
            and quick_leave_heuristic(rack) < -6.0
        ):
            swap_tiles = choose_swap_tiles(rack)
            if swap_tiles:
                return SwapAction(swap_tiles)

        return PlayAction(best_move)
