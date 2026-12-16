"""Deterministic Wordfeud International English game simulator."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Tuple, Union

from .board import Board, Move
from .gaddag import GADDAG
from .move_generator import generate_moves
from .rules import (
    MAX_CONSECUTIVE_PASSES,
    MIN_BAG_FOR_SWAP,
    RACK_SIZE,
    TILE_DISTRIBUTION,
    tile_value,
)
from .tile_tracker import TileTracker


@dataclass(frozen=True)
class PlayAction:
    move: Move


@dataclass(frozen=True)
class SwapAction:
    tiles: Tuple[str, ...]


@dataclass(frozen=True)
class PassAction:
    pass


Action = Union[PlayAction, SwapAction, PassAction]


@dataclass
class TurnRecord:
    turn: int
    player: int  # 1 or 2
    action_type: str  # "play", "swap", "pass"
    score_gained: int
    p1_score: int
    p2_score: int
    word: Optional[str] = None
    direction: Optional[str] = None
    start_pos: Optional[Tuple[int, int]] = None
    tiles_played: int = 0
    bag_remaining: int = 0
    placements: Tuple[Tuple[int, int, str, bool], ...] = ()
    swapped_tiles: Tuple[str, ...] = ()
    drawn_tiles: Tuple[str, ...] = ()


@dataclass
class GameResult:
    seed: int
    p1_score: int
    p2_score: int
    winner: int  # 1, 2, or 0 for draw
    turns: int
    end_reason: str  # "p1_rack_out", "p2_rack_out", "three_passes", "max_turns"
    p1_rack_remaining: Tuple[str, ...]
    p2_rack_remaining: Tuple[str, ...]
    bag_remaining: int
    history: List[TurnRecord] = field(default_factory=list)
    final_board: Optional[Board] = None
    initial_racks: Tuple[Tuple[str, ...], Tuple[str, ...]] = ((), ())
    pass_count: int = 0

    @property
    def margin(self) -> int:
        return self.p1_score - self.p2_score


def make_bag(rng: random.Random) -> List[str]:
    """Return a deterministically shuffled 104-tile Wordfeud English bag."""
    bag: List[str] = []
    for letter in sorted(TILE_DISTRIBUTION):
        bag.extend([letter] * TILE_DISTRIBUTION[letter])
    rng.shuffle(bag)
    return bag


def draw_tiles(bag: List[str], rack: List[str]) -> List[str]:
    """Refill `rack` up to 7 tiles from the end of `bag` and return drawn tiles."""
    drawn: List[str] = []
    while len(rack) < RACK_SIZE and bag:
        tile = bag.pop()
        rack.append(tile)
        drawn.append(tile)
    return drawn


def compute_leave(move: Move, rack: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Return (tiles_used_from_rack, remaining_leave) for `move`."""
    rack_copy = list(rack)
    tiles_used: List[str] = []
    for _, _, letter, is_blank in move.placements:
        token = "?" if is_blank else letter
        rack_copy.remove(token)
        tiles_used.append(token)
    return tiles_used, rack_copy


def apply_swap(
    bag: List[str],
    rack: List[str],
    tiles_to_swap: Sequence[str],
    rng: random.Random,
) -> List[str]:
    """Execute a legal Wordfeud tile swap (requires >= 7 tiles in bag) and return drawn tiles."""
    if len(bag) < MIN_BAG_FOR_SWAP:
        raise ValueError(
            f"Swap requires at least {MIN_BAG_FOR_SWAP} tiles in bag; "
            f"only {len(bag)} remain."
        )
    if not tiles_to_swap or len(tiles_to_swap) > len(rack):
        raise ValueError("Must swap between 1 and len(rack) tiles.")

    # Verify ownership before mutating
    rack_copy = list(rack)
    for t in tiles_to_swap:
        rack_copy.remove(t)

    # Draw new tiles first so player never redraws the exact tiles swapped
    drawn: List[str] = [bag.pop() for _ in range(len(tiles_to_swap))]
    bag.extend(tiles_to_swap)
    rng.shuffle(bag)

    rack[:] = rack_copy + drawn
    return drawn


AgentFn = Callable[
    [Board, List[str], List[Move], TileTracker, int, int, int, int],
    Action,
]


