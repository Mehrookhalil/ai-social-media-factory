"""Request context: authentication, tenant-scoped DB session and role checks."""
from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from ..db.session import tenant_session

COOKIE_NAME = "factory_session"
# Workspace roles, lowest to highest. "viewer" is the old name of "analyst".
ROLE_RANK = {"analyst": 0, "viewer": 0, "editor": 1, "publisher": 2, "admin": 3, "owner": 4}
ROLES = ("owner", "admin", "publisher", "editor", "analyst")


@dataclass
class Ctx:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str
    db: Session
    ip: str | None = None

    def require(self, role: str) -> None:
        if ROLE_RANK.get(self.role, -1) < ROLE_RANK[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role} role required")


def _token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def get_ctx(request: Request) -> Iterator[Ctx]:
    from ..core.security import decode_access_token
    from ..db.models import Membership, User

    token = _token_from_request(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    try:
        claims = decode_access_token(token)
        user_id, org_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["org"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired, please sign in again")
    with tenant_session(org_id, user_id) as db:
        membership = db.get(Membership, (org_id, user_id))
        user = db.get(User, user_id)
        if not membership or not user or not user.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not active")
        # Sessions issued before the last password change/reset are no longer valid.
        # So are sessions issued before "sign out everywhere".
        iat = int(claims.get("iat", 0))
        for cutoff in (user.password_changed_at, user.sessions_valid_after):
            if cutoff and iat < int(cutoff.timestamp()):
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired, please sign in again")
        yield Ctx(user_id=user_id, org_id=org_id, role=membership.role, db=db,
                  ip=request.client.host if request.client else None)


def editor(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    ctx.require("editor")
    return ctx


def publisher(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    """Approve, publish, schedule and manage connected social accounts."""
    ctx.require("publisher")
    return ctx


def admin(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    ctx.require("admin")
    return ctx


class RateLimiter:
    """Small in-process sliding-window limiter (good enough for a single local API process)."""

    def __init__(self, limit: int, window_sec: float):
        self.limit, self.window = limit, window_sec
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, wait a minute")
        q.append(now)
