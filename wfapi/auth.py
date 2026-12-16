from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Tuple

_PBKDF2_ITERATIONS = 100_000


def hash_password_at_rest(client_password_hash: str) -> Tuple[str, str]:
    """Salt and hash the client-supplied SHA1 hex digest for storage at rest.

    Returns (salt_hex, derived_hash_hex).
    """
    salt_hex = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        client_password_hash.encode("utf-8"),
        bytes.fromhex(salt_hex),
        _PBKDF2_ITERATIONS,
    ).hex()
    return salt_hex, derived


def verify_password(
    client_password_hash: str,
    stored_salt_hex: str,
    stored_hash_hex: str,
) -> bool:
    """Verify a client-supplied password hash using constant-time comparison."""
    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        client_password_hash.encode("utf-8"),
        bytes.fromhex(stored_salt_hex),
        _PBKDF2_ITERATIONS,
    ).hex()
    return hmac.compare_digest(candidate, stored_hash_hex)


def generate_session_token() -> str:
    """Generate a cryptographically secure sessionid token."""
    return secrets.token_urlsafe(32)
