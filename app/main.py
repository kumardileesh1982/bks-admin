import os
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime

from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from . import models as m
from .api_access import router as access_router
from .api_admin import router as admin_router
from .api_approvals import router as approvals_router
from .api_cards import router as cards_router
from .api_groups import router as groups_router
from .api_billing import router as billing_router
from .api_desks import router as desks_router
from .api_details import router as details_router
from .api_events import router as events_router
from .api_export import router as export_router
from .api_family import router as family_router
from .api_lending import router as lending_router
from .api_library import router as library_router
from .api_search import router as search_router
from .jobs import router as jobs_router
from .api_import import router as import_router
from .api_ledgers import router as ledgers_router, seed_ledgers
from .api_lists import router as lists_router, seed_lists
from .api_messages import router as messages_router
from .api_offers import router as offers_router
from .api_screens import router as screens_router
from .api_tally import router as tally_router
from .api_me import router as me_router
from .api_my_details import router as my_details_router
from .api_office import router as office_router
from .api_online_pay import router as online_pay_router
from .api_members import router as members_router
from .api_photos import router as photos_router
from .api_receipts import router as receipts_router
from .api_tools import router as tools_router
from .auth import require, router as auth_router
from .billing import SUBSCRIPTION_CHARGES, build_periods, invoice_totals
from .deps import SessionLocal, engine
from .groups import seed_groups
from .messaging import worker
from .migrate import run_migrations
from .numbers import allocate
from .security import hash_password
from .wifi.api import router as wifi_router
from .wifi.service import worker as wifi_worker
from .services import audit, seed_defaults


def bootstrap_admin(s):
    """First start only: create the admin from INITIAL_ADMIN_PASSWORD. The admin must change it at first login."""
    password = os.getenv("INITIAL_ADMIN_PASSWORD")
    if password and s.scalar(select(m.User)) is None:
        name = os.getenv("INITIAL_ADMIN_USERNAME", "admin").strip().lower()
        u = m.User(username=name, full_name="Administrator", role="admin", password_hash=hash_password(password),
                   must_change_password=True)
        s.add(u)
        s.flush()
        audit(s, "system", "user", u.id, "bootstrap_admin")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # In production the app must use PostgreSQL. A local file would be wiped on every deploy.
    if os.getenv("ENVIRONMENT") == "production" and engine.dialect.name == "sqlite":
        raise RuntimeError("DATABASE_URL is not set: refusing to start with a local SQLite file")
    run_migrations()  # creates or updates tables safely
    with SessionLocal() as s:
        seed_defaults(s)
        seed_lists(s)
        seed_ledgers(s)
        seed_groups(s)
        n = allocate(s)
        if n:
            audit(s, "system", "system", 0, "family_numbers", after={"given": n})
        bootstrap_admin(s)
        s.commit()
    stop = threading.Event()
    threading.Thread(target=worker, args=(SessionLocal, lambda: datetime.now(ZoneInfo("Asia/Bahrain")), stop), daemon=True).start()
    threading.Thread(target=wifi_worker, args=(SessionLocal, stop), daemon=True).start()
    yield
    stop.set()


production = os.getenv("ENVIRONMENT") == "production"
app = FastAPI(title="BKS Members API", lifespan=lifespan,
              docs_url=None if production else "/docs", redoc_url=None, openapi_url=None if production else "/openapi.json")
app.include_router(auth_router)
app.include_router(search_router)  # before members_router: /members/find is not a member number
app.include_router(members_router)
app.include_router(admin_router)
app.include_router(groups_router)
app.include_router(approvals_router)
app.include_router(cards_router)
app.include_router(details_router)
app.include_router(tools_router)
app.include_router(billing_router)
app.include_router(receipts_router)
app.include_router(desks_router)
app.include_router(offers_router)
app.include_router(events_router)
app.include_router(lists_router)
app.include_router(messages_router)
app.include_router(ledgers_router)
app.include_router(import_router)
app.include_router(jobs_router)
app.include_router(tally_router)
app.include_router(screens_router)
app.include_router(access_router)
app.include_router(office_router)
app.include_router(library_router)
app.include_router(lending_router)
app.include_router(family_router)
app.include_router(export_router)
app.include_router(me_router)
app.include_router(online_pay_router)
app.include_router(my_details_router)
app.include_router(photos_router)
app.include_router(wifi_router)


@app.middleware("http")
async def headers(request, call_next):
    res = await call_next(request)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "SAMEORIGIN" if request.url.path == "/static/slides.html" else "DENY"  # a hall screen of a chosen size is drawn inside its own page
    res.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/static/"):
        res.headers["Cache-Control"] = "no-cache"  # browsers check for a new version, so an update shows at once
    elif "Cache-Control" not in res.headers:
        res.headers["Cache-Control"] = "no-store"  # member data is not kept in the browser
    return res


STATIC = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/app", include_in_schema=False)
def member_app():
    """A short address for the BKS Elite app."""
    return RedirectResponse("/static/me.html")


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


@app.post("/billing/preview", dependencies=[Depends(require("members.view"))])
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
