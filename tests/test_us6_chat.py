from __future__ import annotations

from tests.conftest import create_and_login


class TestUS6InGameChat:
    """US-6: In-Game Chat."""

    def _start_game(self, app):
        c1, p1 = create_and_login(app, "ch_alice", "ch_alice@example.com")
        c2, p2 = create_and_login(app, "ch_bob", "ch_bob@example.com")
        inv_id = c1.post(
            "/wf/invite/new/",
            json={"invitee": "ch_bob", "ruleset": 5, "board_type": "normal"},
        ).json()["content"]["invitation"]["id"]
        game_id = c2.post(f"/wf/invite/{inv_id}/accept/", json={"seed": 9}).json()[
            "content"
        ]["id"]
        return c1, c2, p1, p2, game_id

    def test_ac6_1_and_ac6_2_send_and_fetch_chat_messages_chronologically(self, app):
        c1, c2, p1, p2, game_id = self._start_game(app)

        r1 = c1.post(f"/wf/game/{game_id}/chat/send/", json={"message": "Good luck!"})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["status"] == "success"
        assert isinstance(b1["content"]["sent"], (int, float))

        r2 = c2.post(f"/wf/game/{game_id}/chat/send/", json={"message": "You too!"})
        assert r2.status_code == 200
        assert r2.json()["status"] == "success"

        r_list = c1.post(f"/wf/game/{game_id}/chat/", json={})
        assert r_list.status_code == 200
        bl = r_list.json()
        assert bl["status"] == "success"
        msgs = bl["content"]["messages"]
        assert len(msgs) == 2
        assert msgs[0]["message"] == "Good luck!"
        assert msgs[0]["sender"] == "ch_alice"
        assert msgs[0]["sender_id"] == p1["id"]
        assert msgs[1]["message"] == "You too!"
        assert msgs[1]["sender"] == "ch_bob"
        assert msgs[1]["sender_id"] == p2["id"]
        assert msgs[0]["sent"] <= msgs[1]["sent"]

        # Game state reflects chat_count
        g = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g["chat_count"] == 2

    def test_ac6_non_participant_cannot_send_or_read_chat(self, app):
        _, _, _, _, game_id = self._start_game(app)
        c3, _ = create_and_login(app, "ch_eve", "ch_eve@example.com")

        r_send = c3.post(f"/wf/game/{game_id}/chat/send/", json={"message": "Sneak"})
        assert r_send.json()["status"] == "error"

        r_get = c3.post(f"/wf/game/{game_id}/chat/", json={})
        assert r_get.json()["status"] == "error"
