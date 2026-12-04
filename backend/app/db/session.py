"""Database engine and session helpers.

Two kinds of sessions:
* tenant_session(org_id, user_id): switches to the restricted `factory_app` role and sets the
  RLS context. All API requests use this, so PostgreSQL enforces tenant isolation.
* system_session(): table-owner session for migrations, login lookup and background workers
  (workers always filter by org_id explicitly and re-enter tenant scope for user-facing writes).
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..core.config import get_settings


def _normalize(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


@lru_cache
def get_engine() -> Engine:
    return create_engine(_normalize(get_settings().database_url), pool_pre_ping=True, pool_size=10,
                         max_overflow=10, future=True)


@lru_cache
def _factory() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


def _apply_tenant(session: Session, org_id: uuid.UUID | str, user_id: uuid.UUID | str | None) -> None:
    session.execute(text("SET LOCAL ROLE factory_app"))
    session.execute(text("select set_config('app.current_org_id', :o, true)"), {"o": str(org_id)})
    session.execute(text("select set_config('app.current_user_id', :u, true)"), {"u": str(user_id or "")})


@contextmanager
def tenant_session(org_id: uuid.UUID | str, user_id: uuid.UUID | str | None = None) -> Iterator[Session]:
    session: Session = _factory()()
    try:
        with session.begin():
            _apply_tenant(session, org_id, user_id)
            yield session
    finally:
        session.close()


@contextmanager
def system_session() -> Iterator[Session]:
    session: Session = _factory()()
    try:
        with session.begin():
            yield session
    finally:
        session.close()


def reapply_tenant(session: Session, org_id, user_id=None) -> None:
    """Re-apply SET LOCAL context after an intermediate commit inside a tenant session."""
    _apply_tenant(session, org_id, user_id)
