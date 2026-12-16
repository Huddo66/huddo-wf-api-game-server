# Wordfeud API (WFAPI) Game Server — User Stories, Acceptance Criteria & Test Traceability

This document tracks all User Stories (US-1 through US-7), their Acceptance Criteria (AC), the corresponding FastAPI endpoints and implementation modules, and the pytest tests verifying each requirement.

Run the full test suite:

```bash
pytest -v
```

---

## Global Protocol Contract (`Huddo66/wordfeud-api.js/api.js`)

- **Base path**: All endpoints are mounted under `/wf/` (`wfapi/app.py`).
- **Response envelopes**:
  - Success: `{ "status": "success", "content": { ... } }`
  - Error: `{ "status": "error", "content": { "type": "...", "message": "..." } }`
- **HTTP methods**: All endpoints use `POST` except `GET /wf/user/games/detail/?known_boards&game_format=log` (and health check `GET /wf/health`).
- **Session authentication**: Authenticated endpoints read `Cookie: sessionid=<token>`; login endpoints set `Set-Cookie: sessionid=<token>; Path=/; HttpOnly`.
- **Password handling**: Passwords arrive pre-hashed by the client as `SHA1(password + "JarJarBinks9")` hex; the server salts and hashes them at rest using PBKDF2-HMAC-SHA256 (`wfapi/auth.py`) and verifies with `hmac.compare_digest`.
- **Authoritative rules engine**: Reuses `wordfeud_ai/rules.py`, `board.py`, `gaddag.py`, `move_generator.py`, `simulator.py`, `wordfeud_export.py`, and `data/gaddag_sowpods.pkl` (267,751-word SOWPODS dictionary).

---

## US-1: User Accounts, Session Auth & Login Endpoints

> As a Wordfeud client (`wordfeud-api.js`), I want to authenticate via username, email, or user ID and receive a `sessionid` cookie, so that every subsequent API call runs under my authenticated user identity.

