# Wordfeud API (WFAPI) Game Server

A Python FastAPI game server mounted under `/wf/` implementing the Wordfeud API protocol (`wordfeud-api.js`) backed by the authoritative Wordfeud International English (SOWPODS) rules engine in `wordfeud_ai/` and SQLite persistence.

## Run & Operate

- `uvicorn wfapi.app:app --host 0.0.0.0 --port 8000` — run the WFAPI server (configured as the `WFAPI Server` workflow)
- `pytest -v` — run the full TDD test suite covering US-1 through US-7 (28 tests)
- `GET /wf/health` — confirms server and 267,751-word SOWPODS GADDAG are loaded
- Optional env: `WFAPI_DB_PATH` — path to SQLite database (defaults to `data/wfapi.sqlite3`)

## Stack

- Python 3.13, FastAPI, Uvicorn, Pydantic, pytest, httpx, numpy
- Authoritative rules engine: `wordfeud_ai/` (`rules.py`, `board.py`, `gaddag.py`, `move_generator.py`, `simulator.py`, `wordfeud_export.py`) + `data/gaddag_sowpods.pkl`
- Persistence: SQLite (WAL mode) in `wfapi/db.py`

## Where things live

- `wfapi/app.py` — FastAPI app factory (`create_app`) and all `/wf/` routes
- `wfapi/auth.py` — PBKDF2-HMAC-SHA256 salting/hashing at rest with constant-time verification and session token generation
- `wfapi/db.py` — SQLite schema and queries (users, sessions, invitations, random_requests, games, chat_messages)
- `wfapi/engine.py` — Wordfeud board/ruleset metadata, 104-tile initialization, move/swap/pass/resign execution, and `wordfeud_export.py`-compatible serializers
- `tests/` — Strict TDD test suite organized by user story (`test_us1_auth.py` through `test_us7_e2e_persistence.py`)
