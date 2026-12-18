"""Password and session token helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from study_app.config import Settings


def hash_password(password: str, *, settings: Settings) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=(settings.password_salt + salt).encode("utf-8"),
        n=2**14,
        r=8,
        p=1,
    )
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str, *, settings: Settings) -> bool:
    try:
        salt, expected = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=(settings.password_salt + salt).encode("utf-8"),
        n=2**14,
        r=8,
        p=1,
    ).hex()
    return hmac.compare_digest(digest, expected)


def generate_session_token() -> str:
    return secrets.token_urlsafe(48)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_password_reset_token() -> str:
    return secrets.token_urlsafe(48)


def hash_password_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_temporary_password() -> str:
    return secrets.token_urlsafe(12)
