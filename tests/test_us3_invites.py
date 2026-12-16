from __future__ import annotations

import sqlite3
from pathlib import Path

from tests.conftest import create_and_login


class TestUS3InvitationsAndMatchmaking:
    """US-3: Invitations & Random Matchmaking."""

    def test_ac3_1_create_invitation_returns_pending_invitation(self, app):
        c1, _ = create_and_login(app, "inv_alice", "inv_alice@example.com")
        create_and_login(app, "inv_bob", "inv_bob@example.com")

        res = c1.post(
            "/wf/invite/new/",
            json={"invitee": "inv_bob", "ruleset": 5, "board_type": "normal"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        inv = body["content"]["invitation"]
        assert isinstance(inv["id"], int)
        assert inv["inviter"] == "inv_alice"
        assert inv["invitee"] == "inv_bob"
        assert inv["ruleset"] == 5
        assert inv["board_type"] == "normal"
        assert isinstance(inv["created"], (int, float))

    def test_ac3_2_accept_invitation_validates_invitee_and_creates_104_tile_game(
        self, app, db_path: Path
    ):
        c1, _ = create_and_login(app, "acc_alice", "acc_alice@example.com")
        c2, _ = create_and_login(app, "acc_bob", "acc_bob@example.com")

        inv_id = c1.post(
            "/wf/invite/new/",
            json={"invitee": "acc_bob", "ruleset": 5, "board_type": "normal"},
        ).json()["content"]["invitation"]["id"]

        # Inviter cannot accept their own invite
        r_wrong = c1.post(f"/wf/invite/{inv_id}/accept/", json={})
        assert r_wrong.json()["status"] == "error"

        # Invitee accepts with optional deterministic seed
        r_acc = c2.post(f"/wf/invite/{inv_id}/accept/", json={"seed": 12345})
        assert r_acc.status_code == 200
        body = r_acc.json()
        assert body["status"] == "success"
        game_id = body["content"]["id"]
        assert isinstance(game_id, int)

        # Accepting again fails (invite is no longer pending)
        r_again = c2.post(f"/wf/invite/{inv_id}/accept/", json={})
        assert r_again.json()["status"] == "error"

        # Verify DB has 104 tiles total: 7 + 7 + 90 in bag
        import json

        conn = sqlite3.connect(str(db_path))
        row = conn.execute(
            "SELECT p1_rack_json, p2_rack_json, bag_json, board_id FROM games WHERE id = ?",
            (game_id,),
        ).fetchone()
        conn.close()
        assert row is not None
        p1_rack = json.loads(row[0])
        p2_rack = json.loads(row[1])
        bag = json.loads(row[2])
        assert len(p1_rack) == 7
        assert len(p2_rack) == 7
        assert len(bag) == 90
        assert len(p1_rack) + len(p2_rack) + len(bag) == 104
        assert row[3] == 0

    def test_ac3_3_reject_invitation_declines_pending_invite(self, app):
        c1, _ = create_and_login(app, "rej_alice", "rej_alice@example.com")
        c2, _ = create_and_login(app, "rej_bob", "rej_bob@example.com")

        inv_id = c1.post(
            "/wf/invite/new/",
            json={"invitee": "rej_bob", "ruleset": 5, "board_type": "normal"},
        ).json()["content"]["invitation"]["id"]

        r_rej = c2.post(f"/wf/invite/{inv_id}/reject/", json={})
        assert r_rej.status_code == 200
        assert r_rej.json() == {"status": "success", "content": {}}

        # Cannot accept after rejection
        r_acc = c2.post(f"/wf/invite/{inv_id}/accept/", json={})
        assert r_acc.json()["status"] == "error"

    def test_ac3_4_random_matchmaking_queues_then_pairs_matching_ruleset_and_board(
        self, app
    ):
        c1, _ = create_and_login(app, "rnd_p1", "rnd_p1@example.com")
        c2, _ = create_and_login(app, "rnd_p2", "rnd_p2@example.com")
        c3, _ = create_and_login(app, "rnd_p3", "rnd_p3@example.com")

        # First player enters queue -> waiting
        r1 = c1.post(
            "/wf/random_request/create/",
            json={"ruleset": 5, "board_type": "normal"},
        )
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["status"] == "success"
        req1 = b1["content"]["request"]
        assert isinstance(req1["id"], int)
        assert req1["ruleset"] == 5
        assert req1["board_type"] == "normal"
        assert req1["status"] == "waiting"
        assert req1.get("game_id") is None

        # Second player with different board_type -> does NOT match p1
        r2 = c2.post(
            "/wf/random_request/create/",
            json={"ruleset": 5, "board_type": "random"},
        )
        assert r2.json()["status"] == "success"
        assert r2.json()["content"]["request"]["status"] == "waiting"

        # Third player with matching ruleset=5, board_type="normal" -> pairs immediately with p1
        r3 = c3.post(
            "/wf/random_request/create/",
            json={"ruleset": 5, "board_type": "normal"},
        )
        assert r3.status_code == 200
        b3 = r3.json()
        assert b3["status"] == "success"
        req3 = b3["content"]["request"]
        assert req3["status"] == "matched"
        assert isinstance(req3["game_id"], int)
