from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from wordfeud_ai.gaddag import GADDAG
from wordfeud_ai.wordfeud_export import wordfeud_ruleset_payload

from .auth import generate_session_token, hash_password_at_rest, verify_password
from .db import Database
from .engine import (
    GameRuleError,
    execute_move,
    execute_pass,
    execute_resign,
    execute_swap,
    get_board_matrix,
    get_tile_points,
    initialize_new_game_state,
    serialize_game,
    serialize_game_detail,
)


def wf_success(content: Any) -> Dict[str, Any]:
    return {"status": "success", "content": content}


def wf_error(
    err_type: str,
    message: str,
    status_code: int = 200,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "error",
            "content": {"type": err_type, "message": message},
        },
    )


class WFAPIError(Exception):
    def __init__(self, err_type: str, message: str, status_code: int = 200) -> None:
        self.err_type = err_type
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class UserCreateRequest(BaseModel):
    username: str
    email: str
    password: str


class LoginUsernameRequest(BaseModel):
    username: str
    password: str


class LoginEmailRequest(BaseModel):
    email: str
    password: str


class LoginIdRequest(BaseModel):
    id: int
    password: str


class InviteNewRequest(BaseModel):
    invitee: str
    ruleset: int = 5
    board_type: str = "normal"


class InviteAcceptRequest(BaseModel):
    seed: Optional[int] = None


class RandomRequestCreate(BaseModel):
    ruleset: int = 5
    board_type: str = "normal"
    seed: Optional[int] = None


class MoveRequest(BaseModel):
    move: List[List[Any]]
    ruleset: Optional[int] = None
    words: Optional[List[str]] = None


class SwapRequest(BaseModel):
    tiles: List[str]


class ChatSendRequest(BaseModel):
    message: str


_DEFAULT_GADDAG: Optional[GADDAG] = None


def _get_default_gaddag() -> GADDAG:
    global _DEFAULT_GADDAG
    if _DEFAULT_GADDAG is None:
        _DEFAULT_GADDAG = GADDAG.load(Path("data/gaddag_sowpods.pkl"))
    return _DEFAULT_GADDAG


