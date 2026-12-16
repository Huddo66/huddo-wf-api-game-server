from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from tests.conftest import create_and_login
from wordfeud_ai.rules import LETTER_VALUES


class TestUS5GameplayActions:
    """US-5: Gameplay Actions — Move, Swap, Pass & Resign."""

    def _start_game(self, app, u1="p_a", u2="p_b", seed=101):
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

    def _set_racks_and_bag(
        self,
        db_path: Path,
        game_id: int,
        p1_rack: list[str],
        p2_rack: list[str],
        bag: list[str],
    ) -> None:
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "UPDATE games SET p1_rack_json = ?, p2_rack_json = ?, bag_json = ? WHERE id = ?",
            (json.dumps(p1_rack), json.dumps(p2_rack), json.dumps(bag), game_id),
        )
        conn.commit()
        conn.close()

    def test_ac5_1_valid_first_move_with_wildcard_scores_and_draws(
        self, app, db_path: Path
    ):
        c1, c2, _, _, game_id = self._start_game(app, "mv_a", "mv_b")
        # Give p1 rack with blank '*': ['C', 'A', '*', 'E', 'R', 'S', 'D']
        self._set_racks_and_bag(
            db_path,
            game_id,
            ["C", "A", "*", "E", "R", "S", "D"],
            ["O", "N", "E", "I", "L", "M", "P"],
            ["Z", "Y", "X", "W", "V", "U", "T", "S", "R", "Q"],
        )

        # Play CAT horizontally starting at (x=6, y=7) -> (6,7)=C, (7,7)=A, (8,7)=T(blank)
        # Note: (6,7), (7,7), (8,7) are all plain squares on standard Wordfeud board.
        # C=4, A=1, T(blank)=0 => 5 points!
        res = c1.post(
            f"/wf/game/{game_id}/move/",
            json={
                "move": [
                    [6, 7, "C", False],
                    [7, 7, "A", False],
                    [8, 7, "T", True],
                ],
                "ruleset": 5,
                "words": ["CAT"],
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        content = body["content"]
        assert content["main_word"] == "CAT"
        assert content["points"] == 5
        assert len(content["new_tiles"]) == 3

        # Game state updated: turn advanced to player 1, bag reduced by 3, board has 3 tiles
        g1 = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g1["current_player"] == 1
        assert g1["move_count"] == 1
        assert g1["bag_count"] == 7
        assert g1["players"][0]["score"] == 5
        assert len(g1["players"][0]["rack"]) == 7
        assert len(g1["tiles"]) == 3
        assert g1["last_move"]["move_type"] == "move"
        assert g1["last_move"]["main_word"] == "CAT"
        assert g1["last_move"]["points"] == 5

        # Packed move recorded in game_log with '*T' for blank
        detail = c1.get("/wf/user/games/detail/?known_boards&game_format=log").json()
        log = detail["content"]["games"][0]["game_log"]
        assert log[-1]["type"] == "packed_move"
        assert log[-1]["player"] == 0
        assert log[-1]["x"] == 6
        assert log[-1]["y"] == 7
        assert log[-1]["horizontal"] is True
        assert log[-1]["tiles"] == ["C", "A", "*T"]

    def test_ac5_1_seven_tile_bingo_adds_40_bonus(self, app, db_path: Path):
        c1, _, _, _, game_id = self._start_game(app, "bg_a", "bg_b")
        # 7-letter SOWPODS word: RETINAS placed horizontally at y=7, x=4..10
        # On standard Wordfeud board row 7: (7,3)=DW, (7,11)=DW; (7,4..10) are all plain!
        # R=1, E=1, T=1, I=1, N=1, A=1, S=1 => 7 + 40 bingo = 47
        self._set_racks_and_bag(
            db_path,
            game_id,
            ["R", "E", "T", "I", "N", "A", "S"],
            ["O", "O", "O", "O", "O", "O", "O"],
            ["A"] * 10,
        )
        move = [[4 + i, 7, ch, False] for i, ch in enumerate("RETINAS")]
        res = c1.post(
            f"/wf/game/{game_id}/move/",
            json={"move": move, "ruleset": 5, "words": ["RETINAS"]},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        assert body["content"]["main_word"] == "RETINAS"
        assert body["content"]["points"] == 47

    def test_ac5_1_rack_out_endgame_applies_2x_opponent_rack_swing(
        self, app, db_path: Path
    ):
        c1, _, _, _, game_id = self._start_game(app, "ro_a", "ro_b")
        # Empty bag, p1 has 2 tiles ['A', 'T'], p2 has ['Q', 'Z'] (10 + 10 = 20)
        self._set_racks_and_bag(db_path, game_id, ["A", "T"], ["Q", "Z"], [])
        res = c1.post(
            f"/wf/game/{game_id}/move/",
            json={
                "move": [[7, 7, "A", False], [8, 7, "T", False]],
                "ruleset": 5,
                "words": ["AT"],
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        assert body["content"]["points"] == 2
        assert body["content"]["new_tiles"] == []

        g = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g["is_running"] is False
        assert g["end_game"] == 1
        # p1: 2 + 20 = 22; p2: 0 - 20 = -20 (margin swing of +40 = 2x opp rack)
        assert g["players"][0]["score"] == 22
        assert g["players"][1]["score"] == -20

    def test_ac5_2_swap_tiles_requires_bag_ge_7_and_returns_new_tiles(
        self, app, db_path: Path
    ):
        c1, _, _, _, game_id = self._start_game(app, "sw_a", "sw_b")
        self._set_racks_and_bag(
            db_path,
            game_id,
            ["A", "B", "C", "D", "E", "F", "G"],
            ["H", "I", "J", "K", "L", "M", "N"],
            ["O", "P", "Q", "R", "S", "T", "U"],
        )

        res = c1.post(
            f"/wf/game/{game_id}/swap/",
            json={"tiles": ["A", "B", "C"]},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        assert isinstance(body["content"]["updated"], (int, float))
        assert len(body["content"]["new_tiles"]) == 3

        g = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g["current_player"] == 1
        assert g["bag_count"] == 7
        assert len(g["players"][0]["rack"]) == 7
        assert g["last_move"]["move_type"] == "swap"
        assert g["last_move"]["tile_count"] == 3

    def test_ac5_3_three_consecutive_passes_end_game_and_deduct_racks(
        self, app, db_path: Path
    ):
        c1, c2, _, _, game_id = self._start_game(app, "ps_a", "ps_b")
        # p1 rack value: A(1) + D(2) = 3; p2 rack value: Q(10) + B(4) = 14
        self._set_racks_and_bag(db_path, game_id, ["A", "D"], ["Q", "B"], ["E"] * 10)

        r1 = c1.post(f"/wf/game/{game_id}/pass/", json={})
        assert r1.json() == {"status": "success", "content": {}}
        r2 = c2.post(f"/wf/game/{game_id}/pass/", json={})
        assert r2.json() == {"status": "success", "content": {}}
        r3 = c1.post(f"/wf/game/{game_id}/pass/", json={})
        assert r3.json() == {"status": "success", "content": {}}

        g = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g["is_running"] is False
        assert g["end_game"] == 1
        assert g["pass_count"] == 3
        assert g["players"][0]["score"] == -3
        assert g["players"][1]["score"] == -14

    def test_ac5_4_resign_ends_game_with_end_game_2_and_opponent_winner(
        self, app, db_path: Path
    ):
        c1, c2, p1, p2, game_id = self._start_game(app, "rs_a", "rs_b")
        res = c1.post(f"/wf/game/{game_id}/resign/", json={})
        assert res.status_code == 200
        assert res.json() == {"status": "success", "content": {}}

        g = c2.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert g["is_running"] is False
        assert g["end_game"] == 2

        conn = sqlite3.connect(str(db_path))
        winner_id = conn.execute(
            "SELECT winner_id FROM games WHERE id = ?", (game_id,)
        ).fetchone()[0]
        conn.close()
        assert winner_id == p2["id"]

    def test_ac5_5_illegal_actions_return_error_without_mutating_state(
        self, app, db_path: Path
    ):
        c1, c2, _, _, game_id = self._start_game(app, "er_a", "er_b")
        self._set_racks_and_bag(
            db_path,
            game_id,
            ["C", "A", "T", "Z", "Z", "Q", "X"],
            ["O", "N", "E", "I", "L", "M", "P"],
            ["A", "E", "I", "O", "U", "R"],  # Only 6 tiles in bag (< 7)
        )

        before = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]

        # 1. Out-of-turn play by p2
        r_oot = c2.post(
            f"/wf/game/{game_id}/move/",
            json={"move": [[7, 7, "O", False], [8, 7, "N", False]], "ruleset": 5, "words": ["ON"]},
        )
        assert r_oot.json()["status"] == "error"

        # 2. First move missing center (7, 7)
        r_center = c1.post(
            f"/wf/game/{game_id}/move/",
            json={"move": [[0, 0, "C", False], [1, 0, "A", False], [2, 0, "T", False]], "ruleset": 5, "words": ["CAT"]},
        )
        assert r_center.json()["status"] == "error"

        # 3. Illegal SOWPODS word
        r_word = c1.post(
            f"/wf/game/{game_id}/move/",
            json={"move": [[7, 7, "Z", False], [8, 7, "Z", False], [9, 7, "Q", False]], "ruleset": 5, "words": ["ZZQ"]},
        )
        assert r_word.json()["status"] == "error"

        # 4. Tile not on rack
        r_rack = c1.post(
            f"/wf/game/{game_id}/move/",
            json={"move": [[7, 7, "D", False], [8, 7, "O", False], [9, 7, "G", False]], "ruleset": 5, "words": ["DOG"]},
        )
        assert r_rack.json()["status"] == "error"

        # 5. Swap with < 7 tiles in bag
        r_swap = c1.post(f"/wf/game/{game_id}/swap/", json={"tiles": ["Z"]})
        assert r_swap.json()["status"] == "error"

        # Verify zero state mutation after all 5 illegal actions
        after = c1.post(f"/wf/game/{game_id}/", json={}).json()["content"]["game"]
        assert after["move_count"] == before["move_count"] == 0
        assert after["current_player"] == before["current_player"] == 0
        assert after["tiles"] == before["tiles"] == []
        assert after["players"][0]["rack"] == before["players"][0]["rack"]
        assert after["bag_count"] == before["bag_count"] == 6

        # 6. Actions on finished game fail
        c1.post(f"/wf/game/{game_id}/resign/", json={})
        assert c1.post(f"/wf/game/{game_id}/pass/", json={}).json()["status"] == "error"
        assert c2.post(f"/wf/game/{game_id}/resign/", json={}).json()["status"] == "error"
        assert (
            c2.post(
                f"/wf/game/{game_id}/move/",
                json={"move": [[7, 7, "O", False], [8, 7, "N", False]], "ruleset": 5, "words": ["ON"]},
            ).json()["status"]
            == "error"
        )
