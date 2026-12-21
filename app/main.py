import os
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from .billing import SUBSCRIPTION_CHARGES, build_periods, invoice_totals
from .db import Base, make_engine, make_session_factory
from .services import seed_defaults

engine = make_engine()
SessionLocal = make_session_factory(engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # In production the app must use PostgreSQL. A local file would be wiped on every deploy.
    if os.getenv("ENVIRONMENT") == "production" and engine.dialect.name == "sqlite":
        raise RuntimeError("DATABASE_URL is not set: refusing to start with a local SQLite file")
    # Creates any missing tables and the default subscription types and rates.
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        seed_defaults(s)
        s.commit()
    yield


app = FastAPI(title="BKS Members API", lifespan=lifespan)


@app.get("/")
def home():
    return {"service": "BKS Members API", "status": "running", "health": "/health", "docs": "/docs"}


@app.get("/health")
def health():
    try:
        with engine.connect() as c:
            c.execute(text("select 1"))
        ok = True
    except Exception:
        ok = False
    return {"status": "ok" if ok else "database problem", "database": engine.dialect.name}


class PreviewIn(BaseModel):
    start: date
    months: int = Field(ge=1, le=60)
    subscriptions: list[str] = ["membership"]
    anchor_day: int | None = Field(default=None, ge=1, le=31)


@app.post("/billing/preview")
def preview(body: PreviewIn):
    charges = []
    for name in body.subscriptions:
        if name not in SUBSCRIPTION_CHARGES:
            raise HTTPException(422, f"Unknown subscription: {name}")
        charges += SUBSCRIPTION_CHARGES[name]
    periods = build_periods(body.start, body.months, charges, body.anchor_day)
    return {
        "periods": [
            {"start": p.start, "end": p.end, "due_date": p.due_date,
             "lines": [{"name": n, "amount": str(a)} for n, a in p.lines],
             "vat": str(p.vat), "total": str(p.total)}
            for p in periods
        ],
        "totals": {k: str(v) for k, v in invoice_totals(periods).items()},
    }
