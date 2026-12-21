from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from app import models as m
from app.db import Base
from app.migrate import run_migrations


def test_fresh_database_gets_every_table_and_can_run_twice(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    run_migrations()
    run_migrations()
    names = set(inspect(create_engine(url)).get_table_names())
    assert {"members", "payments", "audit_log", "users", "alembic_version"} <= names


def test_existing_deployment_keeps_its_data(tmp_path, monkeypatch):
    """The Render database was made before migrations existed, and has no users table."""
    url = f"sqlite:///{tmp_path / 'old.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    engine = create_engine(url)
    Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if t.name != "users"])
    with Session(engine) as s:
        s.add(m.Member(member_number="10001", name="Existing Member"))
        s.commit()
    run_migrations()
    assert "users" in inspect(create_engine(url)).get_table_names()
    with Session(create_engine(url)) as s:
        assert s.scalar(select(m.Member.name)) == "Existing Member"
        assert s.execute(text("select version_num from alembic_version")).scalar() == "0002"
