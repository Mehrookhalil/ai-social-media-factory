"""One-time 6-digit codes + link tokens for email verification and password reset.

Only hashes are stored. A token is single-use, expires (EMAIL_CODE_MINUTES), allows MAX_ATTEMPTS wrong
codes, and issuing a new one invalidates the previous ones for the same purpose.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import EmailToken

MAX_ATTEMPTS = 5
RESEND_COOLDOWN_SEC = 45
VERIFY, RESET = "verify_email", "reset_password"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _code_hash(user_id: uuid.UUID, purpose: str, code: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, f"{user_id}:{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


def _link_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def recently_issued(s: Session, user_id: uuid.UUID, purpose: str) -> bool:
    last = s.scalar(select(EmailToken.created_at).where(EmailToken.user_id == user_id, EmailToken.purpose == purpose)
                    .order_by(EmailToken.created_at.desc()).limit(1))
    return bool(last and (_now() - last).total_seconds() < RESEND_COOLDOWN_SEC)


def issue(s: Session, user_id: uuid.UUID, purpose: str) -> tuple[str, str]:
    """Create a fresh code + link token, revoking older unused ones. Returns (code, link_token)."""
    invalidate(s, user_id, purpose)
    code = f"{secrets.randbelow(1_000_000):06d}"
    link = secrets.token_urlsafe(32)
    s.add(EmailToken(user_id=user_id, purpose=purpose, code_hash=_code_hash(user_id, purpose, code),
                     link_hash=_link_hash(link),
                     expires_at=_now() + dt.timedelta(minutes=get_settings().email_code_minutes)))
    s.flush()
    return code, link


def invalidate(s: Session, user_id: uuid.UUID, purpose: str | None = None) -> None:
    q = update(EmailToken).where(EmailToken.user_id == user_id, EmailToken.consumed_at.is_(None))
    if purpose:
        q = q.where(EmailToken.purpose == purpose)
    s.execute(q.values(consumed_at=_now()))


def _active(s: Session, user_id: uuid.UUID, purpose: str) -> EmailToken | None:
    return s.scalar(select(EmailToken).where(EmailToken.user_id == user_id, EmailToken.purpose == purpose,
                                             EmailToken.consumed_at.is_(None), EmailToken.expires_at > _now())
                    .order_by(EmailToken.created_at.desc()).limit(1).with_for_update())


def check_code(s: Session, user_id: uuid.UUID, purpose: str, code: str) -> bool:
    """Validate (without consuming) a 6-digit code; counts a failed attempt."""
    tok = _active(s, user_id, purpose)
    if not tok or tok.attempts >= MAX_ATTEMPTS:
        return False
    if hmac.compare_digest(tok.code_hash, _code_hash(user_id, purpose, code.strip())):
        return True
    tok.attempts += 1
    return False


def check_link(s: Session, purpose: str, token: str) -> uuid.UUID | None:
    """Validate (without consuming) a link token; returns its user id."""
    tok = s.scalar(select(EmailToken).where(EmailToken.link_hash == _link_hash(token.strip()),
                                            EmailToken.purpose == purpose, EmailToken.consumed_at.is_(None),
                                            EmailToken.expires_at > _now()).with_for_update())
    return tok.user_id if tok else None
