"""Desk collections by volunteers, such as Sadhya or a donation. Only to keep track: they never go to the accounts or to Tally.
The admin decides what each payment window asks. The desk hands the money to the office when it settles."""
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .api_access import excel
from .api_lists import replace, values
from .api_members import get_member, today
from .auth import require, require_any
from .billing import ZERO, money
from .deps import get_db
from .permissions import CUSTOM, desk_items
from .pay import METHODS, Part, parts_of, read, words
from .reports import paid_dates
from .services import audit, next_number

router = APIRouter()
USE = require("desks.receive")


def _desk(s: Session, desk_id: int, lock: bool = False) -> m.Desk:
    d = s.get(m.Desk, desk_id, with_for_update=lock)
    if d is None or not d.active:
        raise HTTPException(404, "No such desk")
    return d


def _mine(s: Session, user: m.User, desk_id: int, lock: bool = False) -> m.Desk:
    """A desk this login may use."""
    d = _desk(s, desk_id, lock)
    if desk_items(user, d.id) is None:
        raise HTTPException(403, f"{d.name} is not one of your desks")
    return d


def _rows_for(user: m.User, stmt):
    """Only the collections of the own desks. With only some items of a desk: what this person received there."""
    if user.desks is None or desk_items(user, 0) is True:
        return stmt
    whole = [int(k) for k, v in user.desks.items() if v is None]
    part = [int(k) for k, v in user.desks.items() if v is not None]
    return stmt.where(m.Payment.desk_id.in_(whole) | (m.Payment.desk_id.in_(part) & (m.Payment.created_by == user.username)))


def _check_items(s: Session, user: m.User, d: m.Desk, body: "Pay"):
    allowed, names = desk_items(user, d.id), set(values(s, f"desk:{d.id}"))
    if allowed is True:
        return
    for name in [i.name for i in body.items] or [body.service or ""]:
        name = " ".join(name.split())
        if (name if name in names else CUSTOM) not in allowed:
            raise HTTPException(403, f"{name or 'This item'} is not one of your items")


def unsettled(s: Session) -> dict[int, dict[str, Decimal]]:
    out: dict = {}
    for p in s.scalars(select(m.Payment).where(m.Payment.kind == "desk", m.Payment.settlement_id.is_(None))):
        by = out.setdefault(p.desk_id, {})
        for method, amount, _ in parts_of(p):
            by[method] = money(by.get(method, ZERO) + amount)
    left: dict[int, Decimal] = {}  # what was not handed over at an earlier settlement
    for desk_id, total, received in s.execute(select(m.Settlement.desk_id, m.Settlement.total, m.Settlement.received).where(m.Settlement.received.is_not(None))):
        left[desk_id] = left.get(desk_id, ZERO) + total - received
    for desk_id, amount in left.items():
        if money(amount):
            out.setdefault(desk_id, {})["balance"] = money(amount)
    return out


class Item(BaseModel):
    price: Decimal | None = Field(None, gt=0, le=10000, decimal_places=3)  # empty: staff type the amount
    quantity: bool = False  # ask how many
    discount: bool = True
    letterhead: bool = False  # this item gets a receipt with the BKS letterhead


class Config(BaseModel):
    """What the payment window asks. The name and the amount are always there."""
    mobile: bool = True  # ask the mobile number (it may be left empty)
    member: bool = True  # ask "member, yes or no"
    letterhead: bool = False  # every receipt of this desk has the BKS letterhead
    general: bool = False  # everyone pays less
    general_kind: Literal["percent", "amount"] = "percent"
    general_value: Decimal = Field(Decimal(0), ge=0, le=10000, decimal_places=3)
    discount: bool = False  # members pay less, when the membership is paid up to date
    kind: Literal["percent", "amount"] = "percent"
    percent: Decimal = Field(Decimal(0), ge=0, le=100, decimal_places=2)
    amount: Decimal = Field(Decimal(0), ge=0, le=10000, decimal_places=3)  # BD for each piece
    grace: int = Field(0, ge=0, le=365)  # days after the paid-up-to date
    max_qty: int = Field(0, ge=0, le=1000)  # highest quantity with the discount; 0 is no limit
    per: Literal["receipt", "day", "month", "year"] = "receipt"  # the limit counts for this long
    month: bool = False  # ask the month the payment is for
    several: bool = True  # several items on one receipt
    custom: bool = True  # the desk may write its own item
    items: dict[str, Item] = {}


