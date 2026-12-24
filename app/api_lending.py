"""The library desk: find people and books, issue, return, receipts, transactions and reports."""
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from . import mailer, models as m
from .api_access import _utc, excel
from .api_library import _setting
from .api_members import today
from .api_photos import data_url
from .auth import require
from .deps import get_db
from .messaging import note_sent, number, write
from .services import apply_expired_holds, audit

router = APIRouter(prefix="/library")
DESK = require("library.use")
BAHRAIN = ZoneInfo("Asia/Bahrain")
OPEN = m.Loan.returned_on.is_(None)


# ---- people --------------------------------------------------------------
def _digits(q: str) -> str:
    return "".join(c for c in q if c.isdigit())


@router.get("/people")
def people(q: str, guest: bool | None = None, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    """Names while typing. `guest` empty looks in both lists."""
    q, out = q.strip(), []
    if len(q) < 2:
        return out
    like, digits = f"%{q}%", _digits(q)
    if guest is not True:
        cond = [m.Member.member_number.like(q + "%"), m.Member.old_member_number.ilike(q + "%"), m.Member.name.ilike(like)]
        if len(digits) >= 4:
            cond.append(m.Member.mobile.like(f"%{digits}%"))
        out += [{"id": r.id, "guest": False, "number": r.member_number, "old": r.old_member_number, "name": r.name, "mobile": r.mobile, "status": r.status}
                for r in s.scalars(select(m.Member).where(or_(*cond)).order_by(m.Member.name).limit(8))]
    if guest is not False:
        cond = [m.LibraryGuest.name.ilike(like), m.LibraryGuest.mobile.like(like), m.LibraryGuest.id_number == q]
        if q.upper().startswith("G") and digits:
            cond.append(m.LibraryGuest.id == int(digits[:9]))
        out += [{"id": r.id, "guest": True, "number": f"G-{r.id:04d}", "old": None, "name": r.name, "mobile": r.mobile, "status": "active"}
                for r in s.scalars(select(m.LibraryGuest).where(m.LibraryGuest.refunded_on.is_(None), or_(*cond)).order_by(m.LibraryGuest.name).limit(8))]
    return out[:8]


def _line(b: m.Book, l: m.Loan) -> dict:
    return {"barcode": b.barcode, "book_no": b.book_no, "name": b.name, "issued": str(l.issued_on), "due": str(l.due_on),
            "late": max((today() - l.due_on).days, 0)}


def _in_hand(s: Session, guest: bool, id: int) -> list[dict]:
    column = m.Loan.guest_id if guest else m.Loan.member_id
    rows = s.execute(select(m.Book, m.Loan).join(m.Loan, m.Loan.book_id == m.Book.id).where(OPEN, column == id).order_by(m.Loan.due_on, m.Loan.id))
    return [_line(b, l) for b, l in rows]


def _borrower(s: Session, guest: bool, id: int, lock: bool = False):
    x = s.get(m.LibraryGuest if guest else m.Member, id, with_for_update=lock, populate_existing=lock)
    if x is None or guest and x.refunded_on:
        raise HTTPException(404, "Borrower not found")
    return x


def _person(s: Session, guest: bool, id: int, photo: bool = True) -> dict:
    x = _borrower(s, guest, id)
    return {"id": x.id, "guest": guest, "number": f"G-{x.id:04d}" if guest else x.member_number, "old": None if guest else x.old_member_number,
            "name": x.name, "mobile": x.mobile, "email": None if guest else x.email, "status": "active" if guest else x.status,
            "photo": None if guest or not photo else data_url(s, x.id, "member"), "loans": _in_hand(s, guest, id),
            "limit": int(_setting(s, "library_limit", "3")), "days": int(_setting(s, "library_days", "14")), "today": today()}


@router.get("/person")
def person(id: int, guest: bool = False, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    if apply_expired_holds(s, today()):
        s.commit()
    return _person(s, guest, id)


@router.get("/scan-person")
def scan_person(code: str, guest: bool | None = None, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    """An exact match: card QR (also a family card), member number, old number, mobile, or guest number."""
    code, digits = code.strip(), _digits(code)
    if guest is not True:
        card = s.scalar(select(m.MemberCard.member_id).where(m.MemberCard.code == code)) or s.scalar(
            select(m.FamilyMember.member_id).where(m.FamilyMember.code == code, m.FamilyMember.active))
        if card:
            return _person(s, False, card)
        tries = [m.Member.member_number == code, func.lower(m.Member.old_member_number) == code.lower()]
        if len(digits) >= 8:
            tries.append(m.Member.mobile.like("%" + digits))
        for cond in tries:
            found = s.scalars(select(m.Member.id).where(cond).limit(2)).all()
            if len(found) == 1:
                return _person(s, False, found[0])
    if guest is not False:
        cond = m.LibraryGuest.id == int(digits[:9]) if code.upper().startswith("G") and digits else or_(
            m.LibraryGuest.mobile == code, m.LibraryGuest.id_number == code)
        found = s.scalars(select(m.LibraryGuest.id).where(m.LibraryGuest.refunded_on.is_(None), cond).limit(2)).all()
        if len(found) == 1:
            return _person(s, True, found[0])
    raise HTTPException(404, "No match found")


@router.get("/history")
def history(id: int, guest: bool = False, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    column = m.Loan.guest_id if guest else m.Loan.member_id
    rows = s.execute(select(m.Book, m.Loan).join(m.Loan, m.Loan.book_id == m.Book.id).where(column == id).order_by(m.Loan.id.desc()).limit(200))
    return [{**_line(b, l), "returned": l.returned_on} for b, l in rows]


# ---- books ---------------------------------------------------------------
def _filter(q: str, category: str, status: str, label: str):
    cond = [or_(*(c.ilike(f"%{w}%") for c in (m.Book.name, m.Book.author, m.Book.book_no, m.Book.barcode))) for w in q.split()[:8]]
    if category:
        cond.append(m.Book.category.is_(None) if category == "-" else m.Book.category == category)
    if status in ("available", "issued"):
        cond.append(m.Book.issued.is_(status == "issued"))
    if label in ("yes", "no"):
        cond.append(m.Book.labelled.is_(label == "yes"))
    return and_(True, *cond)


def _book(b: m.Book, due: date | None) -> dict:
    return {"barcode": b.barcode, "book_no": b.book_no, "name": b.name, "author": b.author, "category": b.category, "publisher": b.publisher,
            "issued": b.issued, "due": due, "late": bool(due and due < today()), "labelled": b.labelled}


def _books(where):
    return (select(m.Book, m.Loan.due_on).outerjoin(m.Loan, and_(m.Loan.book_id == m.Book.id, OPEN)).where(where)
            .order_by(m.Book.name, m.Book.barcode))


@router.get("/catalogue")
def catalogue(q: str = "", category: str = "", status: str = "", label: str = "", page: int = 0, size: int = 12,
              user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    where, size = _filter(q, category, status, label), min(max(size, 1), 50)
    return {"total": s.scalar(select(func.count()).select_from(m.Book).where(where)),
            "rows": [_book(b, due) for b, due in s.execute(_books(where).offset(max(page, 0) * size).limit(size))]}


@router.get("/catalogue/barcodes")
def barcodes(q: str = "", category: str = "", status: str = "", label: str = "", user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    return s.scalars(select(m.Book.barcode).where(_filter(q, category, status, label)).order_by(m.Book.name, m.Book.barcode)).all()


@router.get("/catalogue/summary")
def summary(user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    count = lambda *w: s.scalar(select(func.count()).select_from(m.Book).where(*w))
    return {"days": int(_setting(s, "library_days", "14")), "limit": int(_setting(s, "library_limit", "3")), "deposit": _setting(s, "library_deposit", "25.000"),
            "copies": count(), "titles": s.scalar(select(func.count(func.distinct(func.coalesce(m.Book.book_no, m.Book.name))))),
            "issued": count(m.Book.issued), "no_label": count(m.Book.labelled.is_(False)),
            "categories": [{"name": c, "count": n} for c, n in s.execute(select(m.Book.category, func.count()).group_by(m.Book.category).order_by(m.Book.category))]}


class Pick(BaseModel):
    barcodes: list[str] = Field(max_length=100000)


def _picked(s: Session, wanted: list[str]) -> list[tuple]:
    keep = set(wanted)
    if len(keep) <= 500:
        return list(s.execute(_books(m.Book.barcode.in_(keep))))
    return [r for r in s.execute(_books(and_(True))) if r[0].barcode in keep]


@router.post("/catalogue/details")
def details(body: Pick, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    """The chosen books, for the barcode labels."""
    return [{"barcode": b.barcode, "book_no": b.book_no, "name": b.name} for b, _ in _picked(s, body.barcodes)]


@router.post("/catalogue/export")
def export(body: Pick, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    rows = [[b.name, b.book_no, b.barcode, b.author, b.category, b.publisher, "Issued" if b.issued else "Available", due] for b, due in _picked(s, body.barcodes)]
    audit(s, user.username, "system", 0, "export_books", after={"rows": len(rows)})
    s.commit()
    return excel(["Book name", "Book no.", "Barcode", "Author", "Category", "Publisher", "Status", "Due date"], rows)


@router.get("/match")
def match(key: str, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    """What a scan or a typed number means: one barcode, or every copy with that book number."""
    key = key.strip().lower()
    exact = s.execute(_books(func.lower(m.Book.barcode) == key)).all()
    return [_book(b, due) for b, due in exact or s.execute(_books(func.lower(m.Book.book_no) == key).limit(50))]


def _get_book(s: Session, barcode: str, lock: bool = False) -> m.Book:
    q = select(m.Book).where(m.Book.barcode == barcode)
    b = s.scalar(q.with_for_update().execution_options(populate_existing=True) if lock else q)
    if b is None:
        raise HTTPException(404, f"Book not found: {barcode}")
    return b


def _names(s: Session, loans) -> dict[tuple, dict]:
    """Borrower of each loan, read together: (guest, id) to number, name and mobile."""
    members, guests = {l.member_id for l in loans if l.member_id}, {l.guest_id for l in loans if l.guest_id}
    pick = lambda table, ids: s.scalars(select(table).where(table.id.in_(ids)) if len(ids) <= 500 else select(table)).all() if ids else []
    out = {(False, x.id): {"number": x.member_number, "name": x.name, "mobile": x.mobile or ""} for x in pick(m.Member, members)}
    out.update({(True, x.id): {"number": f"G-{x.id:04d}", "name": x.name, "mobile": x.mobile} for x in pick(m.LibraryGuest, guests)})
    return out


def _who(names: dict, l) -> dict:
    return names[(True, l.guest_id) if l.guest_id else (False, l.member_id)]


@router.get("/book")
def book(barcode: str, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    b = _get_book(s, barcode)
    loans = s.scalars(select(m.Loan).where(m.Loan.book_id == b.id).order_by(m.Loan.id.desc()).limit(100)).all()
    names = _names(s, loans)
    return {**_book(b, next((l.due_on for l in loans if l.returned_on is None), None)),
            "loans": [{**_who(names, l), "issued": l.issued_on, "due": l.due_on, "returned": l.returned_on} for l in loans]}


@router.get("/on-loan")
def on_loan(barcode: str, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    """Who has this book. Used when a returned book is scanned first."""
    b = _get_book(s, barcode)
    l = s.scalar(select(m.Loan).where(m.Loan.book_id == b.id, OPEN))
    if l is None:
        return {"person": None, "issued": b.issued, "name": b.name}
    return {"person": _person(s, bool(l.guest_id), l.guest_id or l.member_id), "issued": True, "name": b.name}


# ---- issue and return ----------------------------------------------------
class Borrower(BaseModel):
    id: int
    guest: bool = False
    barcodes: list[str] = Field(min_length=1, max_length=50)


class Issue(Borrower):
    issued_on: date | None = None
    due_on: date | None = None


def _receipt(s: Session, r: m.LibraryReceipt) -> dict:
    x = s.get(m.LibraryGuest, r.guest_id) if r.guest_id else s.get(m.Member, r.member_id)
    return {"no": r.number, "kind": r.kind, "day": r.day, "time": _utc(r.at).astimezone(BAHRAIN).strftime("%H:%M"), "guest": bool(r.guest_id),
            "name": x.name, "number": f"G-{x.id:04d}" if r.guest_id else x.member_number, "mobile": x.mobile or "", "old": "" if r.guest_id else x.old_member_number or "",
            "email": "" if r.guest_id else x.email or "", "by": r.created_by, "lines": r.lines, "left": r.left, "can_email": bool(mailer.ready() and number(s, f"msg_{r.kind}_on") and number(s, "msg_email_on"))}


def _save_receipt(s: Session, kind: str, body: Borrower, day: date, lines: list[dict], user: m.User) -> dict:
    s.flush()
    r = m.LibraryReceipt(kind=kind, day=day, guest_id=body.id if body.guest else None, member_id=None if body.guest else body.id,
                         created_by=user.username, lines=lines, left=_in_hand(s, body.guest, body.id))
    s.add(r)
    s.flush()
    audit(s, user.username, "library_receipt", r.id, kind, after={"number": r.number, "books": len(lines)})
    s.commit()
    return _receipt(s, r)


@router.post("/issue")
def issue(body: Issue, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    x = _borrower(s, body.guest, body.id, lock=True)
    if not body.guest and x.status != "active":
        raise HTTPException(409, "This membership is on hold. Books cannot be issued." if x.status == "on_hold" else "This member has left. Books cannot be issued.")
    day = body.issued_on or today()
    due = body.due_on or day + timedelta(days=int(_setting(s, "library_days", "14")))
    if day > today() or due < day:
        raise HTTPException(422, "Check the issued date and the due date")
    limit, codes = int(_setting(s, "library_limit", "3")), sorted(set(body.barcodes))
    if len(_in_hand(s, body.guest, body.id)) + len(codes) > limit:
        raise HTTPException(409, f"Limit reached: {limit} books per person")
    lines = []
    for code in codes:
        b = _get_book(s, code, lock=True)
        if b.issued:
            raise HTTPException(409, f"{b.name} is already issued")
        b.issued = True
        l = m.Loan(book_id=b.id, issued_on=day, due_on=due, guest_id=body.id if body.guest else None, member_id=None if body.guest else body.id)
        s.add(l)
        lines.append(_line(b, l))
    return _save_receipt(s, "issue", body, day, lines, user)


@router.post("/return")
def give_back(body: Borrower, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    _borrower(s, body.guest, body.id, lock=True)
    column, lines = m.Loan.guest_id if body.guest else m.Loan.member_id, []
    for code in sorted(set(body.barcodes)):
        b = _get_book(s, code, lock=True)
        l = s.scalar(select(m.Loan).where(m.Loan.book_id == b.id, OPEN, column == body.id))
        if l is None:
            raise HTTPException(409, f"{b.name} is not with this person")
        lines.append(_line(b, l))
        l.returned_on, b.issued = today(), False
    return _save_receipt(s, "return", body, today(), lines, user)


@router.post("/found")
def found(body: Pick, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    """A book the old software marked as issued, without telling us to whom: put it back on the shelf."""
    for code in body.barcodes:
        b = _get_book(s, code, lock=True)
        if s.scalar(select(m.Loan.id).where(m.Loan.book_id == b.id, OPEN).limit(1)):
            raise HTTPException(409, f"{b.name} has a borrower. Use Return.")
        b.issued = False
        audit(s, user.username, "book", b.id, "found")
    s.commit()
    return {"ok": True}


# ---- receipts and transactions -------------------------------------------
def _by_number(s: Session, no: str) -> m.LibraryReceipt:
    digits = _digits(no)
    r = s.get(m.LibraryReceipt, int(digits[:9])) if digits else None
    if r is None:
        raise HTTPException(404, "Receipt not found")
    return r


@router.get("/receipts/{no}")
def receipt(no: str, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    return _receipt(s, _by_number(s, no))


class Mail(BaseModel):
    to: str = Field(max_length=200, pattern=r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


@router.post("/receipts/{no}/email")
def email(no: str, body: Mail, tasks: BackgroundTasks, user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    if not mailer.ready():
        raise HTTPException(409, "Email is not set up yet")
    r = _by_number(s, no)
    x, issue_ = _receipt(s, r), r.kind == "issue"
    show = lambda d: date.fromisoformat(str(d)).strftime("%d/%m/%Y")
    lines = [f"{i}. {l['name']} (Book no. {l['book_no'] or l['barcode']}) - " + (f"return by {show(l['due'])}" if issue_ else f"returned, {l['late']} days late" if l["late"] else "returned")
             for i, l in enumerate(x["lines"], start=1)]
    end = ("Please return the books on or before the due date." if issue_ else
           "Still with you: " + ", ".join(f"{l['name']} (due {show(l['due'])})" for l in x["left"]) if x["left"] else "Thank you. No books are pending.")
    if not number(s, f"msg_{r.kind}_on") or not number(s, "msg_email_on"):
        raise HTTPException(409, "This email is switched off in Messages")
    subject, text = write(s, r.kind, {"name": x["name"], "number": x["number"], "receipt": x["no"], "date": show(r.day), "books": "\n".join(lines), "left": end})
    tasks.add_task(mailer.send, body.to, subject, text)
    note_sent(s, "library", body.to, user.username, r.member_id, today())
    audit(s, user.username, "library_receipt", r.id, "email")
    s.commit()
    return {"ok": True}


@router.get("/transactions")
def transactions(q: str = "", kind: str = "", day_from: date | None = None, day_to: date | None = None,
                 user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    stmt = select(m.LibraryReceipt).order_by(m.LibraryReceipt.id.desc())
    if kind in ("issue", "return"):
        stmt = stmt.where(m.LibraryReceipt.kind == kind)
    if day_from:
        stmt = stmt.where(m.LibraryReceipt.day >= day_from)
    if day_to:
        stmt = stmt.where(m.LibraryReceipt.day <= day_to)
    rows = s.scalars(stmt.limit(5000)).all()
    names, q, out = _names(s, rows), q.strip().lower(), []
    for r in rows:
        w = _who(names, r)
        if q and q not in " ".join([r.number, w["number"], w["name"], *(f"{l['name']} {l['book_no']} {l['barcode']}" for l in r.lines)]).lower():
            continue
        out.append({"no": r.number, "kind": r.kind, "day": r.day, "time": _utc(r.at).astimezone(BAHRAIN).strftime("%H:%M"), "name": w["name"],
                    "number": w["number"], "books": [l["name"] for l in r.lines]})
        if len(out) == 200:
            break
    return out


# ---- reports -------------------------------------------------------------
@router.get("/reports/{name}")
def report(name: Literal["due", "out", "members", "register", "top", "category"], show: Literal["late", "0", "7", "all"] = "late",
           cutoff: date | None = None, day_from: date | None = None, day_to: date | None = None, file: bool = False,
           user: m.User = Depends(DESK), s: Session = Depends(get_db)):
    c, a, z = cutoff or today(), day_from or today() - timedelta(days=30), day_to or today()
    loans = select(m.Loan, m.Book).join(m.Book, m.Book.id == m.Loan.book_id).order_by(m.Loan.due_on, m.Loan.id)
    if name == "due":  # as it stood on the cut-off date
        cond = [m.Loan.issued_on <= c, or_(OPEN, m.Loan.returned_on > c)]
        if show != "all":
            cond.append(m.Loan.due_on < c if show == "late" else m.Loan.due_on.between(c, c + timedelta(days=int(show))))
        rows = s.execute(loans.where(*cond)).all()
        who = _names(s, [l for l, _ in rows])
        head = ["Book name", "Book no.", "Barcode", "Member", "Member no.", "Mobile", "Issued", "Due date", "Days late", "Returned later"]
        out = [[b.name, b.book_no, b.barcode, _who(who, l)["name"], _who(who, l)["number"], _who(who, l)["mobile"], l.issued_on, l.due_on,
                max((c - l.due_on).days, 0) or None, l.returned_on] for l, b in rows]
    elif name in ("out", "members"):
        rows = s.execute(loans.where(OPEN)).all()
        who = _names(s, [l for l, _ in rows])
        if name == "out":
            head = ["Book name", "Book no.", "Barcode", "Member", "Member no.", "Mobile", "Issued", "Due date"]
            out = [[b.name, b.book_no, b.barcode, _who(who, l)["name"], _who(who, l)["number"], _who(who, l)["mobile"], l.issued_on, l.due_on] for l, b in rows]
        else:
            count: dict = {}
            for l, _ in rows:
                w = _who(who, l)
                x = count.setdefault(w["number"], [w["name"], w["number"], w["mobile"], 0, 0])
                x[3] += 1
                x[4] += l.due_on < today()
            head, out = ["Member", "Member no.", "Mobile", "Books in hand", "Overdue"], sorted(count.values(), key=lambda x: x[0])
    elif name == "register":
        rows = s.scalars(select(m.LibraryReceipt).where(m.LibraryReceipt.day.between(a, z)).order_by(m.LibraryReceipt.id)).all()
        who = _names(s, rows)
        head = ["Date", "Type", "Receipt no.", "Member", "Member no.", "Book name", "Barcode"]
        out = [[r.day, r.kind.title(), r.number, _who(who, r)["name"], _who(who, r)["number"], l["name"], l["barcode"]] for r in rows for l in r.lines]
    elif name == "top":
        head, n = ["Book name", "Author", "Times issued"], func.count(m.Loan.id)
        out = [list(r) for r in s.execute(select(m.Book.name, m.Book.author, n).join(m.Loan, m.Loan.book_id == m.Book.id)
                                          .where(m.Loan.issued_on.between(a, z)).group_by(m.Book.name, m.Book.author).order_by(n.desc(), m.Book.name).limit(200))]
    else:
        head = ["Category", "Copies", "Issued", "Available"]
        issued = dict(s.execute(select(m.Book.category, func.count()).where(m.Book.issued).group_by(m.Book.category)).all())
        out = [[k or "No category", n, issued.get(k, 0), n - issued.get(k, 0)]
               for k, n in s.execute(select(m.Book.category, func.count()).group_by(m.Book.category).order_by(m.Book.category))]
    if file:
        audit(s, user.username, "system", 0, "export_library_report", after={"report": name, "rows": len(out)})
        s.commit()
        return excel(head, out)
    return {"head": head, "total": len(out), "rows": out[:500]}
