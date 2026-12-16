from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import wf_hash_password


class TestUS1AuthAndAccounts:
    """US-1: User Accounts, Session Auth & Login Endpoints."""

    def test_ac1_1_user_create_provisions_account_and_hashes_password_at_rest(
        self, client: TestClient, db_path: Path
    ):
        pw_hash = wf_hash_password("hunter2")
        res = client.post(
            "/wf/user/create/",
            json={
                "username": "alice",
                "email": "alice@example.com",
                "password": pw_hash,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        content = body["content"]
        assert isinstance(content["id"], int)
        assert content["username"] == "alice"
        assert content["email"] == "alice@example.com"

        # Verify password is salted/hashed at rest (not stored as raw client SHA1)
        conn = sqlite3.connect(str(db_path))
        row = conn.execute(
            "SELECT password_hash, password_salt FROM users WHERE username = ?",
            ("alice",),
        ).fetchone()
        conn.close()
        assert row is not None
        stored_hash, stored_salt = row
        assert stored_salt and len(stored_salt) >= 16
        assert stored_hash != pw_hash
        assert stored_hash != "hunter2"

    def test_ac1_1_duplicate_username_or_email_returns_error_envelope(
        self, client: TestClient
    ):
        pw_hash = wf_hash_password("pass1")
        r1 = client.post(
            "/wf/user/create/",
            json={"username": "bob", "email": "bob@example.com", "password": pw_hash},
        )
        assert r1.json()["status"] == "success"

        r_dup_user = client.post(
            "/wf/user/create/",
            json={"username": "bob", "email": "bob2@example.com", "password": pw_hash},
        )
        assert r_dup_user.json()["status"] == "error"
        assert "type" in r_dup_user.json()["content"]
        assert "message" in r_dup_user.json()["content"]

        r_dup_email = client.post(
            "/wf/user/create/",
            json={"username": "bob2", "email": "bob@example.com", "password": pw_hash},
        )
        assert r_dup_email.json()["status"] == "error"

    def test_ac1_2_login_by_username_email_and_id_sets_sessionid_cookie(
        self, app
    ):
        pw_hash = wf_hash_password("s3cr3t")
        with TestClient(app) as c:
            created = c.post(
                "/wf/user/create/",
                json={
                    "username": "carol",
                    "email": "carol@example.com",
                    "password": pw_hash,
                },
            ).json()["content"]
            uid = created["id"]

        # 1. Login by username
        with TestClient(app) as c1:
            r1 = c1.post(
                "/wf/user/login/",
                json={"username": "carol", "password": pw_hash},
            )
            assert r1.status_code == 200
            b1 = r1.json()
            assert b1 == {
                "status": "success",
                "content": {"id": uid, "username": "carol", "email": "carol@example.com"},
            }
            set_cookie = r1.headers.get("set-cookie", "")
            assert "sessionid=" in set_cookie
            assert "Path=/" in set_cookie
            assert "HttpOnly" in set_cookie

        # 2. Login by email
        with TestClient(app) as c2:
            r2 = c2.post(
                "/wf/user/login/email/",
                json={"email": "carol@example.com", "password": pw_hash},
            )
            assert r2.status_code == 200
            assert r2.json()["status"] == "success"
            assert r2.json()["content"]["id"] == uid
            assert "sessionid=" in r2.headers.get("set-cookie", "")

        # 3. Login by id
        with TestClient(app) as c3:
            r3 = c3.post(
                "/wf/user/login/id/",
                json={"id": uid, "password": pw_hash},
            )
            assert r3.status_code == 200
            assert r3.json()["status"] == "success"
            assert r3.json()["content"]["username"] == "carol"
            assert "sessionid=" in r3.headers.get("set-cookie", "")

    def test_ac1_3_invalid_credentials_return_error_without_cookie(
        self, client: TestClient
    ):
        pw_hash = wf_hash_password("rightpass")
        client.post(
            "/wf/user/create/",
            json={"username": "dave", "email": "dave@example.com", "password": pw_hash},
        )

        wrong_hash = wf_hash_password("wrongpass")
        for url, payload in [
            ("/wf/user/login/", {"username": "dave", "password": wrong_hash}),
            ("/wf/user/login/email/", {"email": "dave@example.com", "password": wrong_hash}),
            ("/wf/user/login/id/", {"id": 999999, "password": pw_hash}),
        ]:
            res = client.post(url, json=payload)
            body = res.json()
            assert body["status"] == "error"
            assert "type" in body["content"]
            assert "message" in body["content"]
            assert "sessionid=" not in res.headers.get("set-cookie", "")

    def test_ac1_3_unauthenticated_protected_endpoint_rejected(
        self, client: TestClient
    ):
        res = client.post("/wf/user/status/", json={})
        assert res.status_code == 401 or res.json().get("status") == "error"
        body = res.json()
        assert body["status"] == "error"
        assert "type" in body["content"]
        assert "message" in body["content"]
