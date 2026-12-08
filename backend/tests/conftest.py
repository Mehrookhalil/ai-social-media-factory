import os
import uuid

import psycopg
import pytest
from cryptography.fernet import Fernet

ADMIN_DSN = os.environ.get("TEST_ADMIN_DSN", "postgresql://postgres@localhost:5432/postgres")
TEST_DB = os.environ.get("TEST_DB_NAME", "factory_test")

os.environ["DATABASE_URL"] = ADMIN_DSN.rsplit("/", 1)[0] + "/" + TEST_DB
os.environ.setdefault("SECRET_KEY", "test-secret-key-" + "x" * 40)
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
os.environ.setdefault("TTS_AUTO_DOWNLOAD", "false")  # tests must not fetch ~350 MB of voices


@pytest.fixture(scope="session", autouse=True)
def database(tmp_path_factory):
    storage = tmp_path_factory.mktemp("storage")
    os.environ["STORAGE_DIR"] = str(storage)
    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        conn.execute(f'drop database if exists "{TEST_DB}" with (force)')
        conn.execute(f'create database "{TEST_DB}"')
    from app.core.config import get_settings
    get_settings.cache_clear()
    from app.db import migrate
    migrate.run(verbose=False)
    yield
    from app.db.session import get_engine
    get_engine().dispose()


@pytest.fixture
def uid():
    return lambda: uuid.uuid4().hex[:8]


# ---------------------------------------------------------------------------------- outgoing email
# Every test runs with a fake SMTP server configured; messages are captured here instead of sent.
OUTBOX: list[dict] = []


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    from app.core.config import get_settings
    from app.services import email as mail

    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_host", "smtp.test.invalid")
    monkeypatch.setattr(settings, "smtp_username", "factory@test.invalid")
    monkeypatch.setattr(settings, "smtp_password", "app-password")

    def deliver(cfg, to, subject, text, html_body):
        OUTBOX.append({"to": to, "subject": subject, "text": text, "html": html_body, "from": cfg.from_email})

    monkeypatch.setattr(mail, "deliver", deliver)
    # Every TestClient shares one IP; lift the sign-up rate limits (one test checks them explicitly).
    from app.api import auth as auth_api
    for lim in (auth_api.login_limiter, auth_api.signup_limiter, auth_api.code_limiter, auth_api.email_limiter):
        monkeypatch.setattr(lim, "limit", 10_000)
    yield OUTBOX


def last_email(to: str) -> dict:
    return next(m for m in reversed(OUTBOX) if m["to"] == to.lower())


def email_code(to: str) -> str:
    import re
    return re.search(r"\b(\d{6})\b", last_email(to)["text"]).group(1)


def signup_body(email: str, password: str = "correct horse 123", **kw) -> dict:
    return {"first_name": "Test", "last_name": "User", "account_type": "individual", "country": "SA",
            "email": email, "password": password, **kw}


# ---------------------------------------------------------------------------------- plans
# Most tests exercise features, not quotas: give the Free plan room. test_billing.py tests the limits on its
# own plan.
ROOMY = {"videos_per_month": 10_000, "ai_generations_per_month": 10_000, "channels": 100, "social_accounts": 100,
         "team_members": 100, "storage_gb": 10_000, "scheduled_publishing": True, "auto_publishing": True}


@pytest.fixture(autouse=True)
def offline_research(monkeypatch):
    """Tests never reach Wikipedia or YouTube suggestions; a test that needs them stubs them itself."""
    from app.providers import research as free_sources
    from app.services import research

    def offline(*a, **k):
        raise free_sources.SourceUnavailable("offline in tests")
    monkeypatch.setattr(research, "wikipedia", offline)
    monkeypatch.setattr(free_sources, "youtube_suggestions", offline)


@pytest.fixture(autouse=True)
def roomy_free_plan(database):
    from sqlalchemy import update
    from app.db.models import Plan
    from app.db.session import system_session
    with system_session() as s:
        s.execute(update(Plan).where(Plan.id == "free").values(limits=ROOMY))
    yield
