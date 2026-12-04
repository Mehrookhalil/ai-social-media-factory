"""Minimal SQL migration runner. Applies supabase/migrations/*.sql in order, once each.

Usage:  python -m app.db.migrate
Works against local PostgreSQL and Supabase (same SQL files the Supabase CLI understands).
"""
from __future__ import annotations

import sys

import psycopg

from ..core.config import REPO_DIR, get_settings

MIGRATIONS_DIR = REPO_DIR / "supabase" / "migrations"


def _dsn() -> str:
    url = get_settings().database_url
    return url.replace("postgresql+psycopg://", "postgresql://")


def run(verbose: bool = True) -> list[str]:
    applied: list[str] = []
    with psycopg.connect(_dsn(), autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute("create table if not exists schema_migrations (version text primary key, applied_at timestamptz not null default now())")
            cur.execute("select pg_advisory_xact_lock(724519)")
            cur.execute("select version from schema_migrations")
            done = {r[0] for r in cur.fetchall()}
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if path.name in done:
                    continue
                if verbose:
                    print(f"applying {path.name}")
                cur.execute(path.read_text())
                cur.execute("insert into schema_migrations(version) values (%s)", (path.name,))
                applied.append(path.name)
        conn.commit()
    if verbose:
        print("migrations up to date" if not applied else f"applied {len(applied)} migration(s)")
    return applied


if __name__ == "__main__":
    try:
        run()
    except psycopg.OperationalError as exc:
        print(f"Could not connect to the database: {exc}", file=sys.stderr)
        sys.exit(1)
