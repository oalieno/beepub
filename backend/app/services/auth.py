import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

from app.config import settings

ALGORITHM = "HS256"


def _prehash(password: str) -> bytes:
    """SHA-256 prehash to avoid bcrypt's 72-byte limit."""
    return hashlib.sha256(password.encode()).hexdigest().encode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(_prehash(plain_password), hashed_password.encode())


def kosync_key(password: str) -> str:
    """What KOReader's sync client sends in place of the password."""
    return hashlib.md5(password.encode()).hexdigest()


def derive_kosync_key_hash(password: str) -> str:
    """Hash for users.kosync_key_hash, set wherever we see the plaintext.

    KOReader's sync client authenticates with md5(password) computed on the
    device — unverifiable against password_hash, so the md5 gets its own
    bcrypt. Lets KOReader users sync with their normal BeePub credentials.
    """
    return hash_password(kosync_key(password))


def create_access_token(data: dict[str, Any]) -> str:
    to_encode = data.copy()
    to_encode["type"] = "access"
    to_encode["exp"] = datetime.now(UTC) + timedelta(
        minutes=settings.access_token_expire_minutes
    )
    return jwt.encode(to_encode, settings.secret_key, algorithm=ALGORITHM)


# The refresh token itself is good for years: what ends a login is its
# row (services/sessions.py), not a date printed in the token.
REFRESH_TOKEN_DAYS = 3650


def create_refresh_token(data: dict[str, Any]) -> str:
    to_encode = data.copy()
    to_encode["type"] = "refresh"
    to_encode["exp"] = datetime.now(UTC) + timedelta(days=REFRESH_TOKEN_DAYS)
    return jwt.encode(to_encode, settings.secret_key, algorithm=ALGORITHM)


def issue_tokens(user_id, session_id) -> tuple[str, str]:
    """An access and a refresh token naming this user's login."""
    claims = {"sub": str(user_id), "sid": str(session_id)}
    return create_access_token(claims), create_refresh_token(claims)


def create_device_token(user_id) -> str:
    """Says that a device has signed in to this account, for the limit on
    guessing (services/login_throttle.py). It opens nothing, and does not
    run out: the device keeps it when it signs out."""
    claims = {"type": "device", "sub": str(user_id), "jti": uuid.uuid4().hex}
    return jwt.encode(claims, settings.secret_key, algorithm=ALGORITHM)


def device_named_by(token: str | None, user_id) -> str | None:
    """The device a device token names, if it is one for this account."""
    claims = decode_token(token) if token else None
    if claims is None or claims.get("type") != "device":
        return None
    return claims.get("jti") if claims.get("sub") == str(user_id) else None


def decode_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
