"""Sign-up with email verification, sign-in gating, password reset and email settings."""
import re

import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.main import app
from conftest import OUTBOX, email_code, last_email, signup_body

H = {"X-Factory-Client": "web"}


def _no_cooldown(monkeypatch):
    from app.services import email_tokens
    monkeypatch.setattr(email_tokens, "RESEND_COOLDOWN_SEC", 0)


def test_signup_requires_verification_before_login(uid):
    c = TestClient(app)
    email = f"Pro{uid()}@Example.com"
    r = c.post("/api/auth/register", json=signup_body(email, first_name="Sara", last_name="Ali",
                                                      account_type="company", company_name="Acme Media",
                                                      country="ae"), headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["verification_required"] is True
    assert "factory_session" not in c.cookies  # not signed in yet
    assert c.get("/api/auth/me").status_code == 401

    mail = last_email(email)
    assert "verification code" in mail["subject"] and "Sara" in mail["text"]
    assert re.search(r"/verify-email\?token=", mail["html"])

    r = c.post("/api/auth/login", json={"email": email, "password": "correct horse 123"}, headers=H)
    assert r.status_code == 403 and r.json()["code"] == "email_not_verified"

    assert c.post("/api/auth/verify-email", json={"email": email, "code": "000000" if email_code(email) != "000000"
                                                  else "111111"}, headers=H).status_code == 400
    r = c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H)
    assert r.status_code == 200, r.text
    me = c.get("/api/auth/me").json()
    assert me["first_name"] == "Sara" and me["account_type"] == "company" and me["country"] == "AE"
    assert me["company_name"] == "Acme Media" and me["organization"]["name"] == "Acme Media"
    assert me["email_verified"] and me["role"] == "owner" and me["email"] == email.lower()

    # The code is single-use.
    assert c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H).status_code == 400
    c.post("/api/auth/logout", headers=H)
    assert c.post("/api/auth/login", json={"email": email, "password": "correct horse 123"}, headers=H).status_code == 200


def test_verify_by_link(uid):
    c = TestClient(app)
    email = f"link{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    token = re.search(r"token=([\w-]+)", last_email(email)["text"]).group(1)
    assert c.post("/api/auth/verify-email", json={"token": "bogus"}, headers=H).status_code == 400
    assert c.post("/api/auth/verify-email", json={"token": token}, headers=H).status_code == 200
    assert c.get("/api/auth/me").json()["email_verified"] is True
    assert c.post("/api/auth/verify-email", json={"token": token}, headers=H).status_code == 400  # used


def test_wrong_code_attempts_are_limited(uid):
    c = TestClient(app)
    email = f"brute{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    good = email_code(email)
    wrong = "123456" if good != "123456" else "654321"
    for _ in range(5):
        assert c.post("/api/auth/verify-email", json={"email": email, "code": wrong}, headers=H).status_code == 400
    # After 5 wrong tries the code is dead, even the right one.
    assert c.post("/api/auth/verify-email", json={"email": email, "code": good}, headers=H).status_code == 400


def test_resend_replaces_old_code(uid, monkeypatch):
    _no_cooldown(monkeypatch)
    c = TestClient(app)
    email = f"resend{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    first = email_code(email)
    n = len(OUTBOX)
    assert c.post("/api/auth/resend-verification", json={"email": email}, headers=H).status_code == 200
    assert len(OUTBOX) == n + 1
    second = email_code(email)
    if first != second:
        assert c.post("/api/auth/verify-email", json={"email": email, "code": first}, headers=H).status_code == 400
    assert c.post("/api/auth/verify-email", json={"email": email, "code": second}, headers=H).status_code == 200


def test_resend_cooldown(uid):
    c = TestClient(app)
    email = f"cool{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    n = len(OUTBOX)
    assert c.post("/api/auth/resend-verification", json={"email": email}, headers=H).status_code == 200
    assert len(OUTBOX) == n  # too soon: same answer, no new email


