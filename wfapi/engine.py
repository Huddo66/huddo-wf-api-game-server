from __future__ import annotations

import json
import random
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple

from wordfeud_ai.board import Board
from wordfeud_ai.gaddag import GADDAG
from wordfeud_ai.move_generator import validate_and_score_move
from wordfeud_ai.rules import (
    BOARD_SIZE,
    CENTER,
    MAX_CONSECUTIVE_PASSES,
    MIN_BAG_FOR_SWAP,
    RACK_SIZE,
    Premium,
    tile_value,
)
from wordfeud_ai.simulator import apply_swap, draw_tiles, make_bag
from wordfeud_ai.wordfeud_export import (
    WORDFEUD_RULESET_EN_SOWPODS,
    WORDFEUD_STANDARD_BOARD_ID,
    wf_tile_token,
    wordfeud_board_matrix,
    wordfeud_ruleset_payload,
)


def get_board_matrix(board_id: int) -> List[List[int]]:
    """Return a 15x15 bonus matrix for `board_id`.

    - board_id == 0: authoritative standard Wordfeud board (`wordfeud_board_matrix()`).
    - board_id > 0: deterministic random board with the exact same bonus-square
      multiset as the standard board and center (7, 7) fixed to 0.
    """
    standard = wordfeud_board_matrix()
    if board_id == WORDFEUD_STANDARD_BOARD_ID:
        return standard
    if board_id < 0:
        raise ValueError("board_id must be non-negative")

    rng = random.Random(board_id)
    bonuses = [
        standard[r][c]
        for r in range(BOARD_SIZE)
        for c in range(BOARD_SIZE)
        if (r, c) != CENTER
    ]
    rng.shuffle(bonuses)
    matrix: List[List[int]] = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
    idx = 0
    for r in range(BOARD_SIZE):
        for c in range(BOARD_SIZE):
            if (r, c) == CENTER:
                matrix[r][c] = 0
            else:
                matrix[r][c] = bonuses[idx]
                idx += 1
    return matrix


def matrix_to_premium_map(matrix: List[List[int]]) -> Dict[Tuple[int, int], Premium]:
    """Convert a 15x15 integer matrix into a Board premium_map."""
    premiums: Dict[Tuple[int, int], Premium] = {}
    for r in range(BOARD_SIZE):
        for c in range(BOARD_SIZE):
            val = matrix[r][c]
            if val:
                premiums[(r, c)] = Premium(val)
    return premiums


def get_tile_points(ruleset_id: int) -> Optional[Dict[str, int]]:
    """Return tile points map for supported ruleset IDs (5 = International English SOWPODS)."""
    if ruleset_id != WORDFEUD_RULESET_EN_SOWPODS:
        return None
    return dict(wordfeud_ruleset_payload()["tile_points"])


