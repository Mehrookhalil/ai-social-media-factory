"""Password hashing, JWT sessions and at-rest encryption for secrets."""
from __future__ import annotations

import datetime as dt
import uuid

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings


class ConfigError(RuntimeError):
    pass


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def _secret_key() -> str:
    key = get_settings().secret_key
    if len(key) < 32:
        raise ConfigError("SECRET_KEY is missing or shorter than 32 characters. Run scripts/generate_env.py.")
    return key


def create_access_token(user_id: uuid.UUID, org_id: uuid.UUID) -> str:
    s = get_settings()
    now = dt.datetime.now(dt.UTC)
    payload = {
        "sub": str(user_id),
        "org": str(org_id),
        "iat": now,
        "exp": now + dt.timedelta(minutes=s.access_token_minutes),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, _secret_key(), algorithm="HS256")


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, _secret_key(), algorithms=["HS256"], options={"require": ["exp", "sub", "org"]})


def _fernet() -> Fernet:
    key = get_settings().token_encryption_key
    if not key:
        raise ConfigError("TOKEN_ENCRYPTION_KEY is missing. Run scripts/generate_env.py.")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise ConfigError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from exc


def encrypt_secret(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise ConfigError("Could not decrypt a stored secret: TOKEN_ENCRYPTION_KEY changed?") from exc


def mask(value: str | None) -> str | None:
    if not value:
        return None
    return value[:3] + "…" + value[-3:] if len(value) > 8 else "••••"
