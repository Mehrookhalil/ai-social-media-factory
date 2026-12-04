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
