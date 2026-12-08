"""Payment providers and checkout.

Customers pay on the provider's own hosted page, so card details never touch this server. A payment counts
only after the provider's API itself says it is paid (webhooks are treated as a hint and re-checked).

Moyasar (Saudi, SAMA-supervised; mada, Visa, Mastercard, Apple Pay, STC Pay) is the first provider: an
invoice is created through its API and the customer pays on Moyasar's invoice page. Test keys (sk_test_...)
work without a merchant account; live keys (sk_live_...) need an activated Moyasar account.
Stripe does not accept Saudi-registered businesses. Tap Payments can be added behind the same interface.
"""
from __future__ import annotations

import datetime as dt
import hmac
import secrets
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.security import decrypt_secret, encrypt_secret
from ..db.models import Coupon, Payment, Plan, Subscription, SystemSetting
from ..db.session import system_session
from . import billing
from .common import audit, notify

MOYASAR_API = "https://api.moyasar.com/v1"
CONFIG_KEY = "billing:moyasar"


class PaymentError(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------ configuration
@dataclass
class MoyasarConfig:
    secret_key: str
    webhook_secret: str
    source: str

    @property
    def configured(self) -> bool:
        return bool(self.secret_key)

    @property
    def mode(self) -> str:
        if not self.secret_key:
            return "off"
        return "test" if self.secret_key.startswith("sk_test_") else "live"


def moyasar_config() -> MoyasarConfig:
    with system_session() as s:
        row = s.get(SystemSetting, CONFIG_KEY)
        secret = decrypt_secret(row.secret_enc) if row and row.secret_enc else ""
        hook = decrypt_secret((row.value or {}).get("webhook_secret_enc")) if row else ""
    if secret:
        return MoyasarConfig(secret, hook or "", "dashboard")
    env = get_settings()
    if env.moyasar_secret_key:
        return MoyasarConfig(env.moyasar_secret_key, env.moyasar_webhook_secret, "env")
    return MoyasarConfig("", "", "none")


def save_moyasar_config(secret_key: str | None, webhook_secret: str | None, clear: bool = False) -> MoyasarConfig:
    with system_session() as s:
        row = s.get(SystemSetting, CONFIG_KEY)
        if not row:
            row = SystemSetting(key=CONFIG_KEY, value={})
            s.add(row)
        if clear:
            row.secret_enc, row.value = None, {}
        if secret_key:
            if not secret_key.startswith(("sk_test_", "sk_live_")):
                raise PaymentError("Use the SECRET key from the Moyasar dashboard (it starts with sk_test_ or sk_live_)")
            row.secret_enc = encrypt_secret(secret_key.strip())
        if webhook_secret:
            row.value = {**(row.value or {}), "webhook_secret_enc": encrypt_secret(webhook_secret.strip())}
    return moyasar_config()


# ------------------------------------------------------------------------------------------ Moyasar API
def _moyasar(method: str, path: str, cfg: MoyasarConfig, **kw) -> dict:
    try:
        r = httpx.request(method, f"{MOYASAR_API}{path}", auth=(cfg.secret_key, ""), timeout=30, **kw)
    except httpx.HTTPError as exc:
        raise PaymentError(f"Could not reach Moyasar: {exc}") from exc
    if r.status_code >= 400:
        try:
            msg = r.json().get("message") or r.text[:200]
        except ValueError:
            msg = r.text[:200]
        raise PaymentError(f"Moyasar error ({r.status_code}): {msg}")
    return r.json()


def create_invoice(cfg: MoyasarConfig, *, amount: int, currency: str, description: str, callback_url: str,
                   success_url: str, back_url: str, metadata: dict) -> dict:
    expires = (dt.datetime.now(dt.UTC) + dt.timedelta(days=2)).isoformat()
    return _moyasar("POST", "/invoices", cfg, json={
        "amount": amount, "currency": currency, "description": description[:255], "callback_url": callback_url,
        "success_url": success_url, "back_url": back_url, "expired_at": expires,
        "metadata": {k: str(v) for k, v in metadata.items()}})


def fetch_invoice(cfg: MoyasarConfig, invoice_id: str) -> dict:
    return _moyasar("GET", f"/invoices/{invoice_id}", cfg)


# ------------------------------------------------------------------------------------------ pricing
def price(plan: Plan, period: str) -> int:
    return plan.price_yearly if period == "yearly" else plan.price_monthly


def apply_coupon(s: Session, code: str | None, plan: Plan, amount: int) -> tuple[int, str | None]:
    """Returns (discount in halalas, normalised code). Raises PaymentError for an unusable code."""
    if not code or not code.strip():
        return 0, None
    code = code.strip().upper()
    c = s.get(Coupon, code)
    now = dt.datetime.now(dt.UTC)
    if (not c or not c.active or (c.valid_until and c.valid_until < now)
            or (c.max_redemptions is not None and c.redeemed >= c.max_redemptions)
            or (c.plan_ids and plan.id not in c.plan_ids)):
        raise PaymentError("This promo code is not valid for this plan")
    discount = amount * (c.percent_off or 0) // 100 + (c.amount_off or 0)
    return min(discount, amount), code


def invoice_number() -> str:
    return f"INV-{dt.datetime.now(dt.UTC):%Y%m}-{secrets.token_hex(4).upper()}"


# ------------------------------------------------------------------------------------------ activation
def mark_paid(s: Session, payment: Payment, provider_amount: int | None = None) -> bool:
    """Idempotent: activates the plan once. Returns True when this call activated it."""
    if payment.status == "paid":
        return False
    if provider_amount is not None and provider_amount != payment.amount:
        payment.status = "failed"
        audit(s, payment.org_id, "billing.amount_mismatch", entity="payment", entity_id=payment.id,
              detail={"expected": payment.amount, "provider": provider_amount})
        return False
    now = dt.datetime.now(dt.UTC)
    payment.status, payment.paid_at = "paid", now
    sub = billing.subscription(s, payment.org_id, now)
    months = 12 if payment.billing_period == "yearly" else 1
    renewing = (sub.plan_id == payment.plan_id and sub.status in ("active", "past_due")
                and sub.current_period_end is not None)
    start = sub.current_period_end if renewing and sub.current_period_end > now - dt.timedelta(
        days=billing.GRACE_DAYS) else now
    if not renewing:
        sub.current_period_start = now
    sub.plan_id, sub.status, sub.billing_period = payment.plan_id, "active", payment.billing_period or "monthly"
    sub.current_period_end = billing.add_months(start, months)
    sub.cancel_at_period_end, sub.pending_plan_id, sub.provider = False, None, payment.provider
    if payment.coupon_code:
        c = s.get(Coupon, payment.coupon_code)
        if c:
            c.redeemed += 1
    plan = s.get(Plan, payment.plan_id)
    notify(s, payment.org_id, "Payment received", f"Thank you. Your {plan.name if plan else payment.plan_id} plan "
           f"is active until {sub.current_period_end:%d %b %Y}.", level="success", link="/billing")
    audit(s, payment.org_id, "billing.paid", entity="payment", entity_id=payment.id,
          detail={"plan": payment.plan_id, "amount": payment.amount, "invoice": payment.invoice_number})
    return True


def refresh_payment(s: Session, payment: Payment) -> Payment:
    """Ask the provider for the real status of a pending payment."""
    if payment.status != "pending" or payment.provider != "moyasar" or not payment.provider_ref:
        return payment
    cfg = moyasar_config()
    if not cfg.configured:
        return payment
    inv = fetch_invoice(cfg, payment.provider_ref)
    status = inv.get("status")
    if status == "paid":
        mark_paid(s, payment, int(inv.get("amount", payment.amount)))
    elif status in ("expired", "canceled", "failed"):
        payment.status = "canceled" if status == "canceled" else status
        if status == "failed":
            notify(s, payment.org_id, "Payment failed", "Your payment did not go through. You can try again on the "
                   "Billing page.", level="error", link="/billing")
    return payment


def verify_webhook_secret(given: str | None) -> bool:
    cfg = moyasar_config()
    return bool(cfg.webhook_secret) and hmac.compare_digest((given or "").encode(), cfg.webhook_secret.encode())


def find_payment(s: Session, invoice_id: str | None, payment_id: str | None) -> Payment | None:
    if invoice_id:
        p = s.scalar(select(Payment).where(Payment.provider == "moyasar", Payment.provider_ref == invoice_id))
        if p:
            return p
    if payment_id:
        try:
            return s.get(Payment, payment_id)
        except Exception:  # noqa: BLE001 - not a uuid
            return None
    return None


def subscription_out(s: Session, org_id) -> dict:
    sub: Subscription = billing.subscription(s, org_id)
    plan = s.get(Plan, sub.plan_id)
    now = dt.datetime.now(dt.UTC)
    end = sub.current_period_end
    return {"plan_id": sub.plan_id, "plan_name": plan.name if plan else sub.plan_id, "status": sub.status,
            "billing_period": sub.billing_period, "current_period_end": end.isoformat() if end else None,
            "cancel_at_period_end": sub.cancel_at_period_end, "pending_plan_id": sub.pending_plan_id,
            "trial_used": sub.trial_used, "unlimited": billing.unlimited(s, org_id),
            "renew_due": bool(end and sub.plan_id != billing.FREE and sub.status != "trialing"
                              and not sub.cancel_at_period_end
                              and end - now < dt.timedelta(days=billing.RENEW_NOTICE_DAYS)),
            "grace_until": (end + dt.timedelta(days=billing.GRACE_DAYS)).isoformat()
            if end and sub.status == "past_due" else None}
