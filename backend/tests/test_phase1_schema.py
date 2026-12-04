"""Phase 1: migrations apply, constraints hold and Row Level Security isolates organizations."""
import datetime as dt
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db import migrate
from app.db.models import Channel, Organization, Video
from app.db.session import system_session, tenant_session

EXPECTED = {"users", "organizations", "channels", "social_accounts", "oauth_tokens", "content_topics", "scripts",
            "videos", "thumbnails", "captions", "publishing_jobs", "publishing_history", "analytics",
            "ai_providers", "api_usage", "notifications", "audit_logs", "channel_settings"}


def _two_orgs():
    with system_session() as s:
        a, b = Organization(name="A"), Organization(name="B")
        s.add_all([a, b])
        s.flush()
        s.add_all([Channel(org_id=a.id, name="Fin", niche="finance"), Channel(org_id=b.id, name="Fin", niche="finance")])
        return a.id, b.id


def test_all_required_tables_exist():
    with system_session() as s:
        names = {r[0] for r in s.execute(text("select tablename from pg_tables where schemaname='public'"))}
    assert EXPECTED <= names


def test_migrations_idempotent():
    assert migrate.run(verbose=False) == []


def test_rls_enabled_on_every_tenant_table():
    with system_session() as s:
        rows = s.execute(text("select relname from pg_class c join pg_namespace n on n.oid=c.relnamespace "
                              "where n.nspname='public' and c.relkind='r' and not c.relrowsecurity "
                              "and relname <> 'schema_migrations'")).all()
    assert rows == []


def test_tenant_isolation():
    a, b = _two_orgs()
    with tenant_session(a) as s:
        chans = s.scalars(select(Channel)).all()
        assert {c.org_id for c in chans} == {a}
        assert s.scalars(select(Organization)).one().id == a
        # cannot write into another org
        s.add(Channel(org_id=b, name="sneaky", niche="x"))
        with pytest.raises(Exception):
            s.flush()


def test_no_org_context_sees_nothing():
    _two_orgs()
    with tenant_session(uuid.UUID(int=0)) as s:
        assert s.scalars(select(Channel)).all() == []


def test_duplicate_production_slot_rejected():
    a, _ = _two_orgs()
    with system_session() as s:
        ch = s.scalars(select(Channel).where(Channel.org_id == a)).first()
        day = dt.date(2026, 1, 1)
        s.add(Video(org_id=a, channel_id=ch.id, production_date=day, slot_index=0))
        s.flush()
        s.add(Video(org_id=a, channel_id=ch.id, production_date=day, slot_index=0))
        with pytest.raises(IntegrityError):
            s.flush()
