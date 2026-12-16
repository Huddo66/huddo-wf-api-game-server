from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import wf_hash_password
from wfapi.app import create_app
from wordfeud_ai.board import Board
from wordfeud_ai.gaddag import GADDAG
from wordfeud_ai.move_generator import generate_moves, validate_and_score_move
from wordfeud_ai.rules import tile_value
from wordfeud_ai.wordfeud_export import wordfeud_board_matrix, wordfeud_ruleset_payload


class TestUS7PersistenceAndEndToEnd:
    """US-7: Persistence & End-to-End wordfeud-api.js Compatibility Test."""

    def test_ac7_1_server_restart_preserves_accounts_sessions_racks_bag_and_log(
        self, db_path: Path, sowpods_gaddag: GADDAG
    ):
        # --- Boot 1 ---
        app1 = create_app(db_path=str(db_path), gaddag=sowpods_gaddag)
        c1 = TestClient(app1)
        c2 = TestClient(app1)

        pw1 = wf_hash_password("alpha_pw")
        pw2 = wf_hash_password("beta_pw")

        assert c1.post(
            "/wf/user/create/",
            json={"username": "persist_p1", "email": "p1@example.com", "password": pw1},
        ).json()["status"] == "success"
        assert c2.post(
            "/wf/user/create/",
            json={"username": "persist_p2", "email": "p2@example.com", "password": pw2},
        ).json()["status"] == "success"

        r_login1 = c1.post("/wf/user/login/", json={"username": "persist_p1", "password": pw1})
        r_login2 = c2.post("/wf/user/login/", json={"username": "persist_p2", "password": pw2})
        sess1 = r_login1.cookies["sessionid"]
        sess2 = r_login2.cookies["sessionid"]

        inv_id = c1.post(
            "/wf/invite/new/",
            json={"invitee": "persist_p2", "ruleset": 5, "board_type": "normal"},
        ).json()["content"]["invitation"]["id"]
        game_id = c2.post(
            f"/wf/invite/{inv_id}/accept/",
            json={"seed": 2026},
        ).json()["content"]["id"]

        # Play 1 legal move from p1's actual rack
        g1_before = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        p1_rack_internal = [
            "?" if t == "*" else t for t in g1_before["players"][0]["rack"]
        ]
        moves = generate_moves(Board(), sowpods_gaddag.root, p1_rack_internal)
        assert moves, "Expected at least one legal opening move"
        mv = moves[0]
        wf_move = [[c, r, letter, is_blank] for r, c, letter, is_blank in mv.placements]
        r_mv = c1.post(
            f"/wf/game/{game_id}/move/",
            json={"move": wf_move, "ruleset": 5, "words": [mv.word.upper()]},
        )
        assert r_mv.json()["status"] == "success"

        # Snapshot bag order, hidden racks, and game_log before restart
        conn = sqlite3.connect(str(db_path))
        snap_before = conn.execute(
            "SELECT p1_rack_json, p2_rack_json, bag_json, game_log_json FROM games WHERE id = ?",
            (game_id,),
        ).fetchone()
        conn.close()

        # --- Simulate Server Restart (brand new FastAPI app instance on same SQLite DB) ---
        app2 = create_app(db_path=str(db_path), gaddag=sowpods_gaddag)
        rc1 = TestClient(app2)
        rc2 = TestClient(app2)
        rc1.cookies.set("sessionid", sess1)
        rc2.cookies.set("sessionid", sess2)

        # Existing session cookies still work after restart
        g1_after = rc1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        g2_after = rc2.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g1_after["id"] == game_id
        assert g1_after["move_count"] == 1
        assert g1_after["current_player"] == 1
        assert g1_after["players"][0]["score"] == mv.score
        assert g1_after["players"][0]["rack"] == json.loads(snap_before[0])
        assert "rack" not in g1_after["players"][1]
        assert g2_after["players"][1]["rack"] == json.loads(snap_before[1])
        assert "rack" not in g2_after["players"][0]

        # Bag order and game_log preserved identically
        detail = rc1.get("/wf/user/games/detail/?known_boards&game_format=log").json()
        assert detail["status"] == "success"
        assert detail["content"]["games"][0]["game_log"] == json.loads(snap_before[3])

        conn = sqlite3.connect(str(db_path))
        bag_after = conn.execute(
            "SELECT bag_json FROM games WHERE id = ?", (game_id,)
        ).fetchone()[0]
        conn.close()
        assert bag_after == snap_before[2]

    def test_ac7_2_complete_two_player_game_e2e_and_history_replay(
        self, app, sowpods_gaddag: GADDAG
    ):
        """Full E2E flow matching wordfeud-api.js:
        login -> invite -> accept -> board/ruleset -> moves/swap/pass/chat -> game end -> getGameHistory
        and independently verifies every response envelope and final score.
        """
        c1 = TestClient(app)
        c2 = TestClient(app)
        pw1 = wf_hash_password("p1_pass")
        pw2 = wf_hash_password("p2_pass")

        # 1. Create & login both players
        assert c1.post(
            "/wf/user/create/",
            json={"username": "e2e_alice", "email": "e2e_alice@example.com", "password": pw1},
        ).json()["status"] == "success"
        assert c2.post(
            "/wf/user/create/",
            json={"username": "e2e_bob", "email": "e2e_bob@example.com", "password": pw2},
        ).json()["status"] == "success"

        l1 = c1.post("/wf/user/login/", json={"username": "e2e_alice", "password": pw1})
        l2 = c2.post("/wf/user/login/email/", json={"email": "e2e_bob@example.com", "password": pw2})
        assert l1.json()["status"] == "success" and "sessionid" in l1.cookies
        assert l2.json()["status"] == "success" and "sessionid" in l2.cookies

        # 2. Invite & accept (deterministic seed)
        inv_res = c1.post(
            "/wf/invite/new/",
            json={"invitee": "e2e_bob", "ruleset": 5, "board_type": "normal"},
        ).json()
        assert inv_res["status"] == "success"
        inv_id = inv_res["content"]["invitation"]["id"]

        acc_res = c2.post(f"/wf/invite/{inv_id}/accept/", json={"seed": 42}).json()
        assert acc_res["status"] == "success"
        game_id = acc_res["content"]["id"]

        # 3. Fetch board & tile_points metadata
        board_res = c1.post("/wf/board/0/", json={}).json()
        assert board_res["status"] == "success"
        assert board_res["content"]["board"] == wordfeud_board_matrix()

        tp_res = c1.post("/wf/tile_points/5/", json={}).json()
        assert tp_res["status"] == "success"
        assert tp_res["content"]["tile_points"] == wordfeud_ruleset_payload()["tile_points"]

        # 4. In-game chat
        assert c1.post(
            f"/wf/game/{game_id}/chat/send/", json={"message": "Ready to play!"}
        ).json()["status"] == "success"
        assert c2.post(
            f"/wf/game/{game_id}/chat/send/", json={"message": "Let's go!"}
        ).json()["status"] == "success"
        chat_res = c1.post(f"/wf/game/{game_id}/chat/", json={}).json()
        assert chat_res["status"] == "success"
        assert [m["message"] for m in chat_res["content"]["messages"]] == [
            "Ready to play!",
            "Let's go!",
        ]

        # 5. Play a complete 2-player game exercising moves, a swap, a pass, and natural game end
        clients = [c1, c2]
        did_swap = False
        did_pass = False
        board = Board()

        for step in range(120):
            g_state = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
            if not g_state["is_running"]:
                break

            cur = g_state["current_player"]
            cur_client = clients[cur]
            cur_game = cur_client.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
            rack_wf = cur_game["players"][cur]["rack"]
            rack_internal = ["?" if t == "*" else t for t in rack_wf]

            # Exercise swap once early when bag >= 7
            if step == 2 and not did_swap and cur_game["bag_count"] >= 7:
                sw = cur_client.post(
                    f"/wf/game/{game_id}/swap/",
                    json={"tiles": rack_wf[:2]},
                ).json()
                assert sw["status"] == "success"
                assert len(sw["content"]["new_tiles"]) == 2
                did_swap = True
                continue

            # Exercise a single pass once
            if step == 3 and not did_pass:
                ps = cur_client.post(f"/wf/game/{game_id}/pass/", json={}).json()
                assert ps == {"status": "success", "content": {}}
                did_pass = True
                continue

            legal = generate_moves(board, sowpods_gaddag.root, rack_internal)
            if legal:
                best = legal[0]
                wf_move = [
                    [c, r, letter, is_blank] for r, c, letter, is_blank in best.placements
                ]
                mv_res = cur_client.post(
                    f"/wf/game/{game_id}/move/",
                    json={"move": wf_move, "ruleset": 5, "words": [best.word.upper()]},
                ).json()
                assert mv_res["status"] == "success", mv_res
                assert mv_res["content"]["points"] == best.score
                board = board.apply_move(best)
            else:
                ps = cur_client.post(f"/wf/game/{game_id}/pass/", json={}).json()
                assert ps == {"status": "success", "content": {}}

        final_game = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert final_game["is_running"] is False
        assert final_game["end_game"] == 1
        assert did_swap and did_pass

        # 6. Fetch packed game history (getGameHistory endpoint) & independently replay + verify final scores
        hist_res = c1.get("/wf/user/games/detail/?known_boards&game_format=log").json()
        assert hist_res["status"] == "success"
        hist_game = next(g for g in hist_res["content"]["games"] if g["id"] == game_id)
        game_log = hist_game["game_log"]
        assert game_log[0]["type"] == "start"

        replay_board = Board()
        replay_racks = [
            ["?" if t == "*" else t for t in game_log[0]["tiles"][0]],
            ["?" if t == "*" else t for t in game_log[0]["tiles"][1]],
        ]
        replay_scores = [0, 0]
        consecutive_passes = 0

        for entry in game_log[1:]:
            etype = entry["type"]
            p = entry["player"]
            if etype == "packed_move":
                consecutive_passes = 0
                x, y = entry["x"], entry["y"]
                dx, dy = (1, 0) if entry["horizontal"] else (0, 1)
                placements = []
                cx, cy = x, y
                for token in entry["tiles"]:
                    while replay_board.is_occupied(cy, cx):
                        cx += dx
                        cy += dy
                    is_blank = token.startswith("*")
                    letter = token[1:] if is_blank else token
                    placements.append((cy, cx, letter, is_blank))
                    cx += dx
                    cy += dy

                ok, pts, _ = validate_and_score_move(
                    replay_board, sowpods_gaddag, replay_racks[p], placements
                )
                assert ok, f"Replayed move invalid: {entry}"
                replay_scores[p] += pts
                for r, c, letter, is_blank in placements:
                    replay_board.place_tile(r, c, letter, is_blank)
                    replay_racks[p].remove("?" if is_blank else letter)
                for nt in entry["new_tiles"]:
                    replay_racks[p].append("?" if nt == "*" else nt)
            elif etype == "swap":
                consecutive_passes = 0
                for st in entry["tiles"]:
                    replay_racks[p].remove("?" if st == "*" else st)
                for nt in entry["new_tiles"]:
                    replay_racks[p].append("?" if nt == "*" else nt)
            elif etype == "pass":
                consecutive_passes += 1

        # Apply authoritative Wordfeud endgame scoring to replay
        if consecutive_passes >= 3:
            replay_scores[0] -= sum(tile_value(t) for t in replay_racks[0])
            replay_scores[1] -= sum(tile_value(t) for t in replay_racks[1])
        else:
            # Rack-out endgame
            empty_p = 0 if len(replay_racks[0]) == 0 else 1
            opp_p = 1 - empty_p
            opp_rem = sum(tile_value(t) for t in replay_racks[opp_p])
            replay_scores[empty_p] += opp_rem
            replay_scores[opp_p] -= opp_rem

        assert final_game["players"][0]["score"] == replay_scores[0]
        assert final_game["players"][1]["score"] == replay_scores[1]
