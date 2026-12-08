"""Stage 4: plans and quotas enforced on the server, trials, Moyasar checkout (stubbed), coupons, renewals,
grace period and downgrade to Free, platform-admin-only plan editing."""
import datetime as dt

import pytest
from sqlalchemy import delete, update

from app.db.models import Coupon, Payment, Plan, Subscription, SystemSetting, User
from app.db.session import system_session
from app.services import payments as pay
from test_api_flow import H, make_channel, new_client

TINY = {"videos_per_month": 1, "ai_generations_per_month": 1, "channels": 1, "social_accounts": 1,
        "team_members": 1, "storage_gb": 5, "scheduled_publishing": False, "auto_publishing": False}


def org_id(c):
    return c.get("/api/auth/me").json()["organization"]["id"]


def put_on_plan(c, plan_id="tiny", limits=TINY, **sub):
    with system_session() as s:
        if not s.get(Plan, plan_id):
            s.add(Plan(id=plan_id, name=plan_id.title(), price_monthly=1000, price_yearly=10000, limits=limits,
                       is_public=True, sort=99))
        else:
            s.execute(update(Plan).where(Plan.id == plan_id).values(limits=limits))
        s.flush()
        s.execute(update(Subscription).where(Subscription.org_id == org_id(c)).values(plan_id=plan_id, **sub))


def make_admin(c):
    with system_session() as s:
        s.execute(update(User).where(User.email == c.get("/api/auth/me").json()["email"]).values(is_superadmin=True))


@pytest.fixture
def moyasar(monkeypatch):
    """Stub Moyasar: invoices are created in memory; tests decide when one is paid."""
    with system_session() as s:
        s.execute(delete(SystemSetting).where(SystemSetting.key == pay.CONFIG_KEY))
    pay.save_moyasar_config("sk_test_abc", "whsecret")
    invoices = {}

    def create(cfg, **kw):
        iid = f"inv_{len(invoices) + 1}_{kw['metadata']['payment_id'][:6]}"
        invoices[iid] = {"id": iid, "status": "initiated", "amount": kw["amount"], "url": f"https://pay.example/{iid}"}
        return invoices[iid]

    monkeypatch.setattr(pay, "create_invoice", create)
    monkeypatch.setattr(pay, "fetch_invoice", lambda cfg, iid: invoices[iid])
    yield invoices
    with system_session() as s:
        s.execute(delete(SystemSetting).where(SystemSetting.key == pay.CONFIG_KEY))


def test_new_workspace_starts_on_free(uid):
    c = new_client(uid, "Fresh")
    b = c.get("/api/billing").json()
    assert b["subscription"]["plan_id"] == "free" and b["subscription"]["status"] == "active"
    assert {p["id"] for p in b["plans"]} >= {"free", "starter", "pro", "agency"}
    assert {u["metric"] for u in b["usage"]} >= {"videos", "channels", "ai_generations"}
    # Public pricing needs no sign-in.
    from fastapi.testclient import TestClient
    from app.main import app
    assert any(p["id"] == "pro" for p in TestClient(app).get("/api/plans").json())


def test_limits_are_enforced_on_the_server(uid):
    c = new_client(uid, "Small")
    put_on_plan(c)
    make_channel(c)
    r = c.post("/api/channels", json={"name": "Second", "niche": "Facts"}, headers=H)
    assert r.status_code == 402 and "1 channels" in r.json()["detail"]
    r = c.post("/api/team/invites", json={"email": f"t{uid()}@example.com", "role": "editor"}, headers=H)
    assert r.status_code == 402
    # Turning on automatic publishing needs a plan that includes it.
    st = c.get("/api/settings").json()
    with system_session() as s:
        from app.db.models import Organization
        o = s.get(Organization, org_id(c))
        o.settings = {**(o.settings or {}), "auto_publish": False}
    body = {k: st[k] for k in ("name", "timezone", "default_llm", "production_start_time",
                               "analytics_refresh_hours")} | {"auto_publish": True}
    assert c.put("/api/settings", json=body, headers=H).status_code == 402