def test_no_account_enumeration(uid, monkeypatch):
    _no_cooldown(monkeypatch)
    c = TestClient(app)
    email = f"enum{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H)

    again = TestClient(app).post("/api/auth/register", json=signup_body(email, password="another pass 999"), headers=H)
    fresh = TestClient(app).post("/api/auth/register", json=signup_body(f"new{uid()}@example.com"), headers=H)
    assert again.status_code == fresh.status_code == 200
    assert again.json().keys() == fresh.json().keys()
    assert last_email(email)["subject"] == "You already have an account"
    # The existing password was not changed by the repeated sign-up.
    assert TestClient(app).post("/api/auth/login", json={"email": email, "password": "correct horse 123"},
                                headers=H).status_code == 200

    unknown = c.post("/api/auth/forgot-password", json={"email": f"nobody{uid()}@example.com"}, headers=H)
    known = c.post("/api/auth/forgot-password", json={"email": email}, headers=H)
    assert unknown.status_code == known.status_code == 200 and unknown.json() == known.json()
    r = c.post("/api/auth/login", json={"email": f"nobody{uid()}@example.com", "password": "whatever 12345"}, headers=H)
    assert r.status_code == 401


def test_password_reset_by_code_and_link(uid, monkeypatch):
    _no_cooldown(monkeypatch)
    c = TestClient(app)
    email = f"reset{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H)
    old_session = TestClient(app)
    old_session.cookies.update(c.cookies)
    assert old_session.get("/api/auth/me").status_code == 200

    import time
    time.sleep(1.05)  # session timestamps have 1-second resolution
    assert c.post("/api/auth/forgot-password", json={"email": email}, headers=H).status_code == 200
    mail = last_email(email)
    assert "password reset" in mail["subject"]
    bad = c.post("/api/auth/reset-password", json={"email": email, "code": "999999" if email_code(email) != "999999"
                                                   else "888888", "new_password": "brand new pass 1"}, headers=H)
    assert bad.status_code == 400
    r = c.post("/api/auth/reset-password", json={"email": email, "code": email_code(email),
                                                 "new_password": "brand new pass 1"}, headers=H)
    assert r.status_code == 200, r.text
    assert old_session.get("/api/auth/me").status_code == 401  # other browsers are signed out
    assert c.get("/api/auth/me").status_code == 200
    t = TestClient(app)
    assert t.post("/api/auth/login", json={"email": email, "password": "correct horse 123"}, headers=H).status_code == 401
    assert t.post("/api/auth/login", json={"email": email, "password": "brand new pass 1"}, headers=H).status_code == 200

    # Link flow
    c.post("/api/auth/forgot-password", json={"email": email}, headers=H)
    token = re.search(r"token=([\w-]+)", last_email(email)["text"]).group(1)
    r = c.post("/api/auth/reset-password", json={"token": token, "new_password": "third password 3"}, headers=H)
    assert r.status_code == 200
    assert c.post("/api/auth/reset-password", json={"token": token, "new_password": "fourth password 4"},
                  headers=H).status_code == 400


def test_reset_verifies_unverified_account(uid, monkeypatch):
    _no_cooldown(monkeypatch)
    c = TestClient(app)
    email = f"unv{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    c.post("/api/auth/forgot-password", json={"email": email}, headers=H)
    r = c.post("/api/auth/reset-password", json={"email": email, "code": email_code(email),
                                                 "new_password": "brand new pass 1"}, headers=H)
    assert r.status_code == 200
    assert c.get("/api/auth/me").json()["email_verified"] is True


def test_signup_validation(uid):
    c = TestClient(app)
    email = f"val{uid()}@example.com"
    assert c.post("/api/auth/register", json=signup_body(email, account_type="company"), headers=H).status_code == 422
    assert c.post("/api/auth/register", json=signup_body(email, country="Saudi"), headers=H).status_code == 422
    assert c.post("/api/auth/register", json=signup_body(email, password="short"), headers=H).status_code == 422
    assert c.post("/api/auth/register", json=signup_body(email, first_name=""), headers=H).status_code == 422
    assert c.post("/api/auth/register", json=signup_body(email, first_name="<script>"), headers=H).status_code == 422


