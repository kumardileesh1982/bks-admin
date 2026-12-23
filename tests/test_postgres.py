"""Runs only when TEST_DATABASE_URL is set. SQLite does not notice tables made in the wrong order; PostgreSQL does."""
import os

import pytest
from sqlalchemy import inspect, text

from app.db import Base, make_engine
from app.migrate import run_migrations

URL = os.getenv("TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="needs PostgreSQL")
def test_an_empty_postgresql_database_can_be_set_up(monkeypatch):
    engine = make_engine(URL)
    with engine.begin() as c:
        c.execute(text("drop schema public cascade"))
        c.execute(text("create schema public"))
    monkeypatch.setenv("DATABASE_URL", URL)
    run_migrations()
    assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())
    engine.dispose()