def config(d: m.Desk) -> Config:
    return Config(**d.config) if d.config else Config(month="padasala" in d.name.lower())


@router.get("/desks")
def desks(user: m.User = Depends(USE), s: Session = Depends(get_db)):
    open_ = unsettled(s)
    now = dict(s.execute(select(m.Payment.desk_id, func.sum(m.Payment.amount)).where(m.Payment.kind == "desk", m.Payment.paid_on == today()).group_by(m.Payment.desk_id)).all())
    def one(d: m.Desk, items) -> dict:
        names, c = values(s, f"desk:{d.id}"), config(d).model_dump(mode="json")
        if items is not True:
            names, c["custom"] = [n for n in names if n in items], c["custom"] and CUSTOM in items
        return {"services": names, "config": c}

    return [{"id": d.id, "name": d.name, **one(d, items), "today": f"{money(now.get(d.id) or 0):.3f}",
             "unsettled": f"{sum(open_.get(d.id, {}).values(), ZERO):.3f}", "by_method": {k: f"{v:.3f}" for k, v in open_.get(d.id, {}).items()}}
            for d in s.scalars(select(m.Desk).where(m.Desk.active).order_by(m.Desk.id)) if (items := desk_items(user, d.id)) is not None]


class DeskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=100)
    services: list[str] = Field(min_length=1, max_length=50)
    active: bool = True
    config: Config | None = None


def _set_config(s: Session, d: m.Desk, body: DeskIn):
    if body.config is None:
        return
    c = body.config
    if c.discount and (not c.member or not (c.percent if c.kind == "percent" else c.amount)):
        raise HTTPException(422, "For a member discount, switch on Member or not, and write how much")
    if c.general and (not c.general_value or c.general_kind == "percent" and c.general_value > 100):
        raise HTTPException(422, "Write how much the general discount is")
    c.items = {k: v for k, v in c.items.items() if k in values(s, f"desk:{d.id}")}
    d.config = c.model_dump(mode="json")


