from __future__ import annotations

from tests.conftest import create_and_login
from wordfeud_ai.rules import LETTER_VALUES
from wordfeud_ai.wordfeud_export import wordfeud_board_matrix


class TestUS2StaticMetadata:
    """US-2: Static Ruleset & Board Metadata."""

    def test_ac2_1_standard_board_0_matches_wordfeud_board_matrix(self, app):
        client, _ = create_and_login(app, "meta_p1", "meta_p1@example.com")
        res = client.post("/wf/board/0/", json={})
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        board = body["content"]["board"]
        assert len(board) == 15
        assert all(len(row) == 15 for row in board)
        assert board == wordfeud_board_matrix()
        # Center (7, 7) on standard Wordfeud board is 0 (plain start square)
        assert board[7][7] == 0

    def test_ac2_1_random_board_supported_and_deterministic_by_id(self, app):
        client, _ = create_and_login(app, "meta_p2", "meta_p2@example.com")
        r1 = client.post("/wf/board/42/", json={})
        r2 = client.post("/wf/board/42/", json={})
        assert r1.status_code == 200
        b1 = r1.json()
        b2 = r2.json()
        assert b1["status"] == "success"
        mat1 = b1["content"]["board"]
        mat2 = b2["content"]["board"]
        assert len(mat1) == 15 and all(len(row) == 15 for row in mat1)
        assert mat1 == mat2
        # Same bonus square multiset as standard board, center remains 0
        assert mat1[7][7] == 0
        std_counts = sorted(v for row in wordfeud_board_matrix() for v in row)
        rnd_counts = sorted(v for row in mat1 for v in row)
        assert rnd_counts == std_counts

    def test_ac2_2_tile_points_for_ruleset_5_international_english(self, app):
        client, _ = create_and_login(app, "meta_p3", "meta_p3@example.com")
        res = client.post("/wf/tile_points/5/", json={})
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        tile_points = body["content"]["tile_points"]
        expected = {k: v for k, v in LETTER_VALUES.items() if k != "?"}
        assert tile_points == expected
        assert tile_points["A"] == 1
        assert tile_points["Q"] == 10
        assert tile_points["Z"] == 10
        assert tile_points["B"] == 4

    def test_ac2_2_unsupported_ruleset_returns_error(self, app):
        client, _ = create_and_login(app, "meta_p4", "meta_p4@example.com")
        res = client.post("/wf/tile_points/999/", json={})
        body = res.json()
        assert body["status"] == "error"
        assert "type" in body["content"]
        assert "message" in body["content"]