def simulate_game(
    gaddag: GADDAG,
    p1_agent: AgentFn,
    p2_agent: AgentFn,
    seed: int = 0,
    max_turns: int = 200,
    on_turn: Optional[
        Callable[
            [int, int, Board, List[str], TileTracker, int, int, Action],
            None,
        ]
    ] = None,
) -> GameResult:
    """Run one deterministic Wordfeud International English game.

    Args:
        gaddag: Loaded SOWPODS GADDAG.
        p1_agent: Policy callable for Player 1.
        p2_agent: Policy callable for Player 2.
        seed: Deterministic RNG seed for tile bag shuffling and swaps.
        max_turns: Hard safety cap on total plies.
        on_turn: Optional hook invoked BEFORE applying each turn's action.
    """
    rng = random.Random(seed)
    board = Board()
    bag = make_bag(rng)
    tracker = TileTracker()

    racks: List[List[str]] = [[], []]
    draw_tiles(bag, racks[0])
    draw_tiles(bag, racks[1])
    initial_racks = (tuple(racks[0]), tuple(racks[1]))

    scores = [0, 0]
    agents = [p1_agent, p2_agent]
    consecutive_passes = 0
    history: List[TurnRecord] = []
    end_reason = "max_turns"
    root = gaddag.root

    turn = 0
    while turn < max_turns:
        p_idx = turn % 2
        opp_idx = 1 - p_idx
        rack = racks[p_idx]

        legal_moves = generate_moves(board, root, rack)
        action = agents[p_idx](
            board,
            list(rack),
            legal_moves,
            tracker,
            scores[p_idx],
            scores[opp_idx],
            turn,
            len(bag),
        )

        if on_turn is not None:
            on_turn(
                turn,
                p_idx + 1,
                board,
                list(rack),
                tracker,
                scores[p_idx],
                scores[opp_idx],
                action,
            )

        if isinstance(action, PlayAction):
            mv = action.move
            tiles_used, _ = compute_leave(mv, rack)
            board = board.apply_move(mv)
            scores[p_idx] += mv.score
            for t in tiles_used:
                rack.remove(t)
                tracker.remove(t)
            drawn = draw_tiles(bag, rack)
            consecutive_passes = 0

            history.append(
                TurnRecord(
                    turn=turn,
                    player=p_idx + 1,
                    action_type="play",
                    score_gained=mv.score,
                    p1_score=scores[0],
                    p2_score=scores[1],
                    word=mv.word,
                    direction=mv.direction,
                    start_pos=(mv.start_row, mv.start_col),
                    tiles_played=mv.tiles_played,
                    bag_remaining=len(bag),
                    placements=tuple(mv.placements),
                    drawn_tiles=tuple(drawn),
                )
            )

            # Check rack-out endgame condition
            if not bag and not rack:
                opp_rem = sum(tile_value(t) for t in racks[opp_idx])
                scores[p_idx] += opp_rem
                scores[opp_idx] -= opp_rem
                end_reason = "p1_rack_out" if p_idx == 0 else "p2_rack_out"
                turn += 1
                break

        elif isinstance(action, SwapAction):
            drawn = apply_swap(bag, rack, action.tiles, rng)
            consecutive_passes = 0
            history.append(
                TurnRecord(
                    turn=turn,
                    player=p_idx + 1,
                    action_type="swap",
                    score_gained=0,
                    p1_score=scores[0],
                    p2_score=scores[1],
                    bag_remaining=len(bag),
                    swapped_tiles=tuple(action.tiles),
                    drawn_tiles=tuple(drawn),
                )
            )

        else:
            consecutive_passes += 1
            history.append(
                TurnRecord(
                    turn=turn,
                    player=p_idx + 1,
                    action_type="pass",
                    score_gained=0,
                    p1_score=scores[0],
                    p2_score=scores[1],
                    bag_remaining=len(bag),
                )
            )
            if consecutive_passes >= MAX_CONSECUTIVE_PASSES:
                scores[0] -= sum(tile_value(t) for t in racks[0])
                scores[1] -= sum(tile_value(t) for t in racks[1])
                end_reason = "three_passes"
                turn += 1
                break

        turn += 1
    else:
        # Hit max_turns cap: apply standard unplayed tile deduction
        scores[0] -= sum(tile_value(t) for t in racks[0])
        scores[1] -= sum(tile_value(t) for t in racks[1])

    if scores[0] > scores[1]:
        winner = 1
    elif scores[1] > scores[0]:
        winner = 2
    else:
        winner = 0

    return GameResult(
        seed=seed,
        p1_score=scores[0],
        p2_score=scores[1],
        winner=winner,
        turns=turn,
        end_reason=end_reason,
        p1_rack_remaining=tuple(racks[0]),
        p2_rack_remaining=tuple(racks[1]),
        bag_remaining=len(bag),
        history=history,
        final_board=board,
        initial_racks=initial_racks,
        pass_count=consecutive_passes,
    )
