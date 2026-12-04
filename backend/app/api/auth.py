from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from ..core.config import get_settings
from ..core.security import create_access_token, hash_password, verify_password
from ..db.models import Membership, Organization, User
from ..db.session import system_session
from ..services.common import audit
from ..services.bootstrap import bootstrap_org
from .deps import COOKIE_NAME, Ctx, RateLimiter, get_ctx

router = APIRouter(prefix="/auth", tags=["auth"])
login_limiter = RateLimiter(limit=8, window_sec=60)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    full_name: str = Field(default="", max_length=120)
    organization: str = Field(default="My Factory", min_length=1, max_length=120)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


def _set_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(COOKIE_NAME, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                    max_age=s.access_token_minutes * 60, path="/")


@router.get("/status")
def auth_status():
    """Tells the login page whether this is a first-run install (no users yet)."""
    with system_session() as s:
        users = s.scalar(select(func.count()).select_from(User))
    return {"first_run": users == 0, "registration_open": users == 0 or get_settings().allow_registration}


@router.post("/register")
def register(body: RegisterIn, request: Request, response: Response):
    with system_session() as s:
        users = s.scalar(select(func.count()).select_from(User))
        if users > 0 and not get_settings().allow_registration:
            raise HTTPException(403, "Registration is closed. Ask an administrator.")
        if s.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
            raise HTTPException(409, "An account with this email already exists")
        org = Organization(name=body.organization)
        user = User(email=body.email.lower(), password_hash=hash_password(body.password), full_name=body.full_name)
        s.add_all([org, user])
        s.flush()
        s.add(Membership(org_id=org.id, user_id=user.id, role="owner"))
        bootstrap_org(s, org)
        audit(s, org.id, "auth.register", user_id=user.id, entity="user", entity_id=user.id,
              ip=request.client.host if request.client else None)
        token = create_access_token(user.id, org.id)
    _set_cookie(response, token)
    return {"ok": True, "user_id": str(user.id), "org_id": str(org.id)}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    ip = request.client.host if request.client else "unknown"
    login_limiter.check(f"{ip}:{body.email.lower()}")
    with system_session() as s:
        user = s.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
        if not user or not user.is_active or not verify_password(body.password, user.password_hash):
            audit(s, None, "auth.login_failed", detail={"email": body.email.lower()}, ip=ip)
            raise HTTPException(401, "Incorrect email or password")
        membership = s.scalar(select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at))
        if not membership:
            raise HTTPException(403, "This user does not belong to any organization")
        user.last_login_at = dt.datetime.now(dt.UTC)
        audit(s, membership.org_id, "auth.login", user_id=user.id, ip=ip)
        token = create_access_token(user.id, membership.org_id)
    _set_cookie(response, token)
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)):
    user = ctx.db.get(User, ctx.user_id)
    org = ctx.db.get(Organization, ctx.org_id)
    return {"id": str(user.id), "email": user.email, "full_name": user.full_name, "role": ctx.role,
            "organization": {"id": str(org.id), "name": org.name, "timezone": org.timezone,
                             "automation_paused": org.automation_paused}}


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/password")
def change_password(body: PasswordIn, ctx: Ctx = Depends(get_ctx)):
    user = ctx.db.get(User, ctx.user_id)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    audit(ctx.db, ctx.org_id, "auth.password_changed", user_id=ctx.user_id)
    return {"ok": True}