@router.post("/desks", status_code=201)
def add(body: DeskIn, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    d = m.Desk(name=body.name)
    s.add(d)
    s.flush()
    replace(s, f"desk:{d.id}", body.services)
    s.flush()
    _set_config(s, d, body)
    audit(s, user.username, "desk", d.id, "add", after=body.model_dump(mode="json"))
    s.commit()
    return {"id": d.id}


@router.put("/desks/{desk_id}")
def edit(desk_id: int, body: DeskIn, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    d = _desk(s, desk_id, lock=True)
    if not body.active and unsettled(s).get(d.id):
        raise HTTPException(409, "Settle this desk first")
    d.name, d.active = body.name, body.active
    replace(s, f"desk:{d.id}", body.services)
    s.flush()
    _set_config(s, d, body)
    audit(s, user.username, "desk", d.id, "edit", after=body.model_dump(mode="json"))
    s.commit()
    return {"ok": True}


class Line(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: int = Field(1, ge=1, le=1000)
    amount: Decimal | None = Field(None, gt=0, le=100000, decimal_places=3)  # when the item has no fixed price: the amount for all of them


class Pay(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    service: str | None = Field(None, max_length=200)  # one item, the short way
    amount: Decimal | None = Field(None, gt=0, le=100000, decimal_places=3)
    items: list[Line] = Field([], max_length=30)
    name: str = Field("", max_length=200)
    mobile: str | None = Field(None, max_length=20, pattern=r"^[0-9+ ()-]*$")
    member_number: str | None = Field(None, max_length=20)
    month: str | None = Field(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    method: str | None = None
    parts: list[Part] | None = Field(None, max_length=6)
    reference: str | None = Field(None, max_length=100)
    total: Decimal | None = None  # what the staff saw


def _used(s: Session, d: m.Desk, member: m.Member, per: str) -> int:
    """How many this member already had with the discount, in the time that counts."""
    if per == "receipt":
        return 0
    day = today()
    since = {"day": day, "month": day.replace(day=1), "year": day.replace(month=1, day=1)}[per]
    rows = s.scalars(select(m.Payment).where(m.Payment.kind == "desk", m.Payment.desk_id == d.id, m.Payment.member_id == member.id, m.Payment.paid_on >= since))
    return sum((-1 if p.amount < 0 else 1) * (p.details or {}).get("discounted", 0) for p in rows)


def _cut(kind: str, value: Decimal, full: Decimal, n: int, qty: int) -> Decimal:
    """The discount on n of the qty pieces."""
    part = full * n / qty
    return money(min(part, value * n) if kind == "amount" else part * value / 100)


def _say(kind: str, value: Decimal) -> str:
    return f"BD {value:.3f} each" if kind == "amount" else f"{value.normalize():f}%"


def work_out(s: Session, d: m.Desk, body: Pay) -> tuple[Decimal, dict, m.Member | None]:
    """The amount to pay. The server decides the prices and the discount, never the screen."""
    c, names = config(d), values(s, f"desk:{d.id}")
    items = body.items or [Line(name=body.service or "", amount=body.amount)]
    for i in items:
        i.name = " ".join(i.name.split())
    if any(i.name not in names and not (c.custom and len(i.name) >= 2) for i in items) or len({i.name for i in items}) != len(items):
        raise HTTPException(422, "Choose the item from the list")
    if len(items) > 1 and not c.several:
        raise HTTPException(422, "Choose one item")
    member = get_member(s, body.member_number.strip()) if c.member and body.member_number else None
    if member and member.status != "active":
        raise HTTPException(409, "This member is on hold or has left. No service can be used as a member.")
    if c.month and not body.month:
        raise HTTPException(422, "Choose the month this payment is for")
    left, note, grace = None, None, None
    if member and c.discount:
        paid = paid_dates(s, member.id).get(member.id)
        if paid is None or today() > paid + timedelta(days=c.grace):
            note = "No member discount: the membership is not paid up to date" + (f" (paid up to {paid:%d/%m/%Y}" + (f", grace period {c.grace} days" if c.grace else "") + ")" if paid else "")
        elif today() > paid:
            grace = f"In the grace period: paid up to {paid:%d/%m/%Y}, discount given until {paid + timedelta(days=c.grace):%d/%m/%Y}"
    if member and c.discount and not note:
        left = max(0, c.max_qty - _used(s, d, member, c.per)) if c.max_qty else 10 ** 6
    lines, before, off, discounted, used = [], ZERO, ZERO, 0, set()
    for i in items:
        rule = (c.items.get(i.name) or Item()) if i.name in names else Item(discount=False)  # a custom item: the desk writes the amount
        qty = i.quantity if rule.quantity else 1
        full = money(rule.price * qty) if rule.price is not None else i.amount
        if full is None:
            raise HTTPException(422, "Write the amount")
        n = min(qty, left) if left is not None and rule.discount else 0
        # The bigger of the two discounts, never both.
        mine = _cut(c.kind, c.percent if c.kind == "percent" else c.amount, full, n, qty) if n else ZERO
        everyone = _cut(c.general_kind, c.general_value, full, qty, qty) if c.general and rule.discount else ZERO
        cut = max(mine, everyone)
        if n and mine >= everyone:
            left -= n
            discounted += n
            used.add("Member discount " + _say(c.kind, c.percent if c.kind == "percent" else c.amount))
        elif cut:
            used.add("Discount " + _say(c.general_kind, c.general_value))
        before, off = before + full, off + cut
        lines.append({"name": i.name, "quantity": qty, "full": f"{full:.3f}", "discount": f"{cut:.3f}", "amount": f"{full - cut:.3f}"})
    total = money(before - off)
    details = {"lines": lines, "before": f"{before:.3f}", "discount": f"{off:.3f}", "discount_text": " and ".join(sorted(used)) if off else None, "note": note, "grace": grace, "discounted": discounted, "letterhead": c.letterhead or any((c.items.get(i.name) or Item()).letterhead for i in items if i.name in names),
               "month": body.month if c.month else None, "member": bool(member) if c.member else None}
    return total, details, member


@router.post("/desks/{desk_id}/quote")
def quote(desk_id: int, body: Pay, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    d = _mine(s, user, desk_id)
    _check_items(s, user, d, body)
    total, details, member = work_out(s, d, body)
    return {"total": f"{total:.3f}", **details, "member_name": member.name if member else None}


@router.post("/desks/{desk_id}/payments", status_code=201)
def receive(desk_id: int, body: Pay, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    d = _mine(s, user, desk_id, lock=True)
    _check_items(s, user, d, body)
    total, details, member = work_out(s, d, body)
    name = member.name if member else body.name
    if len(name) < 2:
        raise HTTPException(422, "Write the name")
    if body.total is not None and money(body.total) != total:
        raise HTTPException(409, f"The amount is now BD {total:.3f}. Please check it again.")
    if total <= ZERO:
        raise HTTPException(422, "There is nothing to pay")
    details.pop("note"), details.pop("grace")
    details["mobile"] = "".join(x for x in body.mobile or "" if x.isdigit() or x == "+") or None if config(d).mobile else None
    how = read(s, body.parts, body.method or "cash", total)
    about = ", ".join(x["name"] + (f" x {x['quantity']}" if x["quantity"] > 1 else "") for x in details["lines"])[:270]
    if details["month"]:
        about += f" ({date.fromisoformat(details['month'] + '-01'):%B %Y})"
    p = m.Payment(kind="desk", desk_id=d.id, payer_name=name, member_id=member.id if member else None, about=about, amount=total, details=details, reference=body.reference or None, paid_on=today(),
                  receipt_no=next_number(s, m.Payment.receipt_no, "DSK", today()), created_by=user.username, **how)
    s.add(p)
    s.flush()
    audit(s, user.username, "payment", p.id, "desk_receive", after={"desk": d.name, "about": about, "amount": str(total)})
    s.commit()
    return {"receipt_no": p.receipt_no, "amount": f"{p.amount:.3f}"}


@router.get("/desks/members")
def desk_member(number: str, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    """Only the name, for a full member number. A desk does not see the member list."""
    x = get_member(s, number.strip())
    return {"member_number": x.member_number, "name": x.name, "active": x.status == "active"}


@router.get("/desks/payments")
def payments(desk_id: int | None = None, open: bool = False, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    stmt = select(m.Payment, m.Desk.name, m.Settlement.day).join(m.Desk, m.Desk.id == m.Payment.desk_id).outerjoin(
        m.Settlement, m.Settlement.id == m.Payment.settlement_id).where(m.Payment.kind == "desk")
    if desk_id:
        stmt = stmt.where(m.Payment.desk_id == desk_id)
    if open:
        stmt = stmt.where(m.Payment.settlement_id.is_(None))
    return [{"receipt_no": p.receipt_no, "day": p.paid_on, "desk": desk, "about": p.about, "name": p.payer_name, "mobile": (p.details or {}).get("mobile"), "member": bool(p.member_id), "amount": f"{p.amount:.3f}", "method": p.method, "method_text": words(p), "by": p.created_by, "returned": p.reverses_id is not None,
             "settled": day} for p, desk, day in s.execute(_rows_for(user, stmt).order_by(m.Payment.id.desc()).limit(100))]


def _track(s: Session, user: m.User, day_from: date | None, day_to: date | None, desk_id: int | None) -> list[dict]:
    """One row for each item of each desk receipt. A returned receipt counts back."""
    day_to = day_to or today()
    day_from = day_from or day_to.replace(day=1)
    if day_to < day_from or (day_to - day_from).days > 400:
        raise HTTPException(422, "Check the dates. At most one year.")
    stmt = select(m.Payment, m.Desk.name, m.Member.member_number).join(m.Desk, m.Desk.id == m.Payment.desk_id).outerjoin(m.Member, m.Member.id == m.Payment.member_id).where(
        m.Payment.kind == "desk", m.Payment.paid_on.between(day_from, day_to))
    if desk_id:
        stmt = stmt.where(m.Payment.desk_id == desk_id)
    out = []
    for p, desk, number in s.execute(_rows_for(user, stmt).order_by(m.Payment.id)):
        d, sign = p.details or {}, -1 if p.amount < 0 else 1
        for x in d.get("lines") or [{"name": p.about, "quantity": 1, "amount": f"{abs(p.amount):.3f}"}]:
            out.append({"day": p.paid_on, "receipt_no": p.receipt_no, "desk": desk, "item": x["name"], "quantity": sign * x["quantity"], "amount": sign * Decimal(x["amount"]), "name": p.payer_name,
                        "mobile": d.get("mobile"), "member_number": number, "month": d.get("month"), "paid_by": words(p), "by": p.created_by})
    return out


TRACK = require_any("desks.settle", "reports.view")


@router.get("/desks/track")
def track(day_from: date | None = None, day_to: date | None = None, desk_id: int | None = None, user: m.User = Depends(TRACK), s: Session = Depends(get_db)):
    rows, by = _track(s, user, day_from, day_to, desk_id), {}
    for x in rows:
        t = by.setdefault((x["desk"], x["item"]), [0, ZERO, set()])
        t[0], t[1] = t[0] + x["quantity"], t[1] + x["amount"]
        t[2].add(x["receipt_no"].removesuffix("-R"))
    return {"total": f"{sum((x['amount'] for x in rows), ZERO):.3f}", "rows": [{"desk": d, "item": i, "quantity": q, "amount": f"{a:.3f}", "receipts": len(n)} for (d, i), (q, a, n) in sorted(by.items())]}


@router.get("/desks/track.xlsx")
def track_file(day_from: date | None = None, day_to: date | None = None, desk_id: int | None = None, user: m.User = Depends(TRACK), s: Session = Depends(get_db)):
    rows = _track(s, user, day_from, day_to, desk_id)
    audit(s, user.username, "system", 0, "export_desks", after={"rows": len(rows)})
    s.commit()
    return excel(["Date", "Receipt", "Desk", "Item", "Quantity", "Amount (BD)", "Name", "Mobile", "Member number", "Month", "Paid by", "Received by"],
                 [[x["day"], x["receipt_no"], x["desk"], x["item"], x["quantity"], float(x["amount"]), x["name"], x["mobile"], x["member_number"], x["month"], x["paid_by"], x["by"]] for x in rows])


class Settle(BaseModel):
    total: Decimal  # what the staff saw
    received: dict[str, Decimal] | None = None  # what the office got, by payment method; empty: all of it
    note: str | None = Field(None, max_length=300)


@router.post("/desks/{desk_id}/settle")
def settle(desk_id: int, body: Settle, user: m.User = Depends(require("desks.settle")), s: Session = Depends(get_db)):
    d = _mine(s, user, desk_id, lock=True)  # no new collection can slip in while settling
    rows = s.scalars(select(m.Payment).where(m.Payment.kind == "desk", m.Payment.desk_id == d.id, m.Payment.settlement_id.is_(None))).all()
    by: dict[str, Decimal] = {}
    for p in rows:
        for method, amount, _ in parts_of(p):
            by[method] = by.get(method, ZERO) + amount
    total, before = money(sum(by.values(), ZERO)), unsettled(s).get(d.id, {}).get("balance", ZERO)
    due = money(total + before)
    if not rows and not before:
        raise HTTPException(409, "Nothing to settle")
    if due != money(body.total):
        raise HTTPException(409, f"The amount changed to BD {due:.3f}. Check it and settle again.")
    got = due if body.received is None else money(sum(body.received.values(), ZERO))
    if body.received is not None and (not set(body.received) <= set(METHODS) or any(v < 0 for v in body.received.values()) and due >= 0):
        raise HTTPException(422, "Check the amounts")
    if not min(due, ZERO) <= got <= max(due, ZERO) or due and not got:
        raise HTTPException(422, f"Write what the office received, up to BD {due:.3f}")
    x = m.Settlement(desk_id=d.id, day=today(), total=total, by_method={k: f"{v:.3f}" for k, v in by.items()}, created_by=user.username, received=got, note=(body.note or "").strip() or None,
                     received_by={k: f"{v:.3f}" for k, v in body.received.items() if v} if body.received is not None else None)
    s.add(x)
    s.flush()
    for p in rows:
        p.settlement_id = x.id
    audit(s, user.username, "desk", d.id, "settle", after={"due": str(due), "received": str(got), "payments": len(rows)})
    s.commit()
    return {"total": f"{total:.3f}", "received": f"{got:.3f}", "left": f"{due - got:.3f}", "payments": len(rows)}


@router.get("/desks/settlements")
def settlements(user: m.User = Depends(USE), s: Session = Depends(get_db)):
    return [{"id": x.id, "desk": name, "day": x.day, "total": f"{x.total:.3f}", "by_method": x.by_method, "by": x.created_by, "note": x.note,
             "received": f"{x.received if x.received is not None else x.total:.3f}", "received_by": x.received_by or x.by_method}
            for x, name in s.execute(select(m.Settlement, m.Desk.name).join(m.Desk, m.Desk.id == m.Settlement.desk_id).order_by(m.Settlement.id.desc()).limit(300)) if desk_items(user, x.desk_id) is not None][:50]