**Implementation**: `wfapi/auth.py`, `wfapi/db.py` (`users`, `sessions`), `wfapi/app.py`  
**Test module**: `tests/test_us1_auth.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-1.1** | Provide a user provisioning endpoint (`POST /wf/user/create/`) to create player/bot accounts (`username`, `email`, `password`) with salted/hashed passwords at rest and duplicate rejection. | `POST /wf/user/create/` | `TestUS1AuthAndAccounts::test_ac1_1_user_create_provisions_account_and_hashes_password_at_rest`<br>`TestUS1AuthAndAccounts::test_ac1_1_duplicate_username_or_email_returns_error_envelope` |
| **AC-1.2** | Validate credentials via username, email, or user ID, set `Set-Cookie: sessionid=<token>; Path=/; HttpOnly`, and return `{ "status": "success", "content": { "id", "username", "email" } }`. | `POST /wf/user/login/`<br>`POST /wf/user/login/email/`<br>`POST /wf/user/login/id/` | `TestUS1AuthAndAccounts::test_ac1_2_login_by_username_email_and_id_sets_sessionid_cookie` |
| **AC-1.3** | Invalid credentials return `{ "status": "error", ... }` without setting a session cookie; unauthenticated calls to protected endpoints return HTTP 401 with an error envelope. | All login & protected `/wf/*` routes | `TestUS1AuthAndAccounts::test_ac1_3_invalid_credentials_return_error_without_cookie`<br>`TestUS1AuthAndAccounts::test_ac1_3_unauthenticated_protected_endpoint_rejected` |

---

## US-2: Static Ruleset & Board Metadata

> As a Wordfeud client, I want to fetch the standard 15x15 board layout and International English tile points, so that clients can render and score boards identically to Wordfeud.

**Implementation**: `wfapi/engine.py` (`get_board_matrix`, `get_tile_points`), `wfapi/app.py`  
**Test module**: `tests/test_us2_metadata.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-2.1** | `POST /wf/board/{boardId}/` returns `{ "status": "success", "content": { "board": [[...15x15 ints...]] } }` matching `wordfeud_board_matrix()` for `boardId == 0`, and supports deterministic random boards for `boardId > 0`. | `POST /wf/board/{board_id}/` | `TestUS2StaticMetadata::test_ac2_1_standard_board_0_matches_wordfeud_board_matrix`<br>`TestUS2StaticMetadata::test_ac2_1_random_board_supported_and_deterministic_by_id` |
| **AC-2.2** | `POST /wf/tile_points/{rulesetId}/` returns `{ "status": "success", "content": { "tile_points": { "A": 1, ... } } }` for `rulesetId == 5` (International English SOWPODS), and returns an error envelope for unsupported rulesets. | `POST /wf/tile_points/{ruleset_id}/` | `TestUS2StaticMetadata::test_ac2_2_tile_points_for_ruleset_5_international_english`<br>`TestUS2StaticMetadata::test_ac2_2_unsupported_ruleset_returns_error` |

---

## US-3: Invitations & Random Matchmaking

> As a player or AI bot, I want to invite another user by username, accept/reject invitations, or join a random matchmaking queue, so that games start using the exact Wordfeud invitation flow.

**Implementation**: `wfapi/db.py` (`invitations`, `random_requests`, `games`), `wfapi/engine.py` (`initialize_new_game_state`), `wfapi/app.py`  
**Test module**: `tests/test_us3_invites.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-3.1** | `POST /wf/invite/new/` (`{ invitee, ruleset, board_type }`) creates a pending invitation and returns `content: { "invitation": { "id", "inviter", "invitee", "ruleset", "board_type", "created" } }`. | `POST /wf/invite/new/` | `TestUS3InvitationsAndMatchmaking::test_ac3_1_create_invitation_returns_pending_invitation` |
| **AC-3.2** | `POST /wf/invite/{inviteId}/accept/` validates the session user is the invitee, creates a new game (104-tile bag, 7 tiles dealt to each player, optional deterministic `seed`), marks the invite accepted, and returns `content: { "id": <new_game_id> }`. | `POST /wf/invite/{invite_id}/accept/` | `TestUS3InvitationsAndMatchmaking::test_ac3_2_accept_invitation_validates_invitee_and_creates_104_tile_game` |
| **AC-3.3** | `POST /wf/invite/{inviteId}/reject/` declines a pending invite and returns `{ "status": "success", "content": {} }`. | `POST /wf/invite/{invite_id}/reject/` | `TestUS3InvitationsAndMatchmaking::test_ac3_3_reject_invitation_declines_pending_invite` |
| **AC-3.4** | `POST /wf/random_request/create/` (`{ ruleset, board_type }`) queues the caller or pairs them immediately with another waiting user with the same ruleset and board type, returning `content: { "request": { ... } }`. | `POST /wf/random_request/create/` | `TestUS3InvitationsAndMatchmaking::test_ac3_4_random_matchmaking_queues_then_pairs_matching_ruleset_and_board` |

---

## US-4: Game State, Game List, Status & Packed Game History

> As a client or Game Analysis app, I want to fetch individual games, active game lists, and full packed `game_log` histories, so that both gameplay clients and `getGameHistory()` work out of the box.

**Implementation**: `wfapi/db.py`, `wfapi/engine.py` (`serialize_game`, `serialize_game_detail`), `wfapi/app.py`  
**Test module**: `tests/test_us4_games_state.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-4.1** | `POST /wf/game/{gameId}/` returns `content: { "game": { ... } }` conforming to `wordfeud_export.py`, exposing `rack` only for the authenticated session user while `is_running: true`. | `POST /wf/game/{game_id}/` | `TestUS4GameStateAndHistory::test_ac4_1_get_game_conforms_to_export_schema_and_hides_opponent_rack` |
| **AC-4.2** | `POST /wf/user/games/` returns `content: { "games": [...] }` for all games involving the session user. | `POST /wf/user/games/` | `TestUS4GameStateAndHistory::test_ac4_2_user_games_lists_all_games_for_session_user` |
| **AC-4.3** | `GET /wf/user/games/detail/?known_boards&game_format=log` returns `content: { "games": [... with "game_log"], "boards": [...], "rulesets": [...] }` with packed moves matching `wordfeud_export.py`. | `GET /wf/user/games/detail/` | `TestUS4GameStateAndHistory::test_ac4_3_games_detail_get_endpoint_returns_game_log_boards_rulesets` |
| **AC-4.4** | `POST /wf/user/status/`, `POST /wf/user/relationships/`, and `POST /wf/user/notifications/` return valid `{ "status": "success", "content": ... }` payloads. | `POST /wf/user/status/`<br>`POST /wf/user/relationships/`<br>`POST /wf/user/notifications/` | `TestUS4GameStateAndHistory::test_ac4_4_status_relationships_and_notifications_endpoints` |

---

## US-5: Gameplay Actions — Move, Swap, Pass & Resign

> As a player or AI bot, I want to play words, swap tiles, pass, or resign via the exact WFAPI endpoints, so that complete Wordfeud games execute with authoritative SOWPODS validation and scoring.

**Implementation**: `wfapi/engine.py` (`execute_move`, `execute_swap`, `execute_pass`, `execute_resign`), `wfapi/db.py` (`update_game_state`), `wfapi/app.py`  
**Test module**: `tests/test_us5_gameplay.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-5.1** | `POST /wf/game/{gameId}/move/` validates turn ownership, rack ownership (`*` blanks), center `(7, 7)` first move, connectivity, and SOWPODS legality; scores premiums and `+40` bingo; draws replacement tiles; detects rack-out endgame (`+2x` opp rack swing); and returns `content: { "new_tiles", "points", "main_word" }`. | `POST /wf/game/{game_id}/move/` | `TestUS5GameplayActions::test_ac5_1_valid_first_move_with_wildcard_scores_and_draws`<br>`TestUS5GameplayActions::test_ac5_1_seven_tile_bingo_adds_40_bonus`<br>`TestUS5GameplayActions::test_ac5_1_rack_out_endgame_applies_2x_opponent_rack_swing` |
| **AC-5.2** | `POST /wf/game/{gameId}/swap/` enforces `bag_count >= 7` and tile ownership, swaps with the bag, advances turn, and returns `content: { "updated", "new_tiles" }`. | `POST /wf/game/{game_id}/swap/` | `TestUS5GameplayActions::test_ac5_2_swap_tiles_requires_bag_ge_7_and_returns_new_tiles` |
| **AC-5.3** | `POST /wf/game/{gameId}/pass/` advances the turn, ends the game on 3 consecutive passes (deducting each player's remaining rack), and returns `{ "status": "success", "content": {} }`. | `POST /wf/game/{game_id}/pass/` | `TestUS5GameplayActions::test_ac5_3_three_consecutive_passes_end_game_and_deduct_racks` |
| **AC-5.4** | `POST /wf/game/{gameId}/resign/` ends the game (`is_running: false`, `end_game: 2`), records the opponent as winner, and returns `{ "status": "success", "content": {} }`. | `POST /wf/game/{game_id}/resign/` | `TestUS5GameplayActions::test_ac5_4_resign_ends_game_with_end_game_2_and_opponent_winner` |
| **AC-5.5** | Illegal moves, out-of-turn plays, swaps with `< 7` tiles in bag, or actions on finished games return `{ "status": "error", "content": { "type", "message" } }` without mutating game state. | `/move/`, `/swap/`, `/pass/`, `/resign/` | `TestUS5GameplayActions::test_ac5_5_illegal_actions_return_error_without_mutating_state` |

---

## US-6: In-Game Chat

> As a player, I want to send and fetch chat messages on a game, so that the full `api.js` surface is supported.

**Implementation**: `wfapi/db.py` (`chat_messages`, `add_chat_message`, `list_chat_messages`, `count_chat_messages`), `wfapi/app.py`  
**Test module**: `tests/test_us6_chat.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-6.1** | `POST /wf/game/{gameId}/chat/send/` (`{ message }`) persists the message for a participant and returns `content: { "sent": <timestamp> }`. | `POST /wf/game/{game_id}/chat/send/` | `TestUS6InGameChat::test_ac6_1_and_ac6_2_send_and_fetch_chat_messages_chronologically`<br>`TestUS6InGameChat::test_ac6_non_participant_cannot_send_or_read_chat` |
| **AC-6.2** | `POST /wf/game/{gameId}/chat/` returns `content: { "messages": [...] }` ordered chronologically (and updates `chat_count` in game responses). | `POST /wf/game/{game_id}/chat/` | `TestUS6InGameChat::test_ac6_1_and_ac6_2_send_and_fetch_chat_messages_chronologically`<br>`TestUS6InGameChat::test_ac6_non_participant_cannot_send_or_read_chat` |

---

## US-7: Persistence & End-to-End `wordfeud-api.js` Compatibility Test

> As a developer, I want all users, sessions, invites, games, chat, and move logs persisted in SQLite and verified against `wordfeud-api.js`, so that restarts preserve state and real clients work seamlessly.

**Implementation**: `wfapi/db.py` (SQLite WAL mode), `wfapi/app.py` (`create_app`)  
**Test module**: `tests/test_us7_e2e_persistence.py`

| AC | Acceptance Criterion | Endpoints | Pytest Verification |
| --- | --- | --- | --- |
| **AC-7.1** | Restarting the server preserves all accounts, sessions, active games, hidden racks, bag order, and packed `game_log` histories. | Full `/wf/*` surface across app restarts | `TestUS7PersistenceAndEndToEnd::test_ac7_1_server_restart_preserves_accounts_sessions_racks_bag_and_log` |
| **AC-7.2** | Automated end-to-end test plays a complete 2-player game (`login -> invite -> accept -> board/ruleset -> moves/swap/pass/chat -> game end -> getGameHistory`) and independently replays `game_log` to verify every response envelope and final score against Wordfeud International English rules. | Full `/wf/*` lifecycle | `TestUS7PersistenceAndEndToEnd::test_ac7_2_complete_two_player_game_e2e_and_history_replay` |

---

## Summary

| User Story | Test File | Tests | Status |
| --- | --- | --- | --- |
| US-1: User Accounts, Session Auth & Login | `tests/test_us1_auth.py` | 5 | Passing |
| US-2: Static Ruleset & Board Metadata | `tests/test_us2_metadata.py` | 4 | Passing |
| US-3: Invitations & Random Matchmaking | `tests/test_us3_invites.py` | 4 | Passing |
| US-4: Game State, List, Status & History | `tests/test_us4_games_state.py` | 4 | Passing |
| US-5: Gameplay Actions (Move/Swap/Pass/Resign) | `tests/test_us5_gameplay.py` | 7 | Passing |
| US-6: In-Game Chat | `tests/test_us6_chat.py` | 2 | Passing |
| US-7: Persistence & Full E2E Compatibility | `tests/test_us7_e2e_persistence.py` | 2 | Passing |
| **Total** | **7 test modules** | **28** | **28 / 28 Passing** |
