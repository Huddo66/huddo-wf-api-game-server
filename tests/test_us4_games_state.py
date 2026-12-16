from __future__ import annotations

from tests.conftest import create_and_login
from wordfeud_ai.wordfeud_export import wordfeud_board_matrix, wordfeud_ruleset_payload


class TestUS4GameStateAndHistory:
    """US-4: Game State, Game List, Status & Packed Game History."""

    def _start_game(self, app, u1="g_alice", u2="g_bob", seed=77):
        c1, p1 = create_and_login(app, u1, f"{u1}@example.com")
        c2, p2 = create_and_login(app, u2, f"{u2}@example.com")
        inv_id = c1.post(
            "/wf/invite/new/",
            json={"invitee": u2, "ruleset": 5, "board_type": "normal"},
        ).json()["content"]["invitation"]["id"]
        game_id = c2.post(
            f"/wf/invite/{inv_id}/accept/",
            json={"seed": seed},
        ).json()["content"]["id"]
        return c1, c2, p1, p2, game_id

    def test_ac4_1_get_game_conforms_to_export_schema_and_hides_opponent_rack(self, app):
        c1, c2, p1, p2, game_id = self._start_game(app)

        # Fetch as player 1
        r1 = c1.post(f"/wf/game/{game_id}/", json={})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["status"] == "success"
        game1 = b1["content"]["game"]

        assert game1["id"] == game_id
        assert game1["board"] == 0
        assert game1["ruleset"] == 5
        assert game1["is_running"] is True
        assert game1["end_game"] == 0
        assert game1["bag_count"] == 90
        assert game1["move_count"] == 0
        assert game1["pass_count"] == 0
        assert game1["current_player"] == 0
        assert game1["tiles"] == []
        assert len(game1["players"]) == 2

        pl0, pl1 = game1["players"][0], game1["players"][1]
        assert pl0["id"] == p1["id"] and pl0["is_local"] is True
        assert "rack" in pl0 and len(pl0["rack"]) == 7
        assert pl1["id"] == p2["id"] and pl1["is_local"] is False
        assert "rack" not in pl1

        # Fetch as player 2 -> sees only player 2's rack
        r2 = c2.post(f"/wf/game/{game_id}/", json={})
        assert r2.status_code == 200
        game2 = r2.json()["content"]["game"]
        assert "rack" not in game2["players"][0]
        assert game2["players"][0]["is_local"] is False
        assert "rack" in game2["players"][1] and len(game2["players"][1]["rack"]) == 7
        assert game2["players"][1]["is_local"] is True

        # Third-party user cannot access game
        c3, _ = create_and_login(app, "outsider", "outsider@example.com")
        r3 = c3.post(f"/wf/game/{game_id}/", json={})
        assert r3.json()["status"] == "error"

    def test_ac4_2_user_games_lists_all_games_for_session_user(self, app):
        c1, c2, _, _, game_id = self._start_game(app, "lg_a", "lg_b")
        c3, _ = create_and_login(app, "lg_c", "lg_c@example.com")

        r1 = c1.post("/wf/user/games/", json={})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["status"] == "success"
        games = b1["content"]["games"]
        assert len(games) == 1
        assert games[0]["id"] == game_id
        assert "rack" in games[0]["players"][0]
        assert "rack" not in games[0]["players"][1]

        # Outsider sees 0 games
        r3 = c3.post("/wf/user/games/", json={})
        assert r3.json()["status"] == "success"
        assert r3.json()["content"]["games"] == []

    def test_ac4_3_games_detail_get_endpoint_returns_game_log_boards_rulesets(self, app):
        c1, _, _, _, game_id = self._start_game(app, "dt_a", "dt_b")

        res = c1.get("/wf/user/games/detail/?known_boards&game_format=log")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        content = body["content"]
        assert "games" in content and "boards" in content and "rulesets" in content
        assert len(content["games"]) == 1

        g = content["games"][0]
        assert g["id"] == game_id
        assert "game_log" in g
        assert len(g["game_log"]) >= 1
        assert g["game_log"][0]["type"] == "start"
        assert len(g["game_log"][0]["tiles"]) == 2
        assert len(g["game_log"][0]["tiles"][0]) == 7
        assert len(g["game_log"][0]["tiles"][1]) == 7

        assert content["boards"] == [{"board_id": 0, "board": wordfeud_board_matrix()}]
        assert content["rulesets"] == [wordfeud_ruleset_payload()]

        # If known_boards=0 is passed, board 0 can be omitted
        res_known = c1.get("/wf/user/games/detail/?known_boards=0&game_format=log")
        assert res_known.status_code == 200
        assert res_known.json()["content"]["boards"] == []

    def test_ac4_4_status_relationships_and_notifications_endpoints(self, app):
        c1, c2, _, _, game_id = self._start_game(app, "st_a", "st_b")
        c3, _ = create_and_login(app, "st_c", "st_c@example.com")
        # Pending invite from st_c to st_a
        c3.post(
            "/wf/invite/new/",
            json={"invitee": "st_a", "ruleset": 5, "board_type": "normal"},
        )

        r_status = c1.post("/wf/user/status/", json={})
        assert r_status.status_code == 200
        bs = r_status.json()
        assert bs["status"] == "success"
        assert len(bs["content"]["games"]) == 1
        assert bs["content"]["games"][0]["id"] == game_id
        assert len(bs["content"]["invites_received"]) == 1
        assert bs["content"]["invites_received"][0]["inviter"] == "st_c"

        r_rel = c1.post("/wf/user/relationships/", json={})
        assert r_rel.status_code == 200
        br = r_rel.json()
        assert br["status"] == "success"
        assert "relationships" in br["content"]

        r_notif = c1.post("/wf/user/notifications/", json={})
        assert r_notif.status_code == 200
        bn = r_notif.json()
        assert bn["status"] == "success"
        assert "entries" in bn["content"]
