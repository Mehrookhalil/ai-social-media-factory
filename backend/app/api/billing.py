"""Billing: plans, the workspace's subscription and usage, checkout, payment history, and the platform
administrator's plan / coupon / payment-provider settings."""
from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..core.config import get_settings
from ..db.models import Coupon, Payment, Plan, User
from ..db.session import system_session
from ..services import billing
from ..services import payments as pay
from ..services.common import audit
from .deps import Ctx, RateLimiter, get_ctx

router = APIRouter(tags=["billing"])
webhook_limiter = RateLimiter(limit=120, window_sec=60)


def owner(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    ctx.require("owner")
    return ctx


def platform_admin(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    user = ctx.db.get(User, ctx.user_id)
    if not user or not user.is_superadmin:
        raise HTTPException(403, "Only the platform administrator can change plans and payment settings")
    return ctx


def _plan_out(p: Plan) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "price_monthly": p.price_monthly,
            "price_yearly": p.price_yearly, "currency": p.currency, "trial_days": p.trial_days,
            "limits": p.limits or {}, "features": p.features or [], "is_public": p.is_public, "sort": p.sort}


def _payment_out(p: Payment) -> dict:
    return {"id": str(p.id), "invoice_number": p.invoice_number, "plan_id": p.plan_id,
            "billing_period": p.billing_period, "amount": p.amount, "discount": p.discount, "currency": p.currency,
            "coupon_code": p.coupon_code, "status": p.status, "description": p.description,
            "pay_url": p.pay_url if p.status == "pending" else None, "provider": p.provider,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "paid_at": p.paid_at.isoformat() if p.paid_at else None}


# ============================================================================================ public
@router.get("/plans")
def public_plans():
    """Plans for the pricing page (no sign-in needed)."""
    with system_session() as s:
        return [_plan_out(p) for p in s.scalars(select(Plan).where(Plan.is_public.is_(True)).order_by(Plan.sort))]


# ============================================================================================ workspace
@router.get("/billing")
def billing_overview(ctx: Ctx = Depends(get_ctx)):
    sub = pay.subscription_out(ctx.db, ctx.org_id)
    usage = [{"metric": u.metric, "label": u.label, "used": u.used, "limit": u.limit}
             for u in billing.usage_summary(ctx.db, ctx.org_id)]
    plans = [_plan_out(p) for p in ctx.db.scalars(select(Plan).where(Plan.is_public.is_(True)).order_by(Plan.sort))]
    payments = [_payment_out(p) for p in ctx.db.scalars(select(Payment).order_by(Payment.created_at.desc()).limit(50))]
    cfg = pay.moyasar_config()
    return {"subscription": sub, "usage": usage, "plans": plans, "payments": payments,
            "checkout_available": cfg.configured, "payment_mode": cfg.mode}


class CheckoutIn(BaseModel):
    plan_id: str = Field(max_length=40)
    billing_period: Literal["monthly", "yearly"] = "monthly"
    coupon: str | None = Field(default=None, max_length=40)


@router.post("/billing/checkout")
def checkout(body: CheckoutIn, ctx: Ctx = Depends(owner)):
    """Create an invoice on Moyasar and return its payment page. The plan starts only once Moyasar confirms
    the payment."""
    cfg = pay.moyasar_config()
    if not cfg.configured:
        raise HTTPException(503, "Online payment is not available yet. The platform administrator must add the "
                                 "Moyasar keys on the Billing page.")
    plan = ctx.db.get(Plan, body.plan_id)
    if not plan or not plan.is_public:
        raise HTTPException(404, "Plan not found")
    amount = pay.price(plan, body.billing_period)
    if amount <= 0:
        raise HTTPException(409, "This plan has no price for that billing period")
    with system_session() as s:  # coupons are platform data, not readable from a workspace session
        try:
            discount, code = pay.apply_coupon(s, body.coupon, plan, amount)
        except pay.PaymentError as exc:
            raise HTTPException(422, str(exc))
    total = amount - discount
    if total < 100:
        raise HTTPException(422, "The amount after discount must be at least 1 SAR")
    period_label = "yearly" if body.billing_period == "yearly" else "monthly"
    p = Payment(org_id=ctx.org_id, provider="moyasar", plan_id=plan.id, billing_period=body.billing_period,
                amount=total, discount=discount, currency=plan.currency, coupon_code=code,
                invoice_number=pay.invoice_number(),
                description=f"{get_settings().app_name} {plan.name} plan ({period_label})")
    ctx.db.add(p)
    ctx.db.flush()
    env = get_settings()
    web = env.public_web_url.rstrip("/")
    try:
        inv = pay.create_invoice(cfg, amount=total, currency=plan.currency, description=f"{p.description} {p.invoice_number}",
                                 callback_url=f"{env.public_api_url.rstrip('/')}/api/billing/webhooks/moyasar",
                                 success_url=f"{web}/billing?payment={p.id}", back_url=f"{web}/billing",
                                 metadata={"payment_id": str(p.id), "org_id": str(ctx.org_id), "invoice": p.invoice_number})
    except pay.PaymentError as exc:
        p.status = "failed"
        raise HTTPException(502, str(exc))
    p.provider_ref, p.pay_url = inv.get("id"), inv.get("url")
    audit(ctx.db, ctx.org_id, "billing.checkout", user_id=ctx.user_id, entity="payment", entity_id=p.id,
          detail={"plan": plan.id, "amount": total, "coupon": code})
    return {"payment_id": str(p.id), "pay_url": p.pay_url}


@router.post("/billing/payments/{payment_id}/refresh")
def refresh(payment_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    """Called when the customer comes back from the payment page; asks Moyasar for the real status."""
    with system_session() as s:  # activation also updates the subscription and the coupon count
        p = s.get(Payment, payment_id)
        if not p or p.org_id != ctx.org_id:
            raise HTTPException(404, "Payment not found")
        try:
            pay.refresh_payment(s, p)
        except pay.PaymentError as exc:
            raise HTTPException(502, str(exc))
        return _payment_out(p)


@router.post("/billing/webhooks/moyasar")
async def moyasar_webhook(request: Request):
    """Moyasar notifications. The body is only a hint: the invoice is fetched again from Moyasar's API with
    our secret key before anything changes."""
    webhook_limiter.check(f"wh:{request.client.host if request.client else '-'}")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    if body.get("type") == "webhook_verification":
        return {"ok": True}
    data = body.get("data") or {}
    # Invoice callback_url notifications carry the invoice itself; dashboard webhooks carry a payment.
    invoice_id = data.get("invoice_id") or (body.get("id") if "url" in body and "status" in body else None)
    meta = data.get("metadata") or body.get("metadata") or {}
    if pay.moyasar_config().webhook_secret and not pay.verify_webhook_secret(body.get("secret_token")):
        raise HTTPException(401, "Bad webhook secret")
    with system_session() as s:
        p = pay.find_payment(s, invoice_id, meta.get("payment_id"))
        if not p:
            return {"ok": True, "ignored": True}
        try:
            pay.refresh_payment(s, p)
        except pay.PaymentError as exc:
            raise HTTPException(502, str(exc))  # Moyasar retries later
        return {"ok": True, "status": p.status}


class CancelIn(BaseModel):
    cancel: bool = True


@router.post("/billing/cancel")
def cancel(body: CancelIn, ctx: Ctx = Depends(owner)):
    sub = billing.subscription(ctx.db, ctx.org_id)
    if sub.plan_id == billing.FREE:
        raise HTTPException(409, "You are on the Free plan")
    sub.cancel_at_period_end = body.cancel
    if body.cancel:
        sub.pending_plan_id = None
    audit(ctx.db, ctx.org_id, "billing.cancel" if body.cancel else "billing.resume", user_id=ctx.user_id)
    return pay.subscription_out(ctx.db, ctx.org_id)


class ChangeIn(BaseModel):
    plan_id: str = Field(max_length=40)


@router.post("/billing/downgrade")
def downgrade(body: ChangeIn, ctx: Ctx = Depends(owner)):
    """Switch to a cheaper plan at the end of the paid period (no refunds for the current period)."""
    sub = billing.subscription(ctx.db, ctx.org_id)
    target = ctx.db.get(Plan, body.plan_id)
    if not target or not target.is_public:
        raise HTTPException(404, "Plan not found")
    if body.plan_id == billing.FREE:
        sub.cancel_at_period_end, sub.pending_plan_id = True, None
    else:
        sub.pending_plan_id, sub.cancel_at_period_end = body.plan_id, False
    audit(ctx.db, ctx.org_id, "billing.downgrade", user_id=ctx.user_id, detail={"to": body.plan_id})
    return pay.subscription_out(ctx.db, ctx.org_id)


@router.post("/billing/trial")
def start_trial(body: ChangeIn, ctx: Ctx = Depends(owner)):
    sub = billing.subscription(ctx.db, ctx.org_id)
    plan = ctx.db.get(Plan, body.plan_id)
    if not plan or not plan.is_public or plan.trial_days <= 0:
        raise HTTPException(409, "This plan has no free trial")
    if sub.trial_used or sub.plan_id != billing.FREE:
        raise HTTPException(409, "A free trial can only be used once, from the Free plan")
    now = dt.datetime.now(dt.UTC)
    sub.plan_id, sub.status, sub.trial_used = plan.id, "trialing", True
    sub.current_period_start, sub.current_period_end = now, now + dt.timedelta(days=plan.trial_days)
    audit(ctx.db, ctx.org_id, "billing.trial", user_id=ctx.user_id, detail={"plan": plan.id})
    return pay.subscription_out(ctx.db, ctx.org_id)


# ============================================================================================ platform admin
LIMIT_KEYS = {"videos_per_month", "ai_generations_per_month", "channels", "social_accounts", "team_members",
              "storage_gb", "priority"}
FLAG_KEYS = {"scheduled_publishing", "auto_publishing", "watermark"}


class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=300)
    price_monthly: int = Field(ge=0, le=100_000_000)
    price_yearly: int = Field(ge=0, le=1_000_000_000)
    trial_days: int = Field(default=0, ge=0, le=90)
    limits: dict = Field(default_factory=dict)
    features: list[str] = Field(default_factory=list, max_length=12)
    is_public: bool = True
    sort: int = 0


def _clean_limits(raw: dict) -> dict:
    out = {}
    for k, v in raw.items():
        if k in LIMIT_KEYS:
            out[k] = int(v) if v is not None and str(v).strip() != "" else -1  # -1 = unlimited
        elif k in FLAG_KEYS:
            out[k] = bool(v)
    return out


@router.get("/admin/plans")
def admin_plans(ctx: Ctx = Depends(platform_admin)):
    with system_session() as s:
        return [_plan_out(p) for p in s.scalars(select(Plan).order_by(Plan.sort))]


@router.put("/admin/plans/{plan_id}")
def admin_save_plan(plan_id: str, body: PlanIn, ctx: Ctx = Depends(platform_admin)):
    if not re.fullmatch(r"[a-z0-9_-]{2,40}", plan_id):
        raise HTTPException(422, "Plan id: 2-40 lower-case letters, digits, - or _")
    if plan_id == billing.FREE and (body.price_monthly or body.price_yearly):
        raise HTTPException(422, "The Free plan cannot have a price")
    with system_session() as s:
        p = s.get(Plan, plan_id)
        if not p:
            p = Plan(id=plan_id, name=body.name)
            s.add(p)
        p.name, p.description = body.name, body.description
        p.price_monthly, p.price_yearly, p.trial_days = body.price_monthly, body.price_yearly, body.trial_days
        p.limits = {**(p.limits or {}), **_clean_limits(body.limits)}
        p.features = [f.strip()[:80] for f in body.features if f.strip()]
        p.is_public, p.sort = body.is_public or plan_id == billing.FREE, body.sort
        s.flush()
        audit(s, ctx.org_id, "admin.plan", user_id=ctx.user_id, entity="plan", entity_id=plan_id)
        return _plan_out(p)


class CouponIn(BaseModel):
    code: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    percent_off: int | None = Field(default=None, ge=1, le=100)
    amount_off: int | None = Field(default=None, ge=1)
    plan_ids: list[str] = Field(default_factory=list)
    max_redemptions: int | None = Field(default=None, ge=1)
    valid_until: dt.datetime | None = None


def _coupon_out(c: Coupon) -> dict:
    return {"code": c.code, "percent_off": c.percent_off, "amount_off": c.amount_off, "plan_ids": c.plan_ids,
            "max_redemptions": c.max_redemptions, "redeemed": c.redeemed, "active": c.active,
            "valid_until": c.valid_until.isoformat() if c.valid_until else None}


@router.get("/admin/coupons")
def admin_coupons(ctx: Ctx = Depends(platform_admin)):
    with system_session() as s:
        return [_coupon_out(c) for c in s.scalars(select(Coupon).order_by(Coupon.created_at.desc()))]


@router.post("/admin/coupons")
def admin_create_coupon(body: CouponIn, ctx: Ctx = Depends(platform_admin)):
    if not body.percent_off and not body.amount_off:
        raise HTTPException(422, "Give a percentage or an amount off")
    with system_session() as s:
        code = body.code.upper()
        if s.get(Coupon, code):
            raise HTTPException(409, "This code already exists")
        c = Coupon(code=code, percent_off=body.percent_off, amount_off=body.amount_off, plan_ids=body.plan_ids,
                   max_redemptions=body.max_redemptions, valid_until=body.valid_until)
        s.add(c)
        s.flush()
        audit(s, ctx.org_id, "admin.coupon", user_id=ctx.user_id, entity="coupon", entity_id=code)
        return _coupon_out(c)


@router.delete("/admin/coupons/{code}")
def admin_disable_coupon(code: str, ctx: Ctx = Depends(platform_admin)):
    with system_session() as s:
        c = s.get(Coupon, code.upper())
        if not c:
            raise HTTPException(404, "Coupon not found")
        c.active = False
        return {"ok": True}


class PaymentConfigIn(BaseModel):
    secret_key: str | None = Field(default=None, max_length=200)
    webhook_secret: str | None = Field(default=None, max_length=200)
    clear: bool = False


def _config_out() -> dict:
    cfg = pay.moyasar_config()
    return {"provider": "moyasar", "configured": cfg.configured, "mode": cfg.mode, "source": cfg.source,
            "has_webhook_secret": bool(cfg.webhook_secret),
            "webhook_url": f"{get_settings().public_api_url.rstrip('/')}/api/billing/webhooks/moyasar"}


@router.get("/admin/billing-config")
def admin_billing_config(ctx: Ctx = Depends(platform_admin)):
    return _config_out()


@router.put("/admin/billing-config")
def admin_save_billing_config(body: PaymentConfigIn, ctx: Ctx = Depends(platform_admin)):
    try:
        pay.save_moyasar_config(body.secret_key, body.webhook_secret, body.clear)
    except pay.PaymentError as exc:
        raise HTTPException(422, str(exc))
    audit(ctx.db, ctx.org_id, "admin.billing_config", user_id=ctx.user_id)
    return _config_out()
