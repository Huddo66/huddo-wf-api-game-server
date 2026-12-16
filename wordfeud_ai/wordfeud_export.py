"""Wordfeud API-compatible JSON exporters (`game` and `game_history`) and Postgres JSONB loader."""

from __future__ import annotations

import datetime as _dt
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .rules import BOARD_SIZE, LETTER_VALUES, PREMIUM_MAP, TILE_DISTRIBUTION, Premium
from .simulator import GameResult, TurnRecord

WORDFEUD_RULESET_EN_SOWPODS = 5
WORDFEUD_STANDARD_BOARD_ID = 0


def wf_tile_token(tile: str) -> str:
    """Convert internal rack token ('?' for blank) to Wordfeud JSON token ('*')."""
    return "*" if tile == "?" else tile


def wordfeud_board_matrix() -> List[List[int]]:
    """Return the 15x15 integer premium matrix used by Wordfeud `boards[0].board`."""
    return [
        [PREMIUM_MAP.get((r, c), Premium.NONE).value for c in range(BOARD_SIZE)]
        for r in range(BOARD_SIZE)
    ]


def wordfeud_ruleset_payload() -> Dict[str, Any]:
    """Return the Wordfeud International English ruleset object (`ruleset: 5`)."""
    letters = sorted(k for k in LETTER_VALUES if k != "?")
    return {
        "ruleset": WORDFEUD_RULESET_EN_SOWPODS,
        "language_code": "en",
        "tile_points": {k: LETTER_VALUES[k] for k in letters},
        "tile_counts": {k: TILE_DISTRIBUTION[k] for k in letters},
    }


def _ordered_placements(rec: TurnRecord) -> List[Tuple[int, int, str, bool]]:
    """Order placements along the move axis (left-to-right for H, top-to-bottom for V)."""
    if rec.direction == "H":
        return sorted(rec.placements, key=lambda p: (p[1], p[0]))
    return sorted(rec.placements, key=lambda p: (p[0], p[1]))


def _build_last_move(
    rec: Optional[TurnRecord],
    player_ids: Tuple[int, int],
) -> Optional[Dict[str, Any]]:
    if rec is None:
        return None
    user_id = player_ids[rec.player - 1]
    if rec.action_type == "play":
        ordered = _ordered_placements(rec)
        return {
            "move_type": "move",
            "user_id": user_id,
            "move": [[c, r, letter, is_blank] for r, c, letter, is_blank in ordered],
            "main_word": rec.word or "",
            "points": rec.score_gained,
        }
    if rec.action_type == "swap":
        return {
            "move_type": "swap",
            "user_id": user_id,
            "tile_count": len(rec.swapped_tiles),
        }
    return {
        "move_type": "pass",
        "user_id": user_id,
    }


