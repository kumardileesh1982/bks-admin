"""Library books (import, search, issue, return) and subscription settings."""
import re
from datetime import date
from decimal import Decimal
from io import BytesIO

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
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


@router.get("/library/books")
def books(q: str = "", user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    like = f"%{q.strip()}%"
    found = s.scalars(select(m.Book).where(or_(m.Book.name.ilike(like), m.Book.author.ilike(like), m.Book.barcode.ilike(like),
                                               m.Book.book_no.ilike(like))).order_by(m.Book.name).limit(50)).all()
    out = []
    for b in found:
        row = s.execute(select(m.Loan, m.Member).join(m.Member, m.Member.id == m.Loan.member_id)
                        .where(m.Loan.book_id == b.id, m.Loan.returned_on.is_(None))).first()
        out.append({"barcode": b.barcode, "book_no": b.book_no, "name": b.name, "author": b.author, "issued": b.issued,
                    "borrower": f"{row[1].member_number} {row[1].name}" if row else None,
                    "since": row[0].issued_on if row else None})
    return out


class NewBook(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    author: str | None = Field(None, max_length=200)
    book_no: str | None = Field(None, max_length=40)


@router.post("/library/books", status_code=201)
def add_book(body: NewBook, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    b = m.Book(barcode=f"BKS{(s.scalar(select(func.max(m.Book.id))) or 0) + 1:07d}", **body.model_dump())
    s.add(b)
    s.flush()
    audit(s, user.username, "book", b.id, "add")
    s.commit()
    return {"barcode": b.barcode}


class Move(BaseModel):
    barcode: str
    member: str = ""  # member number or card QR, for issue


def _limit(s: Session) -> int:
    row = s.get(m.Setting, "library_limit")
    return int(row.value) if row else 3


@router.post("/library/{action}")
def move(action: str, body: Move, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    b = s.scalar(select(m.Book).where(m.Book.barcode == body.barcode.strip()).with_for_update())
    if b is None or action not in ("issue", "return"):
        raise HTTPException(404, "Book not found")
    if action == "return":
        loan = s.scalar(select(m.Loan).where(m.Loan.book_id == b.id, m.Loan.returned_on.is_(None)))
        if not b.issued:
            raise HTTPException(409, "This book is not issued")
        if loan:
            loan.returned_on = today()
        b.issued = False
    else:
        key = body.member.strip()
        card = s.scalar(select(m.MemberCard).where(m.MemberCard.code == key))
        member = s.get(m.Member, card.member_id) if card else get_member(s, key)
        if member.status != "active":
            raise HTTPException(409, "This member is " + member.status.replace("_", " "))
        if b.issued:
            raise HTTPException(409, "This book is already issued")
        held = s.scalar(select(func.count(m.Loan.id)).where(m.Loan.member_id == member.id, m.Loan.returned_on.is_(None)))
        if held >= _limit(s):
            raise HTTPException(409, f"This member already has {held} books")
        s.add(m.Loan(book_id=b.id, member_id=member.id, issued_on=today()))
        b.issued = True
    audit(s, user.username, "book", b.id, action)
    s.commit()
    return {"ok": True, "name": b.name}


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
