"""Exact alpha-beta minimax endgame solver for Wordfeud (when bag is empty).

Once `bag_remaining == 0`, both players' racks are 100% known from TileTracker.
This solver searches up to `max_depth` plies with alpha-beta pruning, exact
Wordfeud rack-out scoring (+2x opponent remaining rack), and exact 3-consecutive-
pass termination.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .board import Board, Move
from .gaddag import GADDAGNode
from .move_generator import generate_moves
from .rules import MAX_CONSECUTIVE_PASSES, tile_value
from .simulator import Action, PassAction, PlayAction, compute_leave


@dataclass(frozen=True)
class EndgameSolution:
    action: Action
    value: float  # Expected net score delta from current player's perspective
    nodes_searched: int


def _rack_points(rack: Sequence[str]) -> int:
    return sum(tile_value(t) for t in rack)


def _order_endgame_moves(
    moves: Sequence[Move],
    rack: Sequence[str],
    opp_rack_pts: int,
    limit: int,
) -> List[Tuple[Move, List[str]]]:
    """Order moves to maximize alpha-beta cutoffs (rack-outs and big tile dumps first)."""
    rack_len = len(rack)
    scored: List[Tuple[int, int, Move, List[str]]] = []
    # Inspect top 60 raw-scoring moves plus any move that empties the rack
    scan_limit = min(len(moves), 80)
    for idx in range(len(moves)):
        mv = moves[idx]
        is_out = mv.tiles_played == rack_len
        if idx >= scan_limit and not is_out:
            continue
        _, leave = compute_leave(mv, rack)
        if is_out:
            priority = mv.score + 2 * opp_rack_pts + 1000
        else:
            dumped_pts = _rack_points(rack) - _rack_points(leave)
            priority = mv.score + 2 * dumped_pts
        scored.append((priority, -idx, mv, leave))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [(mv, leave) for _, _, mv, leave in scored[:limit]]


def solve_endgame(
    board: Board,
    gaddag_root: GADDAGNode,
    our_rack: Sequence[str],
    opp_rack: Sequence[str],
    legal_moves: Optional[List[Move]] = None,
    max_depth: int = 4,
    branch_limit: int = 10,
    max_nodes: int = 250,
    consecutive_passes: int = 0,
) -> EndgameSolution:
    """Solve an empty-bag Wordfeud endgame position with negamax alpha-beta pruning.

    Returns the best Action and its expected net score differential (our future
    points minus opponent's future points, including exact endgame bonuses).
    """
    nodes = [0]

    def _negamax(
        cur_board: Board,
        cur_rack: List[str],
        other_rack: List[str],
        depth: int,
        alpha: float,
        beta: float,
        passes: int,
        precomputed_moves: Optional[List[Move]] = None,
    ) -> Tuple[float, Action]:
        nodes[0] += 1
        cur_pts = _rack_points(cur_rack)
        other_pts = _rack_points(other_rack)

        if passes >= MAX_CONSECUTIVE_PASSES:
            return float(other_pts - cur_pts), PassAction()

        if depth <= 0 or nodes[0] >= max_nodes:
            return float(other_pts - cur_pts), PassAction()

        moves = (
            precomputed_moves
            if precomputed_moves is not None
            else generate_moves(cur_board, gaddag_root, cur_rack)
        )
        if not moves:
            # Forced pass
            if passes + 1 >= MAX_CONSECUTIVE_PASSES:
                return float(other_pts - cur_pts), PassAction()
            child_val, _ = _negamax(
                cur_board, other_rack, cur_rack, depth - 1, -beta, -alpha, passes + 1
            )
            return -child_val, PassAction()

        ordered = _order_endgame_moves(moves, cur_rack, other_pts, branch_limit)
        best_val = float("-inf")
        best_action: Action = PlayAction(ordered[0][0])

        for mv, leave in ordered:
            if not leave:
                # Exact terminal rack-out: we gain mv.score + other_pts, opp loses other_pts
                val = float(mv.score + 2 * other_pts)
            else:
                next_board = cur_board.apply_move(mv)
                child_val, _ = _negamax(
                    next_board,
                    other_rack,
                    leave,
                    depth - 1,
                    -beta,
                    -alpha,
                    0,
                )
                val = float(mv.score) - child_val

            if val > best_val:
                best_val = val
                best_action = PlayAction(mv)
            if val > alpha:
                alpha = val
            if alpha >= beta or nodes[0] >= max_nodes:
                break

        return best_val, best_action

    val, action = _negamax(
        cur_board=board,
        cur_rack=list(our_rack),
        other_rack=list(opp_rack),
        depth=max(1, int(max_depth)),
        alpha=float("-inf"),
        beta=float("inf"),
        passes=int(consecutive_passes),
        precomputed_moves=legal_moves,
    )
    return EndgameSolution(action=action, value=val, nodes_searched=nodes[0])