def export_wordfeud_game(
    result: GameResult,
    game_id: int,
    p1_name: str = "wordfeud_ai",
    p2_name: str = "greedy_bot",
    p1_id: int = 900001,
    p2_id: int = 900002,
    created_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Export a completed GameResult in Wordfeud's `game` endpoint JSON format."""
    base_ts = int(created_ts if created_ts is not None else time.time())
    updated_ts = base_ts + max(1, len(result.history) * 15)
    last_rec = result.history[-1] if result.history else None
    current_player = (last_rec.player - 1) if last_rec is not None else 0

    tiles: List[List[Any]] = []
    if result.final_board is not None:
        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                t = result.final_board.grid[r][c]
                if t is not None:
                    tiles.append([c, r, t.letter, bool(t.is_blank)])

    game_obj: Dict[str, Any] = {
        "id": int(game_id),
        "board": WORDFEUD_STANDARD_BOARD_ID,
        "ruleset": WORDFEUD_RULESET_EN_SOWPODS,
        "move_count": len(result.history),
        "is_running": False,
        "end_game": 1,
        "created": base_ts,
        "updated": updated_ts,
        "current_player": current_player,
        "last_move": _build_last_move(last_rec, (p1_id, p2_id)),
        "players": [
            {
                "id": p1_id,
                "username": p1_name,
                "score": result.p1_score,
                "position": 0,
                "avatar_updated": float(base_ts),
                "is_local": False,
            },
            {
                "id": p2_id,
                "username": p2_name,
                "score": result.p2_score,
                "position": 1,
                "avatar_updated": float(base_ts),
                "is_local": True,
                "rack": [wf_tile_token(t) for t in result.p2_rack_remaining],
            },
        ],
        "chat_count": 0,
        "seen_finished": True,
        "read_chat_count": 0,
        "hidden": False,
        "chat_muted": False,
        "tiles": tiles,
        "bag_count": result.bag_remaining,
        "pass_count": result.pass_count,
        "is_tutorial": False,
        "rating": 0,
        "rating_delta": 0,
    }

    return {
        "status": "success",
        "content": {
            "game": game_obj,
            "rulesets": [wordfeud_ruleset_payload()],
            "boards": [
                {
                    "board_id": WORDFEUD_STANDARD_BOARD_ID,
                    "board": wordfeud_board_matrix(),
                }
            ],
        },
    }


def export_wordfeud_history(
    result: GameResult,
    game_id: int,
    p1_name: str = "wordfeud_ai",
    p2_name: str = "greedy_bot",
    p1_id: int = 900001,
    p2_id: int = 900002,
    created_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Export a completed GameResult in Wordfeud's `game_history` / `move_history` JSON format."""
    base_ts = int(created_ts if created_ts is not None else time.time())
    updated_ts = base_ts + max(1, len(result.history) * 15)
    last_rec = result.history[-1] if result.history else None
    current_player = (last_rec.player - 1) if last_rec is not None else 0

    game_log: List[Dict[str, Any]] = [
        {
            "type": "start",
            "tiles": [
                [wf_tile_token(t) for t in result.initial_racks[0]],
                [wf_tile_token(t) for t in result.initial_racks[1]],
            ],
            "timestamp": float(base_ts),
        }
    ]

    for idx, rec in enumerate(result.history, start=1):
        ts = float(base_ts + idx * 15)
        player_pos = rec.player - 1
        if rec.action_type == "play":
            ordered = _ordered_placements(rec)
            first_r, first_c, _, _ = ordered[0]
            packed_tiles = [
                f"*{letter}" if is_blank else letter
                for _, _, letter, is_blank in ordered
            ]
            game_log.append(
                {
                    "type": "packed_move",
                    "player": player_pos,
                    "x": first_c,
                    "y": first_r,
                    "horizontal": rec.direction == "H",
                    "tiles": packed_tiles,
                    "new_tiles": [wf_tile_token(t) for t in rec.drawn_tiles],
                    "timestamp": ts,
                }
            )
        elif rec.action_type == "swap":
            game_log.append(
                {
                    "type": "swap",
                    "player": player_pos,
                    "tile_count": len(rec.swapped_tiles),
                    "tiles": [wf_tile_token(t) for t in rec.swapped_tiles],
                    "new_tiles": [wf_tile_token(t) for t in rec.drawn_tiles],
                    "timestamp": ts,
                }
            )
        else:
            game_log.append(
                {
                    "type": "pass",
                    "player": player_pos,
                    "timestamp": ts,
                }
            )

    return {
        "id": int(game_id),
        "board": WORDFEUD_STANDARD_BOARD_ID,
        "ruleset": WORDFEUD_RULESET_EN_SOWPODS,
        "end_game": 1,
        "created": base_ts,
        "updated": updated_ts,
        "current_player": current_player,
        "players": [
            {
                "id": p1_id,
                "username": p1_name,
                "position": 0,
                "avatar_updated": float(base_ts),
                "is_local": False,
            },
            {
                "id": p2_id,
                "username": p2_name,
                "position": 1,
                "avatar_updated": float(base_ts),
                "is_local": True,
            },
        ],
        "chat_count": 0,
        "seen_finished": True,
        "read_chat_count": 0,
        "hidden": False,
        "chat_muted": False,
        "is_tutorial": False,
        "game_log": game_log,
        "rating": 0,
        "rating_delta": 0,
    }


def _iso_utc(ts: Optional[int | float]) -> Optional[str]:
    if ts is None:
        return None
    return _dt.datetime.fromtimestamp(float(ts), tz=_dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def build_game_bundle(
    game_payload: Dict[str, Any],
    history_payload: Dict[str, Any],
    *,
    run_name: Optional[str] = None,
    seed: Optional[int] = None,
    end_reason: Optional[str] = None,
    winner: Optional[int] = None,
) -> Dict[str, Any]:
    """Wrap Wordfeud `game` and `move_history` dicts with top-level game metadata."""
    wf_game = game_payload["content"]["game"]
    wf_players = wf_game["players"]
    p1 = wf_players[0]
    p2 = wf_players[1]
    p1_score = int(p1["score"])
    p2_score = int(p2["score"])

    if winner is None:
        if p1_score > p2_score:
            winner = 1
        elif p2_score > p1_score:
            winner = 2
        else:
            winner = 0

    winner_username: Optional[str]
    if winner == 1:
        winner_username = p1["username"]
    elif winner == 2:
        winner_username = p2["username"]
    else:
        winner_username = None

    created_ts = wf_game.get("created")
    updated_ts = wf_game.get("updated")

    return {
        "schema_version": "wordfeud_ai_bundle_v1",
        "game_id": int(wf_game["id"]),
        "run_name": run_name,
        "seed": seed,
        "ruleset": wf_game.get("ruleset", WORDFEUD_RULESET_EN_SOWPODS),
        "board": wf_game.get("board", WORDFEUD_STANDARD_BOARD_ID),
        "players": [
            {
                "id": p1["id"],
                "username": p1["username"],
                "position": p1["position"],
                "score": p1_score,
            },
            {
                "id": p2["id"],
                "username": p2["username"],
                "position": p2["position"],
                "score": p2_score,
            },
        ],
        "final_score": {
            "p1": p1_score,
            "p2": p2_score,
            "margin": p1_score - p2_score,
        },
        "winner": winner,
        "winner_username": winner_username,
        "move_count": int(wf_game.get("move_count", 0)),
        "end_reason": end_reason,
        "started_at": _iso_utc(created_ts),
        "ended_at": _iso_utc(updated_ts),
        "created_ts": created_ts,
        "updated_ts": updated_ts,
        "game": game_payload,
        "move_history": history_payload,
    }


def save_bundle_to_dir(
    out_dir: str | Path,
    bundle: Dict[str, Any],
    *,
    indent: int = 2,
) -> Path:
    """Write a single combined `<game_id>.json` bundle file to `out_dir`."""
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{bundle['game_id']}.json"
    path.write_text(json.dumps(bundle, indent=indent), encoding="utf-8")
    return path


def save_game_to_dir(
    out_dir: str | Path,
    game_payload: Dict[str, Any],
    history_payload: Dict[str, Any],
) -> Tuple[Path, Path]:
    """Write separate `<id>_game.json` and `<id>_history.json` files to `out_dir`."""
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    game_id = history_payload["id"]
    game_path = dest / f"{game_id}_game.json"
    history_path = dest / f"{game_id}_history.json"
    game_path.write_text(json.dumps(game_payload), encoding="utf-8")
    history_path.write_text(json.dumps(history_payload), encoding="utf-8")
    return game_path, history_path


def export_db_games_to_dir(
    out_dir: str | Path,
    *,
    game_ids: Optional[Sequence[int]] = None,
    run_name: Optional[str] = None,
    limit: Optional[int] = None,
    database_url: Optional[str] = None,
) -> List[Path]:
    """Read selected games from `wordfeud_ai_games` and write `<game_id>.json` bundles."""
    import psycopg

    dsn = database_url or os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set; cannot read from PostgreSQL.")

    clauses: List[str] = []
    params: List[Any] = []
    if game_ids:
        clauses.append("id = ANY(%s)")
        params.append([int(gid) for gid in game_ids])
    if run_name:
        clauses.append("run_name = %s")
        params.append(run_name)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = ""
    if limit is not None:
        limit_sql = "LIMIT %s"
        params.append(int(limit))

    query = f"""
        SELECT id, run_name, seed, winner, end_reason, game_json, history_json
        FROM wordfeud_ai_games
        {where_sql}
        ORDER BY id ASC
        {limit_sql};
    """

    written: List[Path] = []
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            for row in cur.fetchall():
                _, r_run_name, r_seed, r_winner, r_end_reason, game_json, history_json = row
                bundle = build_game_bundle(
                    game_json,
                    history_json,
                    run_name=r_run_name,
                    seed=r_seed,
                    end_reason=r_end_reason,
                    winner=r_winner,
                )
                written.append(save_bundle_to_dir(out_dir, bundle))
    return written


def save_games_to_postgres(
    records: Sequence[Dict[str, Any]],
    database_url: Optional[str] = None,
) -> int:
    """Upsert exported Wordfeud games into the `wordfeud_ai_games` PostgreSQL JSONB table."""
    import psycopg

    dsn = database_url or os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set; cannot write to PostgreSQL.")

    upsert_sql = """
    INSERT INTO wordfeud_ai_games (
        id, run_name, seed, p1_name, p2_name,
        p1_score, p2_score, winner, move_count, end_reason,
        game_json, history_json
    ) VALUES (
        %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s,
        %s::jsonb, %s::jsonb
    )
    ON CONFLICT (id) DO UPDATE SET
        run_name = EXCLUDED.run_name,
        seed = EXCLUDED.seed,
        p1_name = EXCLUDED.p1_name,
        p2_name = EXCLUDED.p2_name,
        p1_score = EXCLUDED.p1_score,
        p2_score = EXCLUDED.p2_score,
        winner = EXCLUDED.winner,
        move_count = EXCLUDED.move_count,
        end_reason = EXCLUDED.end_reason,
        game_json = EXCLUDED.game_json,
        history_json = EXCLUDED.history_json,
        created_at = NOW();
    """

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            for rec in records:
                cur.execute(
                    upsert_sql,
                    (
                        int(rec["id"]),
                        str(rec["run_name"]),
                        int(rec["seed"]),
                        str(rec["p1_name"]),
                        str(rec["p2_name"]),
                        int(rec["p1_score"]),
                        int(rec["p2_score"]),
                        int(rec["winner"]),
                        int(rec["move_count"]),
                        str(rec["end_reason"]),
                        json.dumps(rec["game_json"]),
                        json.dumps(rec["history_json"]),
                    ),
                )
        conn.commit()
    return len(records)
