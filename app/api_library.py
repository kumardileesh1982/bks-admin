"""Library books (import, add), guests, and subscription settings. The desk itself is in api_lending.py."""
import re
from datetime import date
from decimal import Decimal
from io import BytesIO

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import get_member, today
from .auth import require
from .deps import get_db
from .importer import _txt
from .services import BillingError, add_subscription, audit

router = APIRouter()


@router.post("/library/import")
def import_books(file: UploadFile = File(...), user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    try:
        rows = load_workbook(BytesIO(file.file.read(20 * 1024 * 1024)), read_only=True, data_only=True).active.iter_rows(values_only=True)
        head = [str(c).strip().lower() for c in next(rows)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    if not {"barcode", "name"} <= set(head):
        raise HTTPException(422, "The file needs Barcode and Name columns")
    seen = set(s.scalars(select(m.Book.barcode)))
    added = skipped = 0
    for row in rows:
        r = dict(zip(head, row))
        code, name = _txt(r.get("barcode")), _txt(r.get("name"))
        if not code or not name or code in seen:
            skipped += 1
            continue
        seen.add(code)
        cut = lambda k, n: (_txt(r.get(k)) or "")[:n] or None
        s.add(m.Book(barcode=code[:40], name=name[:300], book_no=cut("book no", 40), author=cut("author", 200),
                     category=cut("category", 100), publisher=cut("publisher", 200),
                     issued=(_txt(r.get("state")) or "").lower() == "issued"))
        added += 1
    audit(s, user.username, "system", 0, "import_books", after={"added": added})
    s.commit()
    return {"added": added, "skipped": skipped}


def _setting(s: Session, key: str, default: str) -> str:
    row = s.get(m.Setting, key)
    return row.value if row else default


class Guest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    mobile: str = Field(min_length=6, max_length=20)
    id_number: str = Field(min_length=4, max_length=30)


@router.get("/library/guests")
def guests(user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    out = dict(s.execute(select(m.Loan.guest_id, func.count()).where(m.Loan.returned_on.is_(None), m.Loan.guest_id.is_not(None))
                         .group_by(m.Loan.guest_id)).all())
    return [{"id": g.id, "number": f"G-{g.id:04d}", "name": g.name, "mobile": g.mobile, "joined": g.joined_on, "deposit": f"{g.deposit:.3f}",
             "books": out.get(g.id, 0), "ended": g.refunded_on} for g in s.scalars(select(m.LibraryGuest).order_by(m.LibraryGuest.id.desc()))]


@router.post("/library/guests", status_code=201)
def add_guest(body: Guest, user: m.User = Depends(require("library.guest_create")), s: Session = Depends(get_db)):
    if s.scalar(select(m.LibraryGuest.id).where(m.LibraryGuest.refunded_on.is_(None), m.LibraryGuest.id_number == body.id_number)):
        raise HTTPException(409, "This ID number is already a guest")
    g = m.LibraryGuest(**body.model_dump(), deposit=Decimal(_setting(s, "library_deposit", "25.000")), joined_on=today())
    s.add(g)
    s.flush()
    audit(s, user.username, "library_guest", g.id, "add", after={"deposit": str(g.deposit)})
    s.commit()
    return {"id": g.id, "deposit": f"{g.deposit:.3f}"}


@router.post("/library/guests/{guest_id}/end")
def end_guest(guest_id: int, user: m.User = Depends(require("library.guest_create")), s: Session = Depends(get_db)):
    g = s.get(m.LibraryGuest, guest_id)
    if g is None or g.refunded_on or s.scalar(select(m.Loan.id).where(m.Loan.guest_id == guest_id, m.Loan.returned_on.is_(None)).limit(1)):
        raise HTTPException(409, "Return all books first")
    g.refunded_on = today()
    audit(s, user.username, "library_guest", g.id, "refund", after={"deposit": str(g.deposit)})
    s.commit()
    return {"refund": f"{g.deposit:.3f}"}


class NewBook(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    author: str | None = Field(None, max_length=200)
    category: str | None = Field(None, max_length=100)
    publisher: str | None = Field(None, max_length=200)
    book_no: str | None = Field(None, max_length=40)
    copies: int = Field(1, ge=1, le=50)


@router.post("/library/books", status_code=201)
def add_book(body: NewBook, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    last = s.scalar(select(func.max(m.Book.id))) or 0
    made = [m.Book(barcode=f"BKS{last + n:07d}", labelled=False, **body.model_dump(exclude={"copies"}))
            for n in range(1, body.copies + 1)]
    s.add_all(made)
    s.flush()
    audit(s, user.username, "book", made[0].id, "add", after={"copies": body.copies})
    s.commit()
    return {"barcodes": [b.barcode for b in made]}


class Printed(BaseModel):
    barcodes: list[str] = Field(max_length=20000)


@router.post("/library/labels/printed")
def printed(body: Printed, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    for b in s.scalars(select(m.Book).where(m.Book.barcode.in_(body.barcodes))):
        b.labelled = True
    s.commit()
    return {"ok": True}


@router.get("/settings/subscriptions")
def subscriptions(user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    return [{"code": t.code, "name": t.name, "requires_membership": t.requires_membership,
             "charges": [{"name": c.name, "rates": [{"rate": f"{r.monthly_rate:.3f}", "from": r.valid_from} for r in c.rates]}
                         for c in t.charges]}
            for t in s.scalars(select(m.SubscriptionType).order_by(m.SubscriptionType.id))]


class Rate(BaseModel):
    subscription: str = Field(min_length=2, max_length=100)
    charge: str = Field(min_length=2, max_length=100)
    monthly_rate: Decimal = Field(ge=0, le=10000, decimal_places=3)
    valid_from: date


@router.post("/settings/rates")
def set_rate(body: Rate, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    """Add a subscription or charge if new, and set its monthly rate from a date."""
    name = body.subscription.strip()
    t = s.scalar(select(m.SubscriptionType).where(func.lower(m.SubscriptionType.name) == name.lower()))
    if t is None:
        code = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30]
        t = m.SubscriptionType(code=code, name=name, requires_membership=True)
        s.add(t)
    charge = next((c for c in t.charges if c.name.lower() == body.charge.strip().lower()), None)
    if charge is None:
        charge = m.ChargeType(name=body.charge.strip(), sort=len(t.charges))
        t.charges.append(charge)
    rate = next((r for r in charge.rates if r.valid_from == body.valid_from), None)
    if rate:
        rate.monthly_rate = body.monthly_rate
    else:
        charge.rates.append(m.ChargeRate(monthly_rate=body.monthly_rate, valid_from=body.valid_from))
    s.flush()
    audit(s, user.username, "subscription_type", t.id, "rate",
          after={"charge": charge.name, "rate": str(body.monthly_rate), "from": str(body.valid_from)})
    s.commit()
    return {"code": t.code}


class Join(BaseModel):
    subscription: str
    start: date
    person: str = Field("", max_length=200)


@router.post("/members/{member_number}/subscriptions", status_code=201)
def join(member_number: str, body: Join, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    if any(x.type.code == body.subscription and x.person.lower() == body.person.strip().lower() for x in member.subscriptions):
        raise HTTPException(409, "The member already has this subscription")
    try:
        add_subscription(s, member, body.subscription, body.start, user.username, person=body.person.strip())
    except BillingError as e:
        raise HTTPException(409, str(e))
    s.commit()
    return {"ok": True}
