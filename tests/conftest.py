import pytest

from app.db import Base, make_engine, make_session_factory
from app.services import seed_defaults


@pytest.fixture
def s():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as session:
        seed_defaults(session)
        yield session
