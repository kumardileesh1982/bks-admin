from .db import make_engine, make_session_factory

engine = make_engine()
SessionLocal = make_session_factory(engine)


def get_db():
    with SessionLocal() as s:
        yield s
