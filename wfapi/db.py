from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


class Database:
    """SQLite persistence layer for the Wordfeud API Game Server."""

    def __init__(self, db_path: str | Path = "data/wfapi.sqlite3") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS invitations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    inviter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    invitee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    ruleset INTEGER NOT NULL,
                    board_type TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    game_id INTEGER,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS random_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    ruleset INTEGER NOT NULL,
                    board_type TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'waiting',
                    game_id INTEGER,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS games (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    board_id INTEGER NOT NULL,
                    board_matrix_json TEXT NOT NULL,
                    ruleset INTEGER NOT NULL,
                    p1_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    p2_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    p1_score INTEGER NOT NULL DEFAULT 0,
                    p2_score INTEGER NOT NULL DEFAULT 0,
                    p1_rack_json TEXT NOT NULL,
                    p2_rack_json TEXT NOT NULL,
                    bag_json TEXT NOT NULL,
                    board_tiles_json TEXT NOT NULL,
                    current_player INTEGER NOT NULL DEFAULT 0,
                    move_count INTEGER NOT NULL DEFAULT 0,
                    pass_count INTEGER NOT NULL DEFAULT 0,
                    is_running INTEGER NOT NULL DEFAULT 1,
                    end_game INTEGER NOT NULL DEFAULT 0,
                    winner_id INTEGER,
                    last_move_json TEXT,
                    game_log_json TEXT NOT NULL,
                    rng_seed INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
                    sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    message TEXT NOT NULL,
                    sent_at REAL NOT NULL
                );
                """
            )

    def create_user(
        self,
        username: str,
        email: str,
        password_salt: str,
        password_hash: str,
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (username, email, password_salt, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (username, email, password_salt, password_hash, now),
            )
            uid = int(cur.lastrowid)
            return {
                "id": uid,
                "username": username,
                "email": email,
                "created_at": now,
            }

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
            return dict(row) if row is not None else None

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?", (email,)
            ).fetchone()
            return dict(row) if row is not None else None

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            return dict(row) if row is not None else None

    def create_session(self, token: str, user_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, user_id, time.time()),
            )

    def get_user_by_session(self, token: str) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT u.*
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            return dict(row) if row is not None else None

    # --- Invitations ---

    def create_invitation(
        self,
        inviter_id: int,
        invitee_id: int,
        ruleset: int,
        board_type: str,
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO invitations (inviter_id, invitee_id, ruleset, board_type, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (inviter_id, invitee_id, ruleset, board_type, now),
            )
            inv_id = int(cur.lastrowid)
        return self.get_invitation(inv_id)  # type: ignore[return-value]

    def get_invitation(self, invite_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT i.*, u1.username AS inviter_username, u2.username AS invitee_username
                FROM invitations i
                JOIN users u1 ON u1.id = i.inviter_id
                JOIN users u2 ON u2.id = i.invitee_id
                WHERE i.id = ?
                """,
                (invite_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def mark_invitation_accepted(self, invite_id: int, game_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE invitations SET status = 'accepted', game_id = ? WHERE id = ?",
                (game_id, invite_id),
            )

    def mark_invitation_rejected(self, invite_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE invitations SET status = 'rejected' WHERE id = ?",
                (invite_id,),
            )

    def list_pending_invitations(self, user_id: int) -> Dict[str, List[Dict[str, Any]]]:
        with self.connect() as conn:
            received = conn.execute(
                """
                SELECT i.*, u1.username AS inviter_username, u2.username AS invitee_username
                FROM invitations i
                JOIN users u1 ON u1.id = i.inviter_id
                JOIN users u2 ON u2.id = i.invitee_id
                WHERE i.invitee_id = ? AND i.status = 'pending'
                ORDER BY i.created_at ASC
                """,
                (user_id,),
            ).fetchall()
            sent = conn.execute(
                """
                SELECT i.*, u1.username AS inviter_username, u2.username AS invitee_username
                FROM invitations i
                JOIN users u1 ON u1.id = i.inviter_id
                JOIN users u2 ON u2.id = i.invitee_id
                WHERE i.inviter_id = ? AND i.status = 'pending'
                ORDER BY i.created_at ASC
                """,
                (user_id,),
            ).fetchall()
            return {
                "received": [dict(r) for r in received],
                "sent": [dict(r) for r in sent],
            }

    # --- Games ---

    def _insert_game(
        self,
        conn: sqlite3.Connection,
        p1_id: int,
        p2_id: int,
        state: Dict[str, Any],
    ) -> int:
        cur = conn.execute(
            """
            INSERT INTO games (
                board_id, board_matrix_json, ruleset,
                p1_id, p2_id, p1_score, p2_score,
                p1_rack_json, p2_rack_json, bag_json, board_tiles_json,
                current_player, move_count, pass_count,
                is_running, end_game, winner_id, last_move_json,
                game_log_json, rng_seed, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                state["board_id"],
                json.dumps(state["board_matrix"]),
                state["ruleset"],
                p1_id,
                p2_id,
                json.dumps(state["p1_rack"]),
                json.dumps(state["p2_rack"]),
                json.dumps(state["bag"]),
                json.dumps(state["board_tiles"]),
                state["current_player"],
                state["move_count"],
                state["pass_count"],
                1 if state["is_running"] else 0,
                state["end_game"],
                state["winner_id"],
                json.dumps(state["last_move"]) if state["last_move"] is not None else None,
                json.dumps(state["game_log"]),
                state["rng_seed"],
                state["created_at"],
                state["updated_at"],
            ),
        )
        return int(cur.lastrowid)

    def create_game(self, p1_id: int, p2_id: int, state: Dict[str, Any]) -> int:
        with self.connect() as conn:
            return self._insert_game(conn, p1_id, p2_id, state)

    def get_game(self, game_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT g.*,
                       u1.username AS p1_username,
                       u2.username AS p2_username
                FROM games g
                JOIN users u1 ON u1.id = g.p1_id
                JOIN users u2 ON u2.id = g.p2_id
                WHERE g.id = ?
                """,
                (game_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def list_games_for_user(self, user_id: int) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT g.*,
                       u1.username AS p1_username,
                       u2.username AS p2_username
                FROM games g
                JOIN users u1 ON u1.id = g.p1_id
                JOIN users u2 ON u2.id = g.p2_id
                WHERE g.p1_id = ? OR g.p2_id = ?
                ORDER BY g.updated_at DESC, g.id DESC
                """,
                (user_id, user_id),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_game_state(self, game_id: int, updates: Dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE games
                SET p1_score = ?,
                    p2_score = ?,
                    p1_rack_json = ?,
                    p2_rack_json = ?,
                    bag_json = ?,
                    board_tiles_json = ?,
                    current_player = ?,
                    move_count = ?,
                    pass_count = ?,
                    is_running = ?,
                    end_game = ?,
                    winner_id = ?,
                    last_move_json = ?,
                    game_log_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    updates["p1_score"],
                    updates["p2_score"],
                    json.dumps(updates["p1_rack"]),
                    json.dumps(updates["p2_rack"]),
                    json.dumps(updates["bag"]),
                    json.dumps(updates["board_tiles"]),
                    updates["current_player"],
                    updates["move_count"],
                    updates["pass_count"],
                    1 if updates["is_running"] else 0,
                    updates["end_game"],
                    updates["winner_id"],
                    json.dumps(updates["last_move"])
                    if updates["last_move"] is not None
                    else None,
                    json.dumps(updates["game_log"]),
                    updates["updated_at"],
                    game_id,
                ),
            )

    # --- Chat ---

    def add_chat_message(self, game_id: int, sender_id: int, message: str) -> float:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_messages (game_id, sender_id, message, sent_at)
                VALUES (?, ?, ?, ?)
                """,
                (game_id, sender_id, message, now),
            )
        return now

    def list_chat_messages(self, game_id: int) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.game_id, c.sender_id, u.username AS sender, c.message, c.sent_at AS sent
                FROM chat_messages c
                JOIN users u ON u.id = c.sender_id
                WHERE c.game_id = ?
                ORDER BY c.sent_at ASC, c.id ASC
                """,
                (game_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_chat_messages(self, game_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM chat_messages WHERE game_id = ?",
                (game_id,),
            ).fetchone()
            return int(row[0]) if row is not None else 0

    # --- Random Matchmaking ---

    def create_or_match_random_request(
        self,
        user_id: int,
        ruleset: int,
        board_type: str,
        game_state_factory,
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            waiting = conn.execute(
                """
                SELECT * FROM random_requests
                WHERE ruleset = ? AND board_type = ? AND status = 'waiting' AND user_id != ?
                ORDER BY created_at ASC, id ASC
                LIMIT 1
                """,
                (ruleset, board_type, user_id),
            ).fetchone()

            if waiting is not None:
                state = game_state_factory()
                game_id = self._insert_game(conn, int(waiting["user_id"]), user_id, state)
                conn.execute(
                    "UPDATE random_requests SET status = 'matched', game_id = ? WHERE id = ?",
                    (game_id, int(waiting["id"])),
                )
                cur = conn.execute(
                    """
                    INSERT INTO random_requests (user_id, ruleset, board_type, status, game_id, created_at)
                    VALUES (?, ?, ?, 'matched', ?, ?)
                    """,
                    (user_id, ruleset, board_type, game_id, now),
                )
                req_id = int(cur.lastrowid)
                return {
                    "id": req_id,
                    "ruleset": ruleset,
                    "board_type": board_type,
                    "status": "matched",
                    "game_id": game_id,
                    "created": now,
                }

            cur = conn.execute(
                """
                INSERT INTO random_requests (user_id, ruleset, board_type, status, game_id, created_at)
                VALUES (?, ?, ?, 'waiting', NULL, ?)
                """,
                (user_id, ruleset, board_type, now),
            )
            req_id = int(cur.lastrowid)
            return {
                "id": req_id,
                "ruleset": ruleset,
                "board_type": board_type,
                "status": "waiting",
                "game_id": None,
                "created": now,
            }
