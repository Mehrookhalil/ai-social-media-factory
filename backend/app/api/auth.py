"""Sign-up with email verification (6-digit code or link), sign-in, password reset and email settings.

Anti-enumeration: sign-up, resend and forgot-password answer the same way whether or not an account
exists, and emails go out in a background task so response times do not reveal it either.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import func, select

from ..core.config import get_settings
from ..core.security import create_access_token, encrypt_secret, hash_password, mask, verify_password
from ..db.models import Membership, Organization, SystemSetting, User
from ..db.session import system_session
from ..services import email as mail
from ..services import email_tokens as tokens
from ..services.bootstrap import bootstrap_org
from ..services.common import audit
from .deps import COOKIE_NAME, Ctx, RateLimiter, get_ctx

router = APIRouter(prefix="/auth", tags=["auth"])
login_limiter = RateLimiter(limit=8, window_sec=60)
signup_limiter = RateLimiter(limit=10, window_sec=600)
code_limiter = RateLimiter(limit=10, window_sec=600)
email_limiter = RateLimiter(limit=5, window_sec=600)

BAD_CODE = "That code is incorrect or has expired. Check your latest email, or ask for a new code."
BAD_LINK = "This link is invalid, already used or expired. Ask for a new one."
NO_EMAIL = ("Sign-up is paused because email sending is not connected yet (it is needed for the 6-digit code). "
            "Administrator: sign in and open API Configuration > Email.")
NAME_RE = re.compile(r"^[^\x00-\x1f<>]{1,60}$")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _set_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(COOKIE_NAME, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                    max_age=s.access_token_minutes * 60, path="/")


def _web_link(path: str, **params: str) -> str:
    return f"{get_settings().public_web_url.rstrip('/')}{path}" + (f"?{urlencode(params)}" if params else "")


def _find_user(s, email: str) -> User | None:
    return s.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))


def _first_membership(s, user: User) -> Membership | None:
    return s.scalar(select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at))


def _queue_verification(bg: BackgroundTasks, s, user: User) -> None:
    code, link = tokens.issue(s, user.id, tokens.VERIFY)
    subject, text, body = mail.verification_email(user.first_name or "", code, _web_link("/verify-email", token=link),
                                                  get_settings().email_code_minutes)
    bg.add_task(mail.send_quietly, user.email, subject, text, body)


def _queue_reset(bg: BackgroundTasks, s, user: User) -> None:
    code, link = tokens.issue(s, user.id, tokens.RESET)
    subject, text, body = mail.reset_email(user.first_name or "", code,
                                           _web_link("/reset-password", token=link, email=user.email),
                                           get_settings().email_code_minutes)
    bg.add_task(mail.send_quietly, user.email, subject, text, body)


# ------------------------------------------------------------------------------------------ status
@router.get("/status")
def auth_status():
    """Tells the sign-in / sign-up pages what this install allows."""
    with system_session() as s:
        users = s.scalar(select(func.count()).select_from(User))
        ready = mail.email_ready(s)
    settings = get_settings()
    return {"first_run": users == 0, "registration_open": users == 0 or settings.allow_registration,
            "email_ready": ready, "verification_required": settings.require_email_verification,
            "code_minutes": settings.email_code_minutes}


# ------------------------------------------------------------------------------------------ sign-up
class RegisterIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    account_type: Literal["individual", "company"] = "individual"
    company_name: str = Field(default="", max_length=120)
    country: str = Field(min_length=2, max_length=2)
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)

    @field_validator("first_name", "last_name", "company_name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if v and not NAME_RE.match(v):
            raise ValueError("contains characters that are not allowed")
        return v

    @field_validator("country")
    @classmethod
    def _country(cls, v: str) -> str:
        v = v.strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", v):
            raise ValueError("choose a country from the list")
        return v

    @model_validator(mode="after")
    def _company(self):
        if self.account_type == "company" and not self.company_name:
            raise ValueError("Company name is required for a company account")
        if self.account_type == "individual":
            self.company_name = ""
        if self.password.strip().lower() == str(self.email).lower():
            raise ValueError("Password must not be your email address")
        return self


def _apply_profile(user: User, body: RegisterIn) -> None:
    user.first_name, user.last_name = body.first_name, body.last_name
    user.full_name = f"{body.first_name} {body.last_name}"
    user.account_type, user.company_name, user.country = body.account_type, body.company_name or None, body.country


@router.post("/register")
def register(body: RegisterIn, request: Request, response: Response, bg: BackgroundTasks):
    ip = _ip(request)
    signup_limiter.check(f"signup:{ip}")
    settings = get_settings()
    email = str(body.email).lower()
    with system_session() as s:
        first_run = s.scalar(select(func.count()).select_from(User)) == 0
        if not first_run and not settings.allow_registration:
            raise HTTPException(403, "Sign-up is closed on this installation. Ask the administrator for an account.")
        ready = mail.email_ready(s)
        # Everyone verifies, the first (administrator) account too: on a fresh install the sign-up page first
        # asks for the Gmail sender (see /auth/setup-email). REQUIRE_EMAIL_VERIFICATION=false is the offline escape.
        needs_verify = settings.require_email_verification
        if needs_verify and not ready:
            raise HTTPException(503, NO_EMAIL if not first_run else
                                "Connect the Gmail account that sends verification codes first.")

        existing = _find_user(s, email)
        if existing:
            if not needs_verify:
                raise HTTPException(409, "An account with this email already exists. Sign in instead.")
            if existing.email_verified_at:
                subject, text, html_body = mail.already_registered_email(
                    existing.first_name or "", _web_link("/login"), _web_link("/forgot-password"))
                if not tokens.recently_issued(s, existing.id, tokens.VERIFY):
                    tokens.issue(s, existing.id, tokens.VERIFY)  # only to rate-limit these notices
                    tokens.invalidate(s, existing.id, tokens.VERIFY)
                    bg.add_task(mail.send_quietly, existing.email, subject, text, html_body)
            else:
                # Unverified sign-up repeated: latest details win, a fresh code goes to the inbox owner.
                _apply_profile(existing, body)
                existing.password_hash = hash_password(body.password)
                if not tokens.recently_issued(s, existing.id, tokens.VERIFY):
                    _queue_verification(bg, s, existing)
            return {"ok": True, "verification_required": True, "email": email}

        org_name = body.company_name if body.account_type == "company" else f"{body.first_name} {body.last_name}"
        org = Organization(name=org_name[:120])
        user = User(email=email, password_hash=hash_password(body.password), is_superadmin=first_run)
        _apply_profile(user, body)
        s.add_all([org, user])
        s.flush()
        s.add(Membership(org_id=org.id, user_id=user.id, role="owner"))
        bootstrap_org(s, org)
        audit(s, org.id, "auth.register", user_id=user.id, entity="user", entity_id=user.id, ip=ip,
              detail={"account_type": body.account_type, "country": body.country})
        if needs_verify:
            _queue_verification(bg, s, user)
            return {"ok": True, "verification_required": True, "email": email}
        token = create_access_token(user.id, org.id)
    _set_cookie(response, token)
    return {"ok": True, "verification_required": False, "email": email}


# ------------------------------------------------------------------------------------------ verify
class VerifyIn(BaseModel):
    email: EmailStr | None = None
    code: str | None = Field(default=None, max_length=12)
    token: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _one(self):
        if not self.token and not (self.email and self.code):
            raise ValueError("Enter the 6-digit code from the email")
        return self


@router.post("/verify-email")
def verify_email(body: VerifyIn, request: Request, response: Response):
    ip = _ip(request)
    code_limiter.check(f"verify:{ip}:{(body.email or '').lower()}")
    error = None
    with system_session() as s:
        user = None
        if body.token:
            uid = tokens.check_link(s, tokens.VERIFY, body.token)
            user = s.get(User, uid) if uid else None
            error = None if user else BAD_LINK
        else:
            user = _find_user(s, str(body.email))
            code = re.sub(r"\D", "", body.code or "")
            if not user or not tokens.check_code(s, user.id, tokens.VERIFY, code):
                error, user = BAD_CODE, None
        if user and user.email_verified_at is None:
            user.email_verified_at = _now()
        if user:
            tokens.invalidate(s, user.id, tokens.VERIFY)
            membership = _first_membership(s, user)
            if not user.is_active or not membership:
                raise HTTPException(403, "This account is disabled.")
            user.last_login_at = _now()
            audit(s, membership.org_id, "auth.email_verified", user_id=user.id, ip=ip)
            token = create_access_token(user.id, membership.org_id)
    if error:  # raised after the session commits, so failed attempts are counted
        raise HTTPException(400, error)
    _set_cookie(response, token)
    return {"ok": True}


class EmailIn(BaseModel):
    email: EmailStr


@router.post("/resend-verification")
def resend_verification(body: EmailIn, request: Request, bg: BackgroundTasks):
    email_limiter.check(f"resend:{_ip(request)}:{str(body.email).lower()}")
    with system_session() as s:
        if not mail.email_ready(s):
            raise HTTPException(503, NO_EMAIL)
        user = _find_user(s, str(body.email))
        if user and user.is_active and not user.email_verified_at and not tokens.recently_issued(s, user.id, tokens.VERIFY):
            _queue_verification(bg, s, user)
    return {"ok": True, "cooldown_seconds": tokens.RESEND_COOLDOWN_SEC}


# ------------------------------------------------------------------------------------------ sign-in
class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, bg: BackgroundTasks):
    ip = _ip(request)
    login_limiter.check(f"{ip}:{str(body.email).lower()}")
    with system_session() as s:
        user = _find_user(s, str(body.email))
        if not user or not user.is_active or not verify_password(body.password, user.password_hash):
            audit(s, None, "auth.login_failed", detail={"email": str(body.email).lower()}, ip=ip)
            raise HTTPException(401, "Incorrect email or password")
        if get_settings().require_email_verification and not user.email_verified_at:
            # Correct password, so revealing the state is safe. Send a fresh code to make the next step easy.
            if mail.email_ready(s) and not tokens.recently_issued(s, user.id, tokens.VERIFY):
                _queue_verification(bg, s, user)
            return JSONResponse({"detail": "Please confirm your email address first. We sent a 6-digit code "
                                           "to your inbox.", "code": "email_not_verified", "email": user.email},
                                status_code=403, background=bg)
        membership = _first_membership(s, user)
        if not membership:
            raise HTTPException(403, "This user does not belong to any organization")
        user.last_login_at = _now()
        audit(s, membership.org_id, "auth.login", user_id=user.id, ip=ip)
        token = create_access_token(user.id, membership.org_id)
    _set_cookie(response, token)
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


# ------------------------------------------------------------------------------------------ password reset
@router.post("/forgot-password")
def forgot_password(body: EmailIn, request: Request, bg: BackgroundTasks):
    email_limiter.check(f"forgot:{_ip(request)}:{str(body.email).lower()}")
    with system_session() as s:
        if not mail.email_ready(s):
            raise HTTPException(503, "Password reset by email is not available because outgoing email has not "
                                     "been set up. Please contact the administrator.")
        user = _find_user(s, str(body.email))
        if user and user.is_active and not tokens.recently_issued(s, user.id, tokens.RESET):
            _queue_reset(bg, s, user)
    return {"ok": True, "cooldown_seconds": tokens.RESEND_COOLDOWN_SEC}


class ResetIn(VerifyIn):
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request, response: Response):
    ip = _ip(request)
    code_limiter.check(f"reset:{ip}:{(body.email or '').lower()}")
    error = None
    with system_session() as s:
        user = None
        if body.token:
            uid = tokens.check_link(s, tokens.RESET, body.token)
            user = s.get(User, uid) if uid else None
            error = None if user else BAD_LINK
        else:
            user = _find_user(s, str(body.email))
            if not user or not tokens.check_code(s, user.id, tokens.RESET, re.sub(r"\D", "", body.code or "")):
                error, user = BAD_CODE, None
        if user:
            if body.new_password.strip().lower() == user.email.lower():
                raise HTTPException(422, "Password must not be your email address")
            user.password_hash = hash_password(body.new_password)
            user.password_changed_at = _now()
            user.email_verified_at = user.email_verified_at or _now()  # they proved they own the inbox
            tokens.invalidate(s, user.id)
            membership = _first_membership(s, user)
            if not user.is_active or not membership:
                raise HTTPException(403, "This account is disabled.")
            audit(s, membership.org_id, "auth.password_reset", user_id=user.id, ip=ip)
            token = create_access_token(user.id, membership.org_id)
    if error:
        raise HTTPException(400, error)
    _set_cookie(response, token)
    return {"ok": True}


# ------------------------------------------------------------------------------------------ signed-in user
@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)):
    user = ctx.db.get(User, ctx.user_id)
    org = ctx.db.get(Organization, ctx.org_id)
    return {"id": str(user.id), "email": user.email, "full_name": user.full_name, "role": ctx.role,
            "first_name": user.first_name, "last_name": user.last_name, "account_type": user.account_type,
            "company_name": user.company_name, "country": user.country, "is_superadmin": user.is_superadmin,
            "email_verified": bool(user.email_verified_at),
            "organization": {"id": str(org.id), "name": org.name, "timezone": org.timezone,
                             "automation_paused": org.automation_paused}}


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/password")
def change_password(body: PasswordIn, response: Response, ctx: Ctx = Depends(get_ctx)):
    user = ctx.db.get(User, ctx.user_id)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = _now()  # signs out other browsers; this one gets a fresh session below
    audit(ctx.db, ctx.org_id, "auth.password_changed", user_id=ctx.user_id)
    _set_cookie(response, create_access_token(ctx.user_id, ctx.org_id))
    return {"ok": True}


# ------------------------------------------------------------------------------------------ email settings
def superadmin(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    user = ctx.db.get(User, ctx.user_id)
    if not user or not user.is_superadmin:
        raise HTTPException(403, "Only the installation administrator can change email settings")
    return ctx


class SmtpIn(BaseModel):
    host: str = Field(default="smtp.gmail.com", max_length=200)
    port: int = Field(default=587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: EmailStr
    password: str | None = Field(default=None, max_length=200)
    from_email: EmailStr | None = None
    from_name: str = Field(default="AI Social Media Factory", max_length=80)


def _smtp_out(s) -> dict:
    row = s.get(SystemSetting, mail.SMTP_KEY)
    v = (row.value or {}) if row else {}
    cfg = mail.smtp_config(s)
    return {"host": v.get("host") or "smtp.gmail.com", "port": v.get("port") or 587,
            "security": v.get("security") or "starttls", "username": v.get("username") or "",
            "from_email": v.get("from_email") or "", "from_name": v.get("from_name") or get_settings().smtp_from_name,
            "has_password": bool(row and row.secret_enc), "active_source": cfg.source,
            "active_from": cfg.from_email if cfg.source != "none" else None,
            "env_username": mask(get_settings().smtp_username) if get_settings().smtp_username else None}


@router.get("/email-config")
def get_email_config(ctx: Ctx = Depends(superadmin)):
    with system_session() as s:
        return _smtp_out(s)


@router.put("/email-config")
def put_email_config(body: SmtpIn, ctx: Ctx = Depends(superadmin)):
    with system_session() as s:
        row = s.get(SystemSetting, mail.SMTP_KEY)
        if not row:
            row = SystemSetting(key=mail.SMTP_KEY, value={})
            s.add(row)
        row.value = {"host": body.host.strip(), "port": body.port, "security": body.security,
                     "username": str(body.username).lower(),
                     "from_email": str(body.from_email).lower() if body.from_email else "",
                     "from_name": " ".join(body.from_name.split()) or "AI Social Media Factory"}
        if body.password:
            row.secret_enc = encrypt_secret(body.password.replace(" ", "").strip())
        s.flush()
        audit(s, ctx.org_id, "email.config", user_id=ctx.user_id)
        return _smtp_out(s)


@router.delete("/email-config")
def delete_email_config(ctx: Ctx = Depends(superadmin)):
    with system_session() as s:
        row = s.get(SystemSetting, mail.SMTP_KEY)
        if row:
            s.delete(row)
        audit(s, ctx.org_id, "email.config_removed", user_id=ctx.user_id)
    return {"ok": True}


class TestIn(BaseModel):
    to: EmailStr | None = None


@router.post("/email-config/test")
def test_email_config(body: TestIn, ctx: Ctx = Depends(superadmin)):
    to = str(body.to) if body.to else ctx.db.get(User, ctx.user_id).email
    subject, text, html_body = mail.smtp_test_email()
    with system_session() as s:
        try:
            mail.send(s, to, subject, text, html_body)
        except mail.EmailError as exc:
            raise HTTPException(400, str(exc))
    return {"ok": True, "sent_to": to}


# ------------------------------------------------------------------------------------------ first-run email setup
@router.post("/setup-email")
def setup_email(body: SmtpIn, request: Request):
    """Fresh install only (no accounts yet): connect the Gmail sender so even the first account verifies its email.
    The settings are saved only after a test email to the sender address goes through."""
    signup_limiter.check(f"setup:{_ip(request)}")
    if not body.password:
        raise HTTPException(422, "Enter the 16-letter App Password from Google")
    with system_session() as s:
        if s.scalar(select(func.count()).select_from(User)) > 0:
            raise HTTPException(403, "Email settings can only be changed by the administrator in API Configuration")
        pwd = body.password.replace(" ", "").strip()
        cfg = mail.SmtpConfig(host=body.host.strip(), port=body.port, security=body.security,
                              username=str(body.username).lower(), password=pwd,
                              from_email=str(body.from_email or body.username).lower(),
                              from_name=" ".join(body.from_name.split()) or get_settings().smtp_from_name,
                              source="dashboard")
        subject, text, html_body = mail.smtp_test_email()
        try:
            mail.deliver(cfg, cfg.from_email, subject, text, html_body)
        except mail.EmailError as exc:
            raise HTTPException(400, str(exc))
        row = s.get(SystemSetting, mail.SMTP_KEY) or SystemSetting(key=mail.SMTP_KEY, value={})
        s.add(row)
        row.value = {"host": cfg.host, "port": cfg.port, "security": cfg.security, "username": cfg.username,
                     "from_email": str(body.from_email).lower() if body.from_email else "", "from_name": cfg.from_name}
        row.secret_enc = encrypt_secret(pwd)
        audit(s, None, "email.config_first_run", ip=_ip(request))
    return {"ok": True, "sender": cfg.from_email}
