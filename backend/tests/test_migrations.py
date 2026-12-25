"""Migrations against a real, disposable Postgres.

Skipped unless TEST_POSTGRES_URL is set (CI sets it). The database it names is
wiped. For example:

    docker run --rm -d -p 55432:5432 -e POSTGRES_PASSWORD=test postgres:17-alpine
    TEST_POSTGRES_URL=postgresql://postgres:test@localhost:55432/postgres ./venv/bin/pytest tests/test_migrations.py
"""
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.config import settings

URL = os.environ.get("TEST_POSTGRES_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is not set")


@pytest.fixture
def database(monkeypatch):
    engine = create_engine(URL)
    assert engine.url.host in ("localhost", "127.0.0.1"), "refusing to wipe a remote database"
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    monkeypatch.setattr(settings, "DATABASE_URL", URL)
    yield engine
    engine.dispose()


@pytest.fixture
def config():
    # Not alembic.ini: loading it would reconfigure logging for the whole run.
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent.parent / "migrations"))
    return config


def test_migrations_apply_reverse_and_match_the_models(database, config):
    command.upgrade(config, "head")
    command.check(config)  # fails when a model change has no migration
    command.downgrade(config, "base")
    command.upgrade(config, "head")


def test_every_table_has_row_level_security(database, config):
    command.upgrade(config, "head")
    with database.connect() as connection:
        exposed = connection.execute(text(
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
            "AND relkind IN ('r', 'p') AND NOT relrowsecurity"
        )).scalars().all()
    assert exposed == []
