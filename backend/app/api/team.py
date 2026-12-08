"""Team members, invitations and personal account management.

* /api/team/...      members and invitations of the current workspace (tenant-scoped, RLS enforced)
* /api/account/...   the signed-in person's profile, workspaces, sign-out-everywhere and account deletion
* /api/invites/...   public: look at and accept an invitation link (works while public sign-up is closed)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import shutil
import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, select

from ..services import billing
from ..core.security import hash_password, verify_password, create_access_token
from ..db.models import Invitation, Membership, Organization, SocialAccount, User
from ..db.session import system_session
from ..services import email as mail
from ..services.common import audit, storage_root
from .auth import NAME_RE, COOKIE_NAME, _ip, _set_cookie, _web_link
from .deps import ROLE_RANK, Ctx, RateLimiter, admin, get_ctx

router = APIRouter(tags=["team"])

INVITE_DAYS = 7
invite_limiter = RateLimiter(limit=30, window_sec=3600)      # invitations sent per workspace
accept_limiter = RateLimiter(limit=20, window_sec=600)       # invite look-ups / accepts per IP
delete_limiter = RateLimiter(limit=5, window_sec=600)

Role = Literal["owner", "admin", "publisher", "editor", "analyst"]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _role(role: str) -> str:
    return "analyst" if role == "viewer" else role


def _clean_name(v: str) -> str:
    v = " ".join(v.split())
    if v and not NAME_RE.match(v):
        raise ValueError("contains characters that are not allowed")
    return v


# ============================================================================================ members
def _owners(db, org_id) -> int:
    return db.scalar(select(func.count()).select_from(Membership)
                     .where(Membership.org_id == org_id, Membership.role == "owner")) or 0


@router.get("/team/members")
def members(ctx: Ctx = Depends(get_ctx)):
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                          .where(Membership.org_id == ctx.org_id).order_by(Membership.created_at)).all()
    return [{"user_id": str(u.id), "email": u.email, "name": u.full_name or u.email, "role": _role(m.role),
             "joined_at": m.created_at.isoformat() if m.created_at else None, "is_you": u.id == ctx.user_id,
             "active": u.is_active} for m, u in rows]


class RoleIn(BaseModel):
    role: Role


def _check_can_grant(ctx: Ctx, role: str) -> None:
    if role == "owner" and ctx.role != "owner":
        raise HTTPException(403, "Only an owner can make someone an owner")
    if ROLE_RANK[role] > ROLE_RANK[ctx.role]:
        raise HTTPException(403, "You cannot give a role higher than your own")


@router.put("/team/members/{user_id}")
def change_role(user_id: uuid.UUID, body: RoleIn, ctx: Ctx = Depends(admin)):
    m = ctx.db.get(Membership, (ctx.org_id, user_id))
    if not m:
        raise HTTPException(404, "Member not found")
    _check_can_grant(ctx, body.role)
    if m.role == "owner" and ctx.role != "owner":
        raise HTTPException(403, "Only an owner can change another owner's role")
    if m.role == "owner" and body.role != "owner" and _owners(ctx.db, ctx.org_id) <= 1:
        raise HTTPException(409, "A workspace needs at least one owner. Make someone else owner first.")
    old, m.role = m.role, body.role
    audit(ctx.db, ctx.org_id, "team.role", user_id=ctx.user_id, entity="user", entity_id=user_id,
          detail={"from": old, "to": body.role})
    return {"ok": True}


@router.delete("/team/members/{user_id}")
def remove_member(user_id: uuid.UUID, response: Response, ctx: Ctx = Depends(get_ctx)):
    """Admins remove members; anyone can leave (remove themselves)."""
    leaving = user_id == ctx.user_id
    if not leaving:
        ctx.require("admin")
    m = ctx.db.get(Membership, (ctx.org_id, user_id))
    if not m:
        raise HTTPException(404, "Member not found")
    if m.role == "owner" and not leaving and ctx.role != "owner":
        raise HTTPException(403, "Only an owner can remove another owner")
    if m.role == "owner" and _owners(ctx.db, ctx.org_id) <= 1:
        raise HTTPException(409, "A workspace needs at least one owner. Make someone else owner first, "
                                 "or delete your account to close the workspace.")
    if leaving:
        with system_session() as s:
            others = s.scalar(select(func.count()).select_from(Membership).where(Membership.user_id == user_id,
                                                                               Membership.org_id != ctx.org_id))
        if not others:
            raise HTTPException(409, "This is your only workspace. Delete your account instead.")
    ctx.db.delete(m)
    audit(ctx.db, ctx.org_id, "team.leave" if leaving else "team.remove", user_id=ctx.user_id, entity="user",
          entity_id=user_id)
    if leaving:
        response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True, "left": leaving}


# ============================================================================================ invitations
class InviteIn(BaseModel):
    email: EmailStr
    role: Role = "editor"


def _invite_out(i: Invitation) -> dict:
    state = ("accepted" if i.accepted_at else "revoked" if i.revoked_at else
             "expired" if i.expires_at < _now() else "pending")
    return {"id": str(i.id), "email": i.email, "role": i.role, "state": state,
            "created_at": i.created_at.isoformat() if i.created_at else None, "expires_at": i.expires_at.isoformat()}


@router.get("/team/invites")
def list_invites(ctx: Ctx = Depends(admin)):
    rows = ctx.db.scalars(select(Invitation).where(Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None))
                          .order_by(Invitation.created_at.desc()).limit(100))
    return [_invite_out(i) for i in rows]


@router.post("/team/invites")
def invite(body: InviteIn, bg: BackgroundTasks, ctx: Ctx = Depends(admin)):
    _check_can_grant(ctx, body.role)
    billing.check(ctx.db, ctx.org_id, "team_members")
    invite_limiter.check(f"invite:{ctx.org_id}")
    email = str(body.email).lower()
    already = ctx.db.scalar(select(User.id).join(Membership, Membership.user_id == User.id)
                            .where(Membership.org_id == ctx.org_id, func.lower(User.email) == email))
    if already:
        raise HTTPException(409, "This person is already a member of this workspace")
    with system_session() as s:
        if not mail.email_ready(s):
            raise HTTPException(503, "Outgoing email is not set up, so invitations cannot be sent yet.")
    # A new invitation for the same address replaces the old link.
    for old in ctx.db.scalars(select(Invitation).where(func.lower(Invitation.email) == email,
                                                       Invitation.accepted_at.is_(None),
                                                       Invitation.revoked_at.is_(None))):
        old.revoked_at = _now()
    token = secrets.token_urlsafe(32)
    inv = Invitation(org_id=ctx.org_id, email=email, role=body.role, token_hash=_hash(token),
                     invited_by=ctx.user_id, expires_at=_now() + dt.timedelta(days=INVITE_DAYS))
    ctx.db.add(inv)
    ctx.db.flush()
    inviter = ctx.db.get(User, ctx.user_id)
    org = ctx.db.get(Organization, ctx.org_id)
    subject, text, html_body = mail.invitation_email(inviter.full_name or inviter.email, org.name, body.role,
                                                     _web_link("/invite", token=token), INVITE_DAYS)
    bg.add_task(mail.send_quietly, email, subject, text, html_body)
    audit(ctx.db, ctx.org_id, "team.invite", user_id=ctx.user_id, entity="invitation", entity_id=inv.id,
          detail={"email": email, "role": body.role})
    return _invite_out(inv)


@router.delete("/team/invites/{invite_id}")
def revoke_invite(invite_id: uuid.UUID, ctx: Ctx = Depends(admin)):
    inv = ctx.db.get(Invitation, invite_id)
    if not inv or inv.accepted_at:
        raise HTTPException(404, "Invitation not found")
    inv.revoked_at = _now()
    audit(ctx.db, ctx.org_id, "team.invite_revoked", user_id=ctx.user_id, entity="invitation", entity_id=inv.id)
    return {"ok": True}


def _find_invite(s, token: str) -> Invitation:
    inv = s.scalar(select(Invitation).where(Invitation.token_hash == _hash(token)))
    if not inv or inv.revoked_at or inv.accepted_at or inv.expires_at < _now():
        raise HTTPException(404, "This invitation link is no longer valid. Ask for a new invitation.")
    return inv


@router.get("/invites/{token}")
def invite_info(token: str, request: Request):
    accept_limiter.check(f"invite:{_ip(request)}")
    with system_session() as s:
        inv = _find_invite(s, token)
        org = s.get(Organization, inv.org_id)
        has_account = s.scalar(select(User.id).where(func.lower(User.email) == inv.email)) is not None
        return {"workspace": org.name, "email": inv.email, "role": inv.role, "has_account": has_account}


class AcceptIn(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(min_length=1, max_length=200)
    # Only for people without an account yet:
    first_name: str = Field(default="", max_length=60)
    last_name: str = Field(default="", max_length=60)
    country: str = Field(default="SA", max_length=2)

    @field_validator("first_name", "last_name")
    @classmethod
    def _names(cls, v: str) -> str:
        return _clean_name(v)


@router.post("/invites/accept")
def accept_invite(body: AcceptIn, request: Request, response: Response):
    ip = _ip(request)
    accept_limiter.check(f"invite:{ip}")
    with system_session() as s:
        inv = _find_invite(s, body.token)
        user = s.scalar(select(User).where(func.lower(User.email) == inv.email))
        if user:
            if not user.is_active or not verify_password(body.password, user.password_hash):
                raise HTTPException(401, "Incorrect password for this account")
        else:
            if len(body.password) < 10:
                raise HTTPException(422, "Choose a password of at least 10 characters")
            if not body.first_name or not body.last_name:
                raise HTTPException(422, "Enter your first and last name")
            # The invitation link reached this inbox, which confirms the email address.
            user = User(email=inv.email, password_hash=hash_password(body.password), first_name=body.first_name,
                        last_name=body.last_name, full_name=f"{body.first_name} {body.last_name}",
                        country=(body.country or "SA").upper()[:2], email_verified_at=_now())
            s.add(user)
            s.flush()
        if not user.email_verified_at:
            user.email_verified_at = _now()
        if not s.get(Membership, (inv.org_id, user.id)):
            s.add(Membership(org_id=inv.org_id, user_id=user.id, role=inv.role))
        inv.accepted_at = _now()
        user.last_login_at = _now()
        audit(s, inv.org_id, "team.invite_accepted", user_id=user.id, entity="invitation", entity_id=inv.id, ip=ip)
        token = create_access_token(user.id, inv.org_id)
    _set_cookie(response, token)
    return {"ok": True}


# ============================================================================================ my account
class ProfileIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    company_name: str = Field(default="", max_length=120)
    country: str = Field(min_length=2, max_length=2)

    @field_validator("first_name", "last_name", "company_name")
    @classmethod
    def _c(cls, v: str) -> str:
        return _clean_name(v)


@router.put("/account/profile")
def update_profile(body: ProfileIn, ctx: Ctx = Depends(get_ctx)):
    user = ctx.db.get(User, ctx.user_id)
    user.first_name, user.last_name = body.first_name, body.last_name
    user.full_name = f"{body.first_name} {body.last_name}"
    user.company_name = body.company_name or None
    user.country = body.country.upper()
    audit(ctx.db, ctx.org_id, "account.profile", user_id=ctx.user_id)
    return {"ok": True}


@router.get("/account/workspaces")
def workspaces(ctx: Ctx = Depends(get_ctx)):
    with system_session() as s:
        rows = s.execute(select(Membership, Organization).join(Organization, Organization.id == Membership.org_id)
                         .where(Membership.user_id == ctx.user_id).order_by(Organization.name)).all()
        return [{"id": str(o.id), "name": o.name, "role": _role(m.role), "current": o.id == ctx.org_id}
                for m, o in rows]


class SwitchIn(BaseModel):
    org_id: uuid.UUID


@router.post("/account/switch-workspace")
def switch_workspace(body: SwitchIn, response: Response, ctx: Ctx = Depends(get_ctx)):
    with system_session() as s:
        if not s.get(Membership, (body.org_id, ctx.user_id)):
            raise HTTPException(404, "Workspace not found")
        audit(s, body.org_id, "account.switch_workspace", user_id=ctx.user_id)
    _set_cookie(response, create_access_token(ctx.user_id, body.org_id))
    return {"ok": True}


@router.post("/account/logout-all")
def logout_all(response: Response, ctx: Ctx = Depends(get_ctx)):
    user = ctx.db.get(User, ctx.user_id)
    user.sessions_valid_after = _now() + dt.timedelta(seconds=1)
    audit(ctx.db, ctx.org_id, "account.logout_all", user_id=ctx.user_id)
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


class DeleteIn(BaseModel):
    password: str = Field(max_length=200)
    confirm: str = Field(max_length=20)


@router.post("/account/delete")
def delete_account(body: DeleteIn, request: Request, response: Response, ctx: Ctx = Depends(get_ctx)):
    """Permanently delete the signed-in person. Workspaces where they are the only member are deleted with
    everything in them (videos, files, connected accounts, whose access is revoked at the platform)."""
    delete_limiter.check(f"delete:{ctx.user_id}")
    if body.confirm.strip().upper() != "DELETE":
        raise HTTPException(422, "Type DELETE to confirm")
    user_id = ctx.user_id
    with system_session() as s:
        user = s.get(User, user_id)
        if not verify_password(body.password, user.password_hash):
            raise HTTPException(401, "Incorrect password")
        if user.is_superadmin:
            raise HTTPException(409, "The platform administrator account cannot be deleted here.")
        doomed: list[uuid.UUID] = []
        for m in s.scalars(select(Membership).where(Membership.user_id == user_id)).all():
            members = s.scalar(select(func.count()).select_from(Membership).where(Membership.org_id == m.org_id))
            if members <= 1:
                doomed.append(m.org_id)
            elif m.role == "owner" and _owners(s, m.org_id) <= 1:
                org = s.get(Organization, m.org_id)
                raise HTTPException(409, f"You are the only owner of \"{org.name}\", which has other members. "
                                         "Make one of them owner first (Team page), then delete your account.")
        from ..services.oauth import revoke
        for org_id in doomed:
            for acc in s.scalars(select(SocialAccount).where(SocialAccount.org_id == org_id)).all():
                try:
                    revoke(s, acc)
                except Exception:  # noqa: BLE001 - deletion goes ahead; access ends when the tokens are gone
                    pass
        email_hash = hashlib.sha256(user.email.lower().encode()).hexdigest()[:16]
        for org_id in doomed:
            s.execute(delete(Organization).where(Organization.id == org_id))
        s.delete(user)
        audit(s, None, "account.deleted", detail={"email_sha": email_hash, "workspaces_deleted": len(doomed)},
              ip=_ip(request))
    for org_id in doomed:
        shutil.rmtree(storage_root() / "orgs" / str(org_id), ignore_errors=True)
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True, "workspaces_deleted": len(doomed)}
