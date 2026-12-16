from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from wordfeud_ai.gaddag import GADDAG


SALT_SUFFIX = "JarJarBinks9"


def wf_hash_password(plain: str) -> str:
    """Client-side Wordfeud password pre-hash: SHA1(password + 'JarJarBinks9') hex."""
    return hashlib.sha1((plain + SALT_SUFFIX).encode("utf-8")).hexdigest()


@pytest.fixture(scope="session")
def sowpods_gaddag() -> GADDAG:
    """Load the authoritative SOWPODS GADDAG once per test session."""
    return GADDAG.load(Path("data/gaddag_sowpods.pkl"))


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "wfapi_test.sqlite3"


@pytest.fixture()
def app(db_path: Path, sowpods_gaddag: GADDAG):
    from wfapi.app import create_app

    return create_app(db_path=str(db_path), gaddag=sowpods_gaddag)


@pytest.fixture()
def client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def create_and_login(
    app,
    username: str,
    email: str,
    password: str = "secret123",
) -> tuple[TestClient, dict]:
    """Helper to provision a user and return an authenticated TestClient + user content."""
    client = TestClient(app)
    pw_hash = wf_hash_password(password)
    r_create = client.post(
        "/wf/user/create/",
        json={"username": username, "email": email, "password": pw_hash},
    )
    assert r_create.status_code == 200, r_create.text
    r_login = client.post(
        "/wf/user/login/",
        json={"username": username, "password": pw_hash},
    )
    assert r_login.status_code == 200, r_login.text
    body = r_login.json()
    assert body["status"] == "success", body
    return client, body["content"]