def create_app(
    db_path: Optional[str | Path] = None,
    gaddag: Optional[GADDAG] = None,
) -> FastAPI:
    resolved_db = db_path or os.environ.get("WFAPI_DB_PATH", "data/wfapi.sqlite3")
    db = Database(resolved_db)

    app = FastAPI(title="Wordfeud API (WFAPI) Game Server")
    app.state.db = db
    app.state.gaddag = gaddag

    def get_gaddag() -> GADDAG:
        if app.state.gaddag is None:
            app.state.gaddag = _get_default_gaddag()
        return app.state.gaddag

    app.state.get_gaddag = get_gaddag

    @app.exception_handler(WFAPIError)
    async def _handle_wfapi_error(_request: Request, exc: WFAPIError) -> JSONResponse:
        return wf_error(exc.err_type, exc.message, status_code=exc.status_code)

    def require_user(request: Request) -> Dict[str, Any]:
        token = request.cookies.get("sessionid")
        if not token:
            raise WFAPIError("login_required", "Authentication required", status_code=401)
        user = db.get_user_by_session(token)
        if user is None:
            raise WFAPIError("login_required", "Invalid or expired session", status_code=401)
        return user

    router = APIRouter(prefix="/wf")

    @router.get("/health")
    def health():
        g = get_gaddag()
        return wf_success({"ok": True, "dictionary_words": g.word_count})

    def _public_user(user: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": user["id"],
            "username": user["username"],
            "email": user["email"],
        }

    def _login_response(user: Optional[Dict[str, Any]], password: str) -> JSONResponse:
        if user is None or not verify_password(
            password, user["password_salt"], user["password_hash"]
        ):
            return wf_error("wrong_password", "Invalid credentials")
        token = generate_session_token()
        db.create_session(token, int(user["id"]))
        resp = JSONResponse(content=wf_success(_public_user(user)))
        resp.set_cookie(
            key="sessionid",
            value=token,
            path="/",
            httponly=True,
        )
        return resp

    @router.post("/user/create/")
    def create_user(payload: UserCreateRequest):
        username = payload.username.strip()
        email = payload.email.strip()
        if not username or not email or not payload.password:
            return wf_error("invalid_input", "Username, email, and password are required")
        salt, pw_hash = hash_password_at_rest(payload.password)
        try:
            user = db.create_user(username, email, salt, pw_hash)
        except sqlite3.IntegrityError:
            return wf_error("duplicate_user", "Username or email already exists")
        return wf_success(_public_user(user))

    @router.post("/user/login/")
    def login_username(payload: LoginUsernameRequest):
        user = db.get_user_by_username(payload.username.strip())
        return _login_response(user, payload.password)

    @router.post("/user/login/email/")
    def login_email(payload: LoginEmailRequest):
        user = db.get_user_by_email(payload.email.strip())
        return _login_response(user, payload.password)

    @router.post("/user/login/id/")
    def login_id(payload: LoginIdRequest):
        user = db.get_user_by_id(payload.id)
        return _login_response(user, payload.password)

    def _format_invitation(inv: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": inv["id"],
            "inviter": inv["inviter_username"],
            "invitee": inv["invitee_username"],
            "ruleset": inv["ruleset"],
            "board_type": inv["board_type"],
            "created": inv["created_at"],
        }

    @router.post("/user/status/")
    def user_status(user: Dict[str, Any] = Depends(require_user)):
        uid = int(user["id"])
        games = [
            serialize_game(g, uid, chat_count=db.count_chat_messages(int(g["id"])))
            for g in db.list_games_for_user(uid)
        ]
        invites = db.list_pending_invitations(uid)
        return wf_success(
            {
                "games": games,
                "invites_received": [_format_invitation(i) for i in invites["received"]],
                "invites_sent": [_format_invitation(i) for i in invites["sent"]],
            }
        )

    @router.post("/user/relationships/")
    def user_relationships(user: Dict[str, Any] = Depends(require_user)):
        uid = int(user["id"])
        games = db.list_games_for_user(uid)
        seen: Dict[int, Dict[str, Any]] = {}
        for g in games:
            if int(g["p1_id"]) == uid:
                opp_id, opp_name = int(g["p2_id"]), g["p2_username"]
            else:
                opp_id, opp_name = int(g["p1_id"]), g["p1_username"]
            if opp_id not in seen:
                seen[opp_id] = {"id": opp_id, "username": opp_name, "type": 0}
        return wf_success({"relationships": list(seen.values())})

    @router.post("/user/notifications/")
    def user_notifications(user: Dict[str, Any] = Depends(require_user)):
        uid = int(user["id"])
        entries = []
        invites = db.list_pending_invitations(uid)
        for inv in invites["received"]:
            entries.append(
                {
                    "type": "invite_received",
                    "invite_id": inv["id"],
                    "username": inv["inviter_username"],
                    "created": inv["created_at"],
                }
            )
        for g in db.list_games_for_user(uid):
            if g["is_running"]:
                cur_pos = int(g["current_player"])
                my_pos = 0 if int(g["p1_id"]) == uid else 1
                if cur_pos == my_pos:
                    entries.append(
                        {
                            "type": "your_turn",
                            "game_id": g["id"],
                            "updated": g["updated_at"],
                        }
                    )
        return wf_success({"entries": entries})

    @router.post("/user/games/")
    def user_games(user: Dict[str, Any] = Depends(require_user)):
        uid = int(user["id"])
        games = [
            serialize_game(g, uid, chat_count=db.count_chat_messages(int(g["id"])))
            for g in db.list_games_for_user(uid)
        ]
        return wf_success({"games": games})

    @router.get("/user/games/detail/")
    def user_games_detail(
        known_boards: Optional[str] = None,
        game_format: Optional[str] = None,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        rows = db.list_games_for_user(uid)
        known_set = set()
        if known_boards:
            for part in known_boards.split(","):
                part = part.strip()
                if part.isdigit():
                    known_set.add(int(part))

        games = [
            serialize_game_detail(
                g, uid, chat_count=db.count_chat_messages(int(g["id"]))
            )
            if game_format == "log"
            else serialize_game(
                g, uid, chat_count=db.count_chat_messages(int(g["id"]))
            )
            for g in rows
        ]

        boards_by_id: Dict[int, Any] = {}
        for g in rows:
            bid = int(g["board_id"])
            if bid not in known_set and bid not in boards_by_id:
                import json as _json

                boards_by_id[bid] = {
                    "board_id": bid,
                    "board": _json.loads(g["board_matrix_json"]),
                }
        boards = [boards_by_id[k] for k in sorted(boards_by_id)]
        rulesets = [wordfeud_ruleset_payload()]
        return wf_success({"games": games, "boards": boards, "rulesets": rulesets})

    @router.post("/game/{game_id}/")
    def get_game(game_id: int, user: Dict[str, Any] = Depends(require_user)):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        if uid not in (int(row["p1_id"]), int(row["p2_id"])):
            return wf_error("forbidden", "You are not a participant in this game")
        return wf_success(
            {
                "game": serialize_game(
                    row, uid, chat_count=db.count_chat_messages(game_id)
                )
            }
        )

    @router.post("/game/{game_id}/move/")
    def game_move(
        game_id: int,
        payload: MoveRequest,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        try:
            updates, resp = execute_move(
                row, uid, payload.move, payload.ruleset, get_gaddag()
            )
        except GameRuleError as exc:
            return wf_error(exc.err_type, exc.message)
        db.update_game_state(game_id, updates)
        return wf_success(resp)

    @router.post("/game/{game_id}/swap/")
    def game_swap(
        game_id: int,
        payload: SwapRequest,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        try:
            updates, resp = execute_swap(row, uid, payload.tiles)
        except GameRuleError as exc:
            return wf_error(exc.err_type, exc.message)
        db.update_game_state(game_id, updates)
        return wf_success(resp)

    @router.post("/game/{game_id}/pass/")
    def game_pass(
        game_id: int,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        try:
            updates = execute_pass(row, uid)
        except GameRuleError as exc:
            return wf_error(exc.err_type, exc.message)
        db.update_game_state(game_id, updates)
        return wf_success({})

    @router.post("/game/{game_id}/resign/")
    def game_resign(
        game_id: int,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        try:
            updates = execute_resign(row, uid)
        except GameRuleError as exc:
            return wf_error(exc.err_type, exc.message)
        db.update_game_state(game_id, updates)
        return wf_success({})

    @router.post("/game/{game_id}/chat/send/")
    def game_chat_send(
        game_id: int,
        payload: ChatSendRequest,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        if uid not in (int(row["p1_id"]), int(row["p2_id"])):
            return wf_error("forbidden", "You are not a participant in this game")
        if not payload.message or not payload.message.strip():
            return wf_error("invalid_message", "Message cannot be empty")
        sent_ts = db.add_chat_message(game_id, uid, payload.message)
        return wf_success({"sent": sent_ts})

    @router.post("/game/{game_id}/chat/")
    def game_chat_list(
        game_id: int,
        user: Dict[str, Any] = Depends(require_user),
    ):
        uid = int(user["id"])
        row = db.get_game(game_id)
        if row is None:
            return wf_error("game_not_found", f"Game {game_id} not found")
        if uid not in (int(row["p1_id"]), int(row["p2_id"])):
            return wf_error("forbidden", "You are not a participant in this game")
        return wf_success({"messages": db.list_chat_messages(game_id)})

    @router.post("/board/{board_id}/")
    def get_board(board_id: int, _user: Dict[str, Any] = Depends(require_user)):
        if board_id < 0:
            return wf_error("invalid_board", f"Invalid board_id: {board_id}")
        return wf_success({"board": get_board_matrix(board_id)})

    @router.post("/tile_points/{ruleset_id}/")
    def tile_points(ruleset_id: int, _user: Dict[str, Any] = Depends(require_user)):
        pts = get_tile_points(ruleset_id)
        if pts is None:
            return wf_error("unsupported_ruleset", f"Unsupported ruleset: {ruleset_id}")
        return wf_success({"tile_points": pts})

    @router.post("/invite/new/")
    def invite_new(
        payload: InviteNewRequest,
        user: Dict[str, Any] = Depends(require_user),
    ):
        if get_tile_points(payload.ruleset) is None:
            return wf_error("unsupported_ruleset", f"Unsupported ruleset: {payload.ruleset}")
        if payload.board_type not in ("normal", "random"):
            return wf_error("invalid_board_type", f"Unsupported board_type: {payload.board_type}")
        invitee = db.get_user_by_username(payload.invitee.strip())
        if invitee is None:
            return wf_error("user_not_found", f"User '{payload.invitee}' not found")
        if int(invitee["id"]) == int(user["id"]):
            return wf_error("invalid_invitee", "Cannot invite yourself")
        inv = db.create_invitation(
            inviter_id=int(user["id"]),
            invitee_id=int(invitee["id"]),
            ruleset=payload.ruleset,
            board_type=payload.board_type,
        )
        return wf_success(
            {
                "invitation": {
                    "id": inv["id"],
                    "inviter": inv["inviter_username"],
                    "invitee": inv["invitee_username"],
                    "ruleset": inv["ruleset"],
                    "board_type": inv["board_type"],
                    "created": inv["created_at"],
                }
            }
        )

    @router.post("/invite/{invite_id}/accept/")
    def invite_accept(
        invite_id: int,
        payload: Optional[InviteAcceptRequest] = None,
        user: Dict[str, Any] = Depends(require_user),
    ):
        inv = db.get_invitation(invite_id)
        if inv is None:
            return wf_error("invite_not_found", f"Invitation {invite_id} not found")
        if inv["status"] != "pending":
            return wf_error("invite_not_pending", "Invitation is no longer pending")
        if int(inv["invitee_id"]) != int(user["id"]):
            return wf_error("forbidden", "Only the invitee can accept this invitation")
        seed = payload.seed if payload is not None else None
        state = initialize_new_game_state(
            ruleset=int(inv["ruleset"]),
            board_type=str(inv["board_type"]),
            seed=seed,
        )
        game_id = db.create_game(
            p1_id=int(inv["inviter_id"]),
            p2_id=int(inv["invitee_id"]),
            state=state,
        )
        db.mark_invitation_accepted(invite_id, game_id)
        return wf_success({"id": game_id})

    @router.post("/invite/{invite_id}/reject/")
    def invite_reject(
        invite_id: int,
        user: Dict[str, Any] = Depends(require_user),
    ):
        inv = db.get_invitation(invite_id)
        if inv is None:
            return wf_error("invite_not_found", f"Invitation {invite_id} not found")
        if inv["status"] != "pending":
            return wf_error("invite_not_pending", "Invitation is no longer pending")
        if int(user["id"]) not in (int(inv["invitee_id"]), int(inv["inviter_id"])):
            return wf_error("forbidden", "Not authorized to reject this invitation")
        db.mark_invitation_rejected(invite_id)
        return wf_success({})

    @router.post("/random_request/create/")
    def random_request_create(
        payload: RandomRequestCreate,
        user: Dict[str, Any] = Depends(require_user),
    ):
        if get_tile_points(payload.ruleset) is None:
            return wf_error("unsupported_ruleset", f"Unsupported ruleset: {payload.ruleset}")
        if payload.board_type not in ("normal", "random"):
            return wf_error("invalid_board_type", f"Unsupported board_type: {payload.board_type}")
        req = db.create_or_match_random_request(
            user_id=int(user["id"]),
            ruleset=payload.ruleset,
            board_type=payload.board_type,
            game_state_factory=lambda: initialize_new_game_state(
                ruleset=payload.ruleset,
                board_type=payload.board_type,
                seed=payload.seed,
            ),
        )
        return wf_success({"request": req})

    app.include_router(router)
    return app


app = create_app()