def test_ai_generation_counter_and_monthly_key(uid):
    from app.services import billing
    c = new_client(uid, "Ai")
    put_on_plan(c)
    oid = org_id(c)
    with system_session() as s:
        billing.check(s, oid, "ai_generations")
        billing.consume(s, oid, "ai_generations")
        assert billing.used(s, oid, "ai_generations") == 1
        with pytest.raises(billing.QuotaExceeded):
            billing.check(s, oid, "ai_generations")


def test_platform_admin_workspace_is_unlimited(uid):
    c = new_client(uid, "Boss")
    put_on_plan(c)
    make_admin(c)
    make_channel(c)
    make_channel(c)
    assert c.get("/api/billing").json()["subscription"]["unlimited"] is True


def test_trial_once_then_back_to_free(uid):
    c = new_client(uid, "Trial")
    r = c.post("/api/billing/trial", json={"plan_id": "starter"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "trialing" and r.json()["plan_id"] == "starter"
    assert c.post("/api/billing/trial", json={"plan_id": "pro"}, headers=H).status_code == 409
    with system_session() as s:
        s.execute(update(Subscription).where(Subscription.org_id == org_id(c))
                  .values(current_period_end=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)))
    sub = c.get("/api/billing").json()["subscription"]
    assert sub["plan_id"] == "free" and sub["trial_used"] is True


def test_checkout_needs_payment_setup(uid):
    with system_session() as s:
        s.execute(delete(SystemSetting).where(SystemSetting.key == pay.CONFIG_KEY))
    c = new_client(uid, "NoPay")
    r = c.post("/api/billing/checkout", json={"plan_id": "pro"}, headers=H)
    assert r.status_code == 503 and "Moyasar" in r.text


def test_checkout_pay_and_activate(uid, moyasar):
    c = new_client(uid, "Buyer")
    r = c.post("/api/billing/checkout", json={"plan_id": "pro", "billing_period": "monthly"}, headers=H)
    assert r.status_code == 200, r.text
    pid, url = r.json()["payment_id"], r.json()["pay_url"]
    assert url.startswith("https://pay.example/")
    # Not paid yet: refreshing changes nothing.
    assert c.post(f"/api/billing/payments/{pid}/refresh", headers=H).json()["status"] == "pending"
    assert c.get("/api/billing").json()["subscription"]["plan_id"] == "free"
    inv = next(iter(moyasar.values()))
    inv["status"] = "paid"
    out = c.post(f"/api/billing/payments/{pid}/refresh", headers=H).json()
    assert out["status"] == "paid"
    sub = c.get("/api/billing").json()["subscription"]
    assert sub["plan_id"] == "pro" and sub["status"] == "active"
    end = dt.datetime.fromisoformat(sub["current_period_end"])
    assert dt.timedelta(days=27) < end - dt.datetime.now(dt.UTC) < dt.timedelta(days=32)
    # Activation is idempotent (webhook + return page both arrive).
    c.post(f"/api/billing/payments/{pid}/refresh", headers=H)
    assert c.get("/api/billing").json()["subscription"]["current_period_end"] == sub["current_period_end"]
    # Another workspace cannot see or touch this payment.
    other = new_client(uid, "Other")
    assert other.post(f"/api/billing/payments/{pid}/refresh", headers=H).status_code == 404
    assert other.get("/api/billing").json()["payments"] == []


def test_webhook_secret_and_amount_check(uid, moyasar):
    from fastapi.testclient import TestClient
    from app.main import app
    c = new_client(uid, "Hook")
    pid = c.post("/api/billing/checkout", json={"plan_id": "starter"}, headers=H).json()["payment_id"]
    iid = next(k for k, v in moyasar.items() if pid[:6] in k)
    anon = TestClient(app)
    body = {"type": "payment_paid", "secret_token": "wrong", "data": {"invoice_id": iid}}
    assert anon.post("/api/billing/webhooks/moyasar", json=body).status_code == 401
    # A paid status with a different amount than we asked for is never accepted.
    moyasar[iid].update(status="paid", amount=1)
    body["secret_token"] = "whsecret"
    assert anon.post("/api/billing/webhooks/moyasar", json=body).json()["status"] == "failed"
    assert c.get("/api/billing").json()["subscription"]["plan_id"] == "free"


def test_coupon_discount_and_redemption(uid, moyasar):
    with system_session() as s:
        s.merge(Coupon(code="LAUNCH50", percent_off=50, plan_ids=["pro"], max_redemptions=1, active=True))
        s.execute(update(Coupon).where(Coupon.code == "LAUNCH50").values(redeemed=0))
    c = new_client(uid, "Coupon")
    assert c.post("/api/billing/checkout", json={"plan_id": "starter", "coupon": "launch50"},
                  headers=H).status_code == 422
    pid = c.post("/api/billing/checkout", json={"plan_id": "pro", "coupon": "launch50"}, headers=H).json()["payment_id"]
    with system_session() as s:
        p = s.get(Payment, pid)
        full = s.get(Plan, "pro").price_monthly
        assert p.discount == full // 2 and p.amount == full - full // 2
        iid = p.provider_ref
    moyasar[iid]["status"] = "paid"
    c.post(f"/api/billing/payments/{pid}/refresh", headers=H)
    with system_session() as s:
        assert s.get(Coupon, "LAUNCH50").redeemed == 1
    # Used up.
    assert c.post("/api/billing/checkout", json={"plan_id": "pro", "coupon": "LAUNCH50"},
                  headers=H).status_code == 422


def test_unpaid_renewal_grace_then_free(uid):
    c = new_client(uid, "Late")
    now = dt.datetime.now(dt.UTC)
    put_on_plan(c, "starter", limits={"channels": 2}, status="active", current_period_end=now - dt.timedelta(days=1))
    sub = c.get("/api/billing").json()["subscription"]
    assert sub["plan_id"] == "starter" and sub["status"] == "past_due" and sub["grace_until"]
    with system_session() as s:
        s.execute(update(Subscription).where(Subscription.org_id == org_id(c))
                  .values(current_period_end=now - dt.timedelta(days=4)))
    assert c.get("/api/billing").json()["subscription"]["plan_id"] == "free"


def test_cancel_and_downgrade(uid):
    c = new_client(uid, "Cancel")
    put_on_plan(c, "pro", limits={"channels": 6}, current_period_end=dt.datetime.now(dt.UTC) + dt.timedelta(days=10))
    assert c.post("/api/billing/cancel", json={"cancel": True}, headers=H).json()["cancel_at_period_end"] is True
    assert c.post("/api/billing/cancel", json={"cancel": False}, headers=H).json()["cancel_at_period_end"] is False
    assert c.post("/api/billing/downgrade", json={"plan_id": "starter"}, headers=H).json()["pending_plan_id"] == "starter"


def test_only_platform_admin_edits_plans(uid):
    c = new_client(uid, "PlanEdit")
    body = {"name": "Starter", "price_monthly": 5900, "price_yearly": 59000, "trial_days": 7,
            "limits": {"videos_per_month": 40}, "features": ["40 videos"]}
    assert c.put("/api/admin/plans/starter", json=body, headers=H).status_code == 403
    assert c.put("/api/admin/billing-config", json={"secret_key": "sk_test_x"}, headers=H).status_code == 403
    make_admin(c)
    r = c.put("/api/admin/plans/starter", json=body, headers=H)
    assert r.status_code == 200 and r.json()["limits"]["videos_per_month"] == 40 and r.json()["price_monthly"] == 5900
    assert c.put("/api/admin/billing-config", json={"secret_key": "pk_test_wrong"}, headers=H).status_code == 422
    with system_session() as s:  # restore the seed for other tests
        s.execute(update(Plan).where(Plan.id == "starter").values(price_monthly=4900, price_yearly=49000))