def initialize_new_game_state(
    ruleset: int,
    board_type: str = "normal",
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """Create initial 104-tile Wordfeud game state (7 tiles each, 90 in bag)."""
    if ruleset != WORDFEUD_RULESET_EN_SOWPODS:
        raise ValueError(f"Unsupported ruleset: {ruleset}")

    actual_seed = seed if seed is not None else secrets.randbits(31)
    rng = random.Random(actual_seed)

    if board_type == "random":
        board_id = rng.randint(1, 1_000_000)
    else:
        board_id = WORDFEUD_STANDARD_BOARD_ID

    board_matrix = get_board_matrix(board_id)
    raw_bag = make_bag(rng)
    raw_p1: List[str] = []
    raw_p2: List[str] = []
    draw_tiles(raw_bag, raw_p1)
    draw_tiles(raw_bag, raw_p2)

    p1_rack = [wf_tile_token(t) for t in raw_p1]
    p2_rack = [wf_tile_token(t) for t in raw_p2]
    bag = [wf_tile_token(t) for t in raw_bag]

    now = time.time()
    game_log = [
        {
            "type": "start",
            "tiles": [list(p1_rack), list(p2_rack)],
            "timestamp": float(now),
        }
    ]
    return {
        "board_id": board_id,
        "board_matrix": board_matrix,
        "ruleset": ruleset,
        "p1_rack": p1_rack,
        "p2_rack": p2_rack,
        "bag": bag,
        "board_tiles": [],
        "current_player": 0,
        "move_count": 0,
        "pass_count": 0,
        "is_running": True,
        "end_game": 0,
        "winner_id": None,
        "last_move": None,
        "game_log": game_log,
        "rng_seed": actual_seed,
        "created_at": now,
        "updated_at": now,
    }


def serialize_game(
    game_row: Dict[str, Any],
    viewer_user_id: int,
    chat_count: int = 0,
) -> Dict[str, Any]:
    """Serialize a DB game row into the Wordfeud `game` JSON schema (`wordfeud_export.py`)."""
    is_running = bool(game_row["is_running"])
    p1_id = int(game_row["p1_id"])
    p2_id = int(game_row["p2_id"])
    p1_rack = json.loads(game_row["p1_rack_json"])
    p2_rack = json.loads(game_row["p2_rack_json"])
    bag = json.loads(game_row["bag_json"])
    tiles = json.loads(game_row["board_tiles_json"])
    last_move = (
        json.loads(game_row["last_move_json"])
        if game_row["last_move_json"] is not None
        else None
    )
    created_ts = int(game_row["created_at"])
    updated_ts = int(game_row["updated_at"])

    p1_obj: Dict[str, Any] = {
        "id": p1_id,
        "username": game_row["p1_username"],
        "score": int(game_row["p1_score"]),
        "position": 0,
        "avatar_updated": float(created_ts),
        "is_local": p1_id == viewer_user_id,
    }
    if p1_id == viewer_user_id or not is_running:
        p1_obj["rack"] = p1_rack

    p2_obj: Dict[str, Any] = {
        "id": p2_id,
        "username": game_row["p2_username"],
        "score": int(game_row["p2_score"]),
        "position": 1,
        "avatar_updated": float(created_ts),
        "is_local": p2_id == viewer_user_id,
    }
    if p2_id == viewer_user_id or not is_running:
        p2_obj["rack"] = p2_rack

    return {
        "id": int(game_row["id"]),
        "board": int(game_row["board_id"]),
        "ruleset": int(game_row["ruleset"]),
        "move_count": int(game_row["move_count"]),
        "is_running": is_running,
        "end_game": int(game_row["end_game"]),
        "created": created_ts,
        "updated": updated_ts,
        "current_player": int(game_row["current_player"]),
        "last_move": last_move,
        "players": [p1_obj, p2_obj],
        "chat_count": chat_count,
        "seen_finished": not is_running,
        "read_chat_count": 0,
        "hidden": False,
        "chat_muted": False,
        "tiles": tiles,
        "bag_count": len(bag),
        "pass_count": int(game_row["pass_count"]),
        "is_tutorial": False,
        "rating": 0,
        "rating_delta": 0,
    }


def serialize_game_detail(
    game_row: Dict[str, Any],
    viewer_user_id: int,
    chat_count: int = 0,
) -> Dict[str, Any]:
    """Serialize a DB game row into Wordfeud's `games/detail/?game_format=log` entry."""
    is_running = bool(game_row["is_running"])
    p1_id = int(game_row["p1_id"])
    p2_id = int(game_row["p2_id"])
    created_ts = int(game_row["created_at"])
    updated_ts = int(game_row["updated_at"])
    game_log = json.loads(game_row["game_log_json"])

    return {
        "id": int(game_row["id"]),
        "board": int(game_row["board_id"]),
        "ruleset": int(game_row["ruleset"]),
        "end_game": int(game_row["end_game"]),
        "created": created_ts,
        "updated": updated_ts,
        "current_player": int(game_row["current_player"]),
        "players": [
            {
                "id": p1_id,
                "username": game_row["p1_username"],
                "position": 0,
                "avatar_updated": float(created_ts),
                "is_local": p1_id == viewer_user_id,
            },
            {
                "id": p2_id,
                "username": game_row["p2_username"],
                "position": 1,
                "avatar_updated": float(created_ts),
                "is_local": p2_id == viewer_user_id,
            },
        ],
        "chat_count": chat_count,
        "seen_finished": not is_running,
        "read_chat_count": 0,
        "hidden": False,
        "chat_muted": False,
        "is_tutorial": False,
        "game_log": game_log,
        "rating": 0,
        "rating_delta": 0,
    }


def wf_to_internal_tile(tile: str) -> str:
    return "?" if tile in ("*", "?") else tile.upper()


def internal_to_wf_tile(tile: str) -> str:
    return "*" if tile in ("?", "*") else tile.upper()


class GameRuleError(Exception):
    def __init__(self, err_type: str, message: str) -> None:
        self.err_type = err_type
        self.message = message
        super().__init__(message)


def _check_turn_and_running(
    game_row: Dict[str, Any],
    user_id: int,
    *,
    require_turn: bool = True,
) -> int:
    p1_id = int(game_row["p1_id"])
    p2_id = int(game_row["p2_id"])
    if user_id not in (p1_id, p2_id):
        raise GameRuleError("forbidden", "You are not a participant in this game")
    if not bool(game_row["is_running"]):
        raise GameRuleError("game_over", "Game is already finished")
    player_pos = 0 if user_id == p1_id else 1
    if require_turn and int(game_row["current_player"]) != player_pos:
        raise GameRuleError("not_your_turn", "It is not your turn")
    return player_pos


def _winner_from_scores(
    p1_id: int, p2_id: int, p1_score: int, p2_score: int
) -> Optional[int]:
    if p1_score > p2_score:
        return p1_id
    if p2_score > p1_score:
        return p2_id
    return None


def _reconstruct_board(game_row: Dict[str, Any]) -> Board:
    matrix = json.loads(game_row["board_matrix_json"])
    board = Board(premium_map=matrix_to_premium_map(matrix))
    for tile_entry in json.loads(game_row["board_tiles_json"]):
        x, y, letter, is_blank = tile_entry
        board.place_tile(int(y), int(x), str(letter).upper(), bool(is_blank))
    return board


def execute_move(
    game_row: Dict[str, Any],
    user_id: int,
    move_tiles: List[List[Any]],
    ruleset: Optional[int],
    gaddag: GADDAG,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Validate, score, and apply a tile placement move.

    Returns (db_updates, response_content).
    """
    player_pos = _check_turn_and_running(game_row, user_id, require_turn=True)
    if ruleset is not None and int(ruleset) != int(game_row["ruleset"]):
        raise GameRuleError("invalid_ruleset", "Ruleset mismatch for this game")
    if not move_tiles:
        raise GameRuleError("invalid_move", "Move must contain at least one tile")

    placements: List[Tuple[int, int, str, bool]] = []
    for entry in move_tiles:
        if not isinstance(entry, (list, tuple)) or len(entry) != 4:
            raise GameRuleError(
                "invalid_move",
                "Each move entry must be [x, y, letter, is_wildcard]",
            )
        x, y, letter, is_wildcard = entry
        if not isinstance(x, int) or not isinstance(y, int):
            raise GameRuleError("invalid_move", "Tile coordinates must be integers")
        placements.append((y, x, str(letter).upper(), bool(is_wildcard)))

    board = _reconstruct_board(game_row)
    p1_rack = list(json.loads(game_row["p1_rack_json"]))
    p2_rack = list(json.loads(game_row["p2_rack_json"]))
    racks = [p1_rack, p2_rack]
    my_rack = racks[player_pos]
    internal_rack = [wf_to_internal_tile(t) for t in my_rack]

    is_valid, points, main_word_or_reason = validate_and_score_move(
        board, gaddag, internal_rack, placements
    )
    if not is_valid:
        raise GameRuleError("illegal_move", main_word_or_reason)

    main_word = main_word_or_reason

    # Determine direction and order placements along axis
    rows = {r for r, _, _, _ in placements}
    if len(placements) == 1:
        r0, c0, _, _ = placements[0]
        has_h = (c0 > 0 and board.is_occupied(r0, c0 - 1)) or (
            c0 + 1 < BOARD_SIZE and board.is_occupied(r0, c0 + 1)
        )
        direction = "H" if has_h else "V"
    elif len(rows) == 1:
        direction = "H"
    else:
        direction = "V"

    if direction == "H":
        ordered = sorted(placements, key=lambda p: (p[1], p[0]))
    else:
        ordered = sorted(placements, key=lambda p: (p[0], p[1]))

    # Remove played tiles from rack
    for _, _, letter, is_blank in ordered:
        token = "*" if is_blank else letter
        my_rack.remove(token)

    # Draw replacement tiles from end of bag
    bag = list(json.loads(game_row["bag_json"]))
    drawn_wf: List[str] = []
    while len(my_rack) < RACK_SIZE and bag:
        tile = bag.pop()
        my_rack.append(tile)
        drawn_wf.append(tile)

    # Update board tiles
    board_tiles = list(json.loads(game_row["board_tiles_json"]))
    for r, c, letter, is_blank in ordered:
        board_tiles.append([c, r, letter, bool(is_blank)])

    scores = [int(game_row["p1_score"]), int(game_row["p2_score"])]
    scores[player_pos] += points

    now = time.time()
    move_count = int(game_row["move_count"]) + 1
    first_r, first_c, _, _ = ordered[0]
    packed_tiles = [
        f"*{letter}" if is_blank else letter for _, _, letter, is_blank in ordered
    ]

    game_log = list(json.loads(game_row["game_log_json"]))
    game_log.append(
        {
            "type": "packed_move",
            "player": player_pos,
            "x": first_c,
            "y": first_r,
            "horizontal": direction == "H",
            "tiles": packed_tiles,
            "new_tiles": list(drawn_wf),
            "timestamp": float(now),
        }
    )

    last_move = {
        "move_type": "move",
        "user_id": user_id,
        "move": [[c, r, letter, bool(is_blank)] for r, c, letter, is_blank in ordered],
        "main_word": main_word,
        "points": points,
    }

    is_running = True
    end_game = 0
    winner_id = None
    next_player = 1 - player_pos

    # Check rack-out endgame (+opp_rem to winner, -opp_rem to opponent => +2x swing)
    if not bag and not my_rack:
        opp_pos = 1 - player_pos
        opp_rem = sum(tile_value(wf_to_internal_tile(t)) for t in racks[opp_pos])
        scores[player_pos] += opp_rem
        scores[opp_pos] -= opp_rem
        is_running = False
        end_game = 1
        winner_id = _winner_from_scores(
            int(game_row["p1_id"]), int(game_row["p2_id"]), scores[0], scores[1]
        )
        next_player = player_pos

    updates = {
        "p1_score": scores[0],
        "p2_score": scores[1],
        "p1_rack": racks[0],
        "p2_rack": racks[1],
        "bag": bag,
        "board_tiles": board_tiles,
        "current_player": next_player,
        "move_count": move_count,
        "pass_count": 0,
        "is_running": is_running,
        "end_game": end_game,
        "winner_id": winner_id,
        "last_move": last_move,
        "game_log": game_log,
        "updated_at": now,
    }
    response = {
        "new_tiles": drawn_wf,
        "points": points,
        "main_word": main_word,
    }
    return updates, response


def execute_swap(
    game_row: Dict[str, Any],
    user_id: int,
    tiles_to_swap: List[str],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Validate and execute a tile swap."""
    player_pos = _check_turn_and_running(game_row, user_id, require_turn=True)
    p1_rack = list(json.loads(game_row["p1_rack_json"]))
    p2_rack = list(json.loads(game_row["p2_rack_json"]))
    racks = [p1_rack, p2_rack]
    bag = list(json.loads(game_row["bag_json"]))

    if len(bag) < MIN_BAG_FOR_SWAP:
        raise GameRuleError(
            "too_few_tiles_in_bag",
            f"Swap requires at least {MIN_BAG_FOR_SWAP} tiles in bag; only {len(bag)} remain",
        )
    if not tiles_to_swap or len(tiles_to_swap) > len(racks[player_pos]):
        raise GameRuleError("invalid_swap", "Must swap between 1 and rack size tiles")

    internal_bag = [wf_to_internal_tile(t) for t in bag]
    internal_rack = [wf_to_internal_tile(t) for t in racks[player_pos]]
    internal_swap = [wf_to_internal_tile(t) for t in tiles_to_swap]

    rng = random.Random(int(game_row["rng_seed"]) + int(game_row["move_count"]) * 7919 + 17)
    try:
        drawn_internal = apply_swap(internal_bag, internal_rack, internal_swap, rng)
    except ValueError as exc:
        raise GameRuleError("invalid_swap", str(exc)) from exc

    racks[player_pos] = [internal_to_wf_tile(t) for t in internal_rack]
    new_bag = [internal_to_wf_tile(t) for t in internal_bag]
    drawn_wf = [internal_to_wf_tile(t) for t in drawn_internal]
    swapped_wf = [internal_to_wf_tile(t) for t in internal_swap]

    now = time.time()
    move_count = int(game_row["move_count"]) + 1
    game_log = list(json.loads(game_row["game_log_json"]))
    game_log.append(
        {
            "type": "swap",
            "player": player_pos,
            "tile_count": len(swapped_wf),
            "tiles": swapped_wf,
            "new_tiles": drawn_wf,
            "timestamp": float(now),
        }
    )

    last_move = {
        "move_type": "swap",
        "user_id": user_id,
        "tile_count": len(swapped_wf),
    }

    updates = {
        "p1_score": int(game_row["p1_score"]),
        "p2_score": int(game_row["p2_score"]),
        "p1_rack": racks[0],
        "p2_rack": racks[1],
        "bag": new_bag,
        "board_tiles": json.loads(game_row["board_tiles_json"]),
        "current_player": 1 - player_pos,
        "move_count": move_count,
        "pass_count": 0,
        "is_running": True,
        "end_game": 0,
        "winner_id": None,
        "last_move": last_move,
        "game_log": game_log,
        "updated_at": now,
    }
    response = {"updated": now, "new_tiles": drawn_wf}
    return updates, response


def execute_pass(
    game_row: Dict[str, Any],
    user_id: int,
) -> Dict[str, Any]:
    """Validate and execute a pass turn (3 consecutive passes end the game)."""
    player_pos = _check_turn_and_running(game_row, user_id, require_turn=True)
    p1_rack = list(json.loads(game_row["p1_rack_json"]))
    p2_rack = list(json.loads(game_row["p2_rack_json"]))
    scores = [int(game_row["p1_score"]), int(game_row["p2_score"])]
    pass_count = int(game_row["pass_count"]) + 1
    move_count = int(game_row["move_count"]) + 1
    now = time.time()

    game_log = list(json.loads(game_row["game_log_json"]))
    game_log.append(
        {
            "type": "pass",
            "player": player_pos,
            "timestamp": float(now),
        }
    )

    last_move = {
        "move_type": "pass",
        "user_id": user_id,
    }

    is_running = True
    end_game = 0
    winner_id = None
    next_player = 1 - player_pos

    if pass_count >= MAX_CONSECUTIVE_PASSES:
        scores[0] -= sum(tile_value(wf_to_internal_tile(t)) for t in p1_rack)
        scores[1] -= sum(tile_value(wf_to_internal_tile(t)) for t in p2_rack)
        is_running = False
        end_game = 1
        winner_id = _winner_from_scores(
            int(game_row["p1_id"]), int(game_row["p2_id"]), scores[0], scores[1]
        )
        next_player = player_pos

    return {
        "p1_score": scores[0],
        "p2_score": scores[1],
        "p1_rack": p1_rack,
        "p2_rack": p2_rack,
        "bag": json.loads(game_row["bag_json"]),
        "board_tiles": json.loads(game_row["board_tiles_json"]),
        "current_player": next_player,
        "move_count": move_count,
        "pass_count": pass_count,
        "is_running": is_running,
        "end_game": end_game,
        "winner_id": winner_id,
        "last_move": last_move,
        "game_log": game_log,
        "updated_at": now,
    }


def execute_resign(
    game_row: Dict[str, Any],
    user_id: int,
) -> Dict[str, Any]:
    """Validate and execute resignation (end_game = 2, opponent wins)."""
    player_pos = _check_turn_and_running(game_row, user_id, require_turn=False)
    p1_id = int(game_row["p1_id"])
    p2_id = int(game_row["p2_id"])
    winner_id = p2_id if player_pos == 0 else p1_id
    now = time.time()

    game_log = list(json.loads(game_row["game_log_json"]))
    game_log.append(
        {
            "type": "resign",
            "player": player_pos,
            "timestamp": float(now),
        }
    )

    last_move = {
        "move_type": "resign",
        "user_id": user_id,
    }

    return {
        "p1_score": int(game_row["p1_score"]),
        "p2_score": int(game_row["p2_score"]),
        "p1_rack": json.loads(game_row["p1_rack_json"]),
        "p2_rack": json.loads(game_row["p2_rack_json"]),
        "bag": json.loads(game_row["bag_json"]),
        "board_tiles": json.loads(game_row["board_tiles_json"]),
        "current_player": int(game_row["current_player"]),
        "move_count": int(game_row["move_count"]),
        "pass_count": int(game_row["pass_count"]),
        "is_running": False,
        "end_game": 2,
        "winner_id": winner_id,
        "last_move": last_move,
        "game_log": game_log,
        "updated_at": now,
    }