def test_signup_blocked_without_email_setup(uid, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "smtp_username", "")
    c = TestClient(app)
    assert c.get("/api/auth/status").json()["email_ready"] is False
    r = c.post("/api/auth/register", json=signup_body(f"nomail{uid()}@example.com"), headers=H)
    assert r.status_code == 503 and "email" in r.json()["detail"]


def test_status_and_email_settings(uid):
    st = TestClient(app).get("/api/auth/status").json()
    assert st["email_ready"] and st["verification_required"]
    c = TestClient(app)
    email = f"owner{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H)
    # A normal workspace owner is not the installation administrator.
    assert c.get("/api/auth/me").json()["is_superadmin"] is False
    assert c.get("/api/auth/email-config").status_code == 403

    from sqlalchemy import update
    from app.db.models import User
    from app.db.session import system_session
    with system_session() as s:
        s.execute(update(User).where(User.email == email).values(is_superadmin=True))
    cfg = c.get("/api/auth/email-config").json()
    assert cfg["active_source"] == "env"
    r = c.put("/api/auth/email-config", json={"username": "me@gmail.com", "password": "abcd efgh ijkl mnop"}, headers=H)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["active_source"] == "dashboard" and out["has_password"] and "password" not in out
    assert out["active_from"] == "me@gmail.com"
    with system_session() as s:
        from app.db.models import SystemSetting
        row = s.get(SystemSetting, "smtp")
        assert "abcd" not in (row.secret_enc or "")  # stored encrypted
    r = c.post("/api/auth/email-config/test", json={}, headers=H)
    assert r.status_code == 200 and last_email(email)["from"] == "me@gmail.com"
    assert c.delete("/api/auth/email-config", headers=H).status_code == 200
    assert c.get("/api/auth/email-config").json()["active_source"] == "env"


def test_email_template_escapes_names():
    from app.services.email import verification_email
    _, _, html_body = verification_email("<b>x</b>", "123456", "http://localhost:3000/verify-email?token=a", 30)
    assert "<b>x</b>" not in html_body and "123456" in html_body


def test_rate_limit_on_code_guessing(uid, monkeypatch):
    monkeypatch.setattr(auth_api.code_limiter, "limit", 3)
    monkeypatch.setattr(auth_api.code_limiter, "hits", type(auth_api.code_limiter.hits)(auth_api.code_limiter.hits.default_factory))
    c = TestClient(app)
    email = f"rl{uid()}@example.com"
    codes = [c.post("/api/auth/verify-email", json={"email": email, "code": "111111"}, headers=H).status_code
             for _ in range(4)]
    assert codes == [400, 400, 400, 429]


def test_first_run_email_setup_is_closed_once_accounts_exist(uid):
    c = TestClient(app)
    c.post("/api/auth/register", json=signup_body(f"exists{uid()}@example.com"), headers=H)
    n = len(OUTBOX)
    r = c.post("/api/auth/setup-email", json={"username": "attacker@gmail.com", "password": "abcdefghijklmnop"}, headers=H)
    assert r.status_code == 403 and len(OUTBOX) == n


def test_first_account_must_verify_too(monkeypatch, uid):
    """Even on a fresh install the first account gets a code; without email set up it is refused."""
    from app.api import auth as a
    monkeypatch.setattr(a, "func", _CountZero(a.func))
    c = TestClient(app)
    email = f"first{uid()}@example.com"
    r = c.post("/api/auth/register", json=signup_body(email), headers=H)
    assert r.status_code == 200 and r.json()["verification_required"] is True
    assert c.get("/api/auth/me").status_code == 401
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "smtp_username", "")
    r = c.post("/api/auth/register", json=signup_body(f"first2{uid()}@example.com"), headers=H)
    assert r.status_code == 503 and "Gmail" in r.json()["detail"]


class _CountZero:
    """Makes `select(func.count())` in the auth module report an empty users table (simulates a fresh install)."""
    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        if name == "count":
            from sqlalchemy import literal
            return lambda *a, **k: literal(0)
        return getattr(self._real, name)
