"""Library books (import, search, issue, return) and subscription settings."""
import base64
import re
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from barcode import Code128
from barcode.writer import SVGWriter
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .api_photos import data_url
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


def _due(s: Session, issued_on: date) -> date:
    return issued_on + timedelta(days=int(_setting(s, "library_days", "14")))


def _open_loans(s: Session, *where):
    return s.scalars(select(m.Loan).where(m.Loan.returned_on.is_(None), *where).order_by(m.Loan.issued_on)).all()


def _who(s: Session, loan: m.Loan) -> str:
    if loan.guest_id:
        return "Guest " + s.get(m.LibraryGuest, loan.guest_id).name
    x = s.get(m.Member, loan.member_id)
    return f"{x.member_number} {x.name}"


def _find_book(s: Session, key: str, issued: bool) -> m.Book:
    key = key.strip()
    found = s.scalar(select(m.Book).where(m.Book.barcode == key).with_for_update())
    if found is None:
        copies = s.scalars(select(m.Book).where(func.lower(m.Book.book_no) == key.lower()).with_for_update()).all()
        matching = [b for b in copies if b.issued == issued]
        if issued and len(matching) > 1:
            raise HTTPException(409, "Several copies are out. Scan the barcode.")
        found = next(iter(matching or copies), None)
    if found is None:
        raise HTTPException(404, f"Book not found: {key}")
    if found.issued != issued:
        raise HTTPException(409, f"{found.name}: " + ("not issued" if issued else "already issued"))
    return found


def _borrower(s: Session, q: str, guest: bool) -> dict:
    q = q.strip()
    if len(q) < 3:
        raise HTTPException(422, "Enter at least 3 characters")
    if guest:
        found = s.scalars(select(m.LibraryGuest).where(m.LibraryGuest.refunded_on.is_(None),
                          or_(m.LibraryGuest.mobile == q, m.LibraryGuest.id_number == q))).all()
    else:
        card = s.scalar(select(m.MemberCard).where(m.MemberCard.code == q))
        found = [s.get(m.Member, card.member_id)] if card else s.scalars(select(m.Member).where(
            or_(m.Member.member_number == q, m.Member.old_member_number == q, m.Member.mobile == q))).all()
    if len(found) != 1:
        raise HTTPException(404, "Not found" if not found else "More than one match. Use the member number.")
    x = found[0]
    loans = _open_loans(s, (m.Loan.guest_id if guest else m.Loan.member_id) == x.id)
    return {"id": x.id, "guest": guest, "photo": None if guest else data_url(s, x.id, "member"), "name": x.name, "mobile": x.mobile,
            "old_number": None if guest else x.old_member_number, "status": "active" if guest else x.status,
            "held": len(loans), "limit": int(_setting(s, "library_limit", "3")), "today": today(), "due": _due(s, today()),
            "books": [{"name": s.get(m.Book, l.book_id).name, "due": _due(s, l.issued_on)} for l in loans]}


@router.get("/library/borrower")
def borrower(q: str, guest: bool = False, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    return _borrower(s, q, guest)


@router.get("/library/books")
def books(q: str = "", user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    like = f"%{q.strip()}%"
    found = s.scalars(select(m.Book).where(or_(m.Book.name.ilike(like), m.Book.author.ilike(like), m.Book.barcode.ilike(like),
                                               m.Book.book_no.ilike(like))).order_by(m.Book.name).limit(50)).all()
    return [{"barcode": b.barcode, "book_no": b.book_no, "name": b.name, "author": b.author, "issued": b.issued} for b in found]


@router.get("/library/find")
def find(key: str, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    b = _find_book(s, key, False)
    return {"barcode": b.barcode, "book_no": b.book_no, "name": b.name}


class Issue(BaseModel):
    id: int
    guest: bool = False
    barcodes: list[str] = Field(min_length=1, max_length=20)


@router.post("/library/issue")
def issue(body: Issue, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    x = s.get(m.LibraryGuest if body.guest else m.Member, body.id)
    if x is None or (body.guest and x.refunded_on) or (not body.guest and x.status != "active"):
        raise HTTPException(409, "This borrower cannot take books")
    column = m.Loan.guest_id if body.guest else m.Loan.member_id
    limit = int(_setting(s, "library_limit", "3"))
    if len(_open_loans(s, column == x.id)) + len(set(body.barcodes)) > limit:
        raise HTTPException(409, f"The limit is {limit} books")
    for code in set(body.barcodes):
        b = _find_book(s, code, False)
        b.issued = True
        s.add(m.Loan(book_id=b.id, issued_on=today(), **{column.key: x.id}))
        audit(s, user.username, "book", b.id, "issue")
    s.commit()
    return {"due": _due(s, today())}


class Return(BaseModel):
    key: str


@router.post("/library/return")
def give_back(body: Return, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    b = _find_book(s, body.key, True)
    for loan in _open_loans(s, m.Loan.book_id == b.id):
        loan.returned_on = today()
    b.issued = False
    audit(s, user.username, "book", b.id, "return")
    s.commit()
    return {"name": b.name}


@router.get("/library/overdue")
def overdue(user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    return [{"name": s.get(m.Book, l.book_id).name, "who": _who(s, l), "due": _due(s, l.issued_on),
             "days": (today() - _due(s, l.issued_on)).days}
            for l in _open_loans(s, m.Loan.issued_on < today() - (_due(s, today()) - today()))]


@router.get("/library/history")
def history(id: int, guest: bool = False, user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    column = m.Loan.guest_id if guest else m.Loan.member_id
    return [{"name": s.get(m.Book, l.book_id).name, "issued": l.issued_on, "returned": l.returned_on}
            for l in s.scalars(select(m.Loan).where(column == id).order_by(m.Loan.id.desc()).limit(50))]


class Guest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    mobile: str = Field(min_length=6, max_length=20)
    id_number: str = Field(min_length=4, max_length=30)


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
    if g is None or g.refunded_on or _open_loans(s, m.Loan.guest_id == guest_id):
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


@router.get("/library/labels")
def labels(q: str = "", user: m.User = Depends(require("library.use")), s: Session = Depends(get_db)):
    """Books still without a label, or one book by barcode or number for a reprint."""
    cond = or_(m.Book.barcode == q, m.Book.book_no == q) if q else m.Book.labelled.is_(False)
    out = []
    for b in s.scalars(select(m.Book).where(cond).order_by(m.Book.id).limit(650)):
        svg = BytesIO()
        Code128(b.barcode, writer=SVGWriter()).write(svg, {"write_text": False, "module_height": 8, "quiet_zone": 2})
        out.append({"name": b.name, "book_no": b.book_no, "barcode": b.barcode,
                    "image": "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode()})
    return out


class Printed(BaseModel):
    barcodes: list[str]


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
