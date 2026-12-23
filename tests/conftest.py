import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.db import Base, make_engine, make_session_factory
from app.deps import get_db
from app.main import app
from app.services import seed_defaults


@pytest.fixture
def s():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as session:
        seed_defaults(session)
        yield session


@pytest.fixture
def env():
    url = os.getenv("TEST_DATABASE_URL")  # set to a throw-away PostgreSQL database to test on the real thing
    if url:
        engine = make_engine(url)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = make_session_factory(engine)
    with Session() as s:
        seed_defaults(s)
        s.commit()

    def override():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override
    yield TestClient(app), Session
    app.dependency_overrides.clear()
    engine.dispose()
