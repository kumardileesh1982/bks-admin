"""Money that is not a subscription: payers, invoices, recurring charges, general receipts and payment vouchers."""
import hashlib
import hmac
import io
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import segno
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from . import models as m
from .api_access import excel
from .api_approvals import ask, find as approval_of, names as full_names, needed, state
from .api_ledgers import check
from .api_members import get_member, today
from .auth import require, require_any
from .billing import ZERO, money
from .deps import get_db
from .pay import Part, read, words
from .security import _secret
from .services import BillingError, add_one_month, audit, next_number, next_receipt_no, preview_payment

router = APIRouter()
VIEW, MANAGE = require("billing.view"), require("billing.manage")
KINDS = {"company": "Company", "organisation": "Organisation", "person": "Individual"}
Vat = Literal[0, 10]
Money3 = Field(gt=0, le=1_000_000, decimal_places=3)


def vat_of(amount: Decimal, percent: int) -> Decimal:
    return money(amount * percent / 100)


# ---- payers --------------------------------------------------------------
class PartyIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["company", "organisation", "person"]
    name: str = Field(min_length=2, max_length=200)
    cr_number: str | None = Field(None, max_length=30)
    vat_number: str | None = Field(None, max_length=30)
    contact: str | None = Field(None, max_length=200)
    mobile: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=300)
    active: bool = True


def _party(p: m.Party) -> dict:
    return {k: getattr(p, k) for k in ("id", "kind", "name", "cr_number", "vat_number", "contact", "mobile", "email", "address", "active")}


@router.get("/parties")
def parties(q: str = "", user: m.User = Depends(require_any("billing.view", "vouchers.create", "offers.view", "payments.receive")), s: Session = Depends(get_db)):
    stmt = select(m.Party).order_by(m.Party.name).limit(300)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(m.Party.name.ilike(like), m.Party.cr_number.ilike(like), m.Party.mobile.like(like)))
    return [_party(p) for p in s.scalars(stmt)]


def _save_party(s: Session, p: m.Party, body: PartyIn, user: m.User):
    same = s.scalar(select(m.Party.id).where(func.lower(m.Party.name) == body.name.lower(), m.Party.id != (p.id or 0)).limit(1))
    if same:
        raise HTTPException(409, "This name is already in the list")
    before = _party(p) if p.id else None
    for k, v in body.model_dump().items():
        setattr(p, k, v or None if k not in ("active",) else v)
    s.add(p)
    s.flush()
    audit(s, user.username, "party", p.id, "edit" if before else "add", before=before, after=body.model_dump())
    s.commit()
    return _party(p)


@router.post("/parties", status_code=201)
def add_party(body: PartyIn, user: m.User = Depends(require_any("billing.manage", "offers.manage")), s: Session = Depends(get_db)):
    return _save_party(s, m.Party(), body, user)


@router.put("/parties/{party_id}")
def edit_party(party_id: int, body: PartyIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    return _save_party(s, _get(s, m.Party, party_id, "payer"), body, user)


def _get(s: Session, table, id: int, name: str, lock: bool = False):
    x = s.get(table, id, with_for_update=lock, populate_existing=lock)
    if x is None:
        raise HTTPException(404, f"No such {name}")
    return x


class Payer(BaseModel):
    """Who pays: someone in the payers list, or a member."""
    model_config = ConfigDict(str_strip_whitespace=True)
    party_id: int | None = None
    member_number: str | None = None


def _payer(s: Session, body: Payer) -> dict:
    if bool(body.party_id) == bool(body.member_number):
        raise HTTPException(422, "Choose who pays")
    if body.party_id:
        return {"party_id": _get(s, m.Party, body.party_id, "payer").id}
    return {"member_id": get_member(s, body.member_number).id}


def names(s: Session, rows) -> dict[tuple, dict]:
    out = {}
    for table, key in ((m.Party, "party_id"), (m.Member, "member_id")):
        ids = {getattr(r, key) for r in rows if getattr(r, key, None)}
        for x in s.scalars(select(table).where(table.id.in_(ids))) if ids else []:
            out[(key, x.id)] = {"name": x.name, "number": getattr(x, "member_number", None), "mobile": x.mobile, "email": x.email}
    return out


def _name(who: dict, r) -> dict:
    return who.get(("party_id", r.party_id)) or who.get(("member_id", r.member_id)) or {"name": getattr(r, "payer_name", None) or "", "number": None, "mobile": None, "email": None}


# ---- bills and invoices --------------------------------------------------
class Line(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=2, max_length=300)
    quantity: Decimal = Field(Decimal(1), gt=0, le=100000, decimal_places=2)
    rate: Decimal = Money3
    vat_percent: Vat


def make_lines(lines: list[Line]) -> dict:
    out = []
    for x in lines:
        amount = money(x.quantity * x.rate)
        out.append({"text": x.text, "quantity": f"{x.quantity.normalize():f}", "rate": f"{x.rate:.3f}", "amount": f"{amount:.3f}", "vat_percent": x.vat_percent,
                    "vat": f"{vat_of(amount, x.vat_percent):.3f}"})
    untaxed, vat = (money(sum((Decimal(x[k]) for x in out), ZERO)) for k in ("amount", "vat"))
    return {"lines": out, "untaxed": untaxed, "vat": vat, "total": money(untaxed + vat)}


def balance(b: m.Bill) -> Decimal:
    return ZERO if b.cancelled else money(b.total - sum((a.amount for a in b.paid), ZERO))


def give_number(s: Session, b: m.Bill, on: date):
    b.number, b.issue_date = next_number(s, m.Bill.number, "INV", on), on


def accrue_contracts(s: Session, day: date):
    """Make the bill of every period that has started. Safe to call again and again."""
    due = select(m.Contract).where(m.Contract.active, m.Contract.start_date <= day).with_for_update()
    for c in s.scalars(due).all():
        while (start := _step(c, c.made)) <= day and (c.end_date is None or start <= c.end_date):
            end = _step(c, c.made + 1) - timedelta(days=1)
            end = min(end, c.end_date) if c.end_date else end
            made = make_lines([Line(text=c.title, rate=c.amount, vat_percent=c.vat_percent)])
            b = m.Bill(invoice_type=c.invoice_type, party_id=c.party_id, member_id=c.member_id, contract_id=c.id, period_from=start, period_to=end, due_date=start,
                       ledger_id=c.ledger_id, created_by="system", **made)
            s.add(b)
            c.made += 1
            if c.auto_invoice:
                give_number(s, b, day)
                s.flush()
    s.flush()


def _step(c: m.Contract, n: int) -> date:
    """Start of period n. Counted from the first day, so the 31st comes back after a short month."""
    d = c.start_date
    for _ in range(n * c.every_months):
        d = add_one_month(d, c.start_date.day)
    return d


def _token(kind: str, no: str) -> str:
    return hmac.new(_secret().encode(), f"{kind}:{no}".encode(), hashlib.sha256).hexdigest()[:32]


def link(kind: str, no: str) -> str:
    return f"/static/document.html#k={kind}&no={no}&t={_token(kind, no)}"


def _bill(b: m.Bill, who: dict, events: dict | None = None) -> dict:
    left, day = balance(b), today()
    state = "cancelled" if b.cancelled else "paid" if left <= ZERO else "overdue" if b.due_date < day else "part" if left < b.total else "open"
    return {"id": b.id, "number": b.number, "type": b.invoice_type, "payer": _name(who, b), "party_id": b.party_id, "text": ", ".join(x["text"] for x in b.lines),
            "period_from": b.period_from, "period_to": b.period_to, "issue_date": b.issue_date, "due_date": b.due_date, "untaxed": f"{b.untaxed:.3f}", "vat": f"{b.vat:.3f}",
            "total": f"{b.total:.3f}", "balance": f"{left:.3f}", "state": state, "event_id": b.event_id, "event": (events or {}).get(b.event_id), "contract_id": b.contract_id,
            "note": b.note, "ledger_id": b.ledger_id, "cancel_reason": b.cancel_reason, "link": link("invoice", b.number) if b.number else None}


def bills_for(s: Session, *where, limit: int = 1000) -> list[dict]:
    rows = s.scalars(select(m.Bill).where(*where).options(selectinload(m.Bill.paid)).order_by(m.Bill.due_date.desc(), m.Bill.id.desc()).limit(limit)).all()
    ids = {b.event_id for b in rows if b.event_id}
    events = dict(s.execute(select(m.Event.id, m.Event.name).where(m.Event.id.in_(ids))).all()) if ids else {}
    who = names(s, rows)
    return [_bill(b, who, events) for b in rows]


def _refresh(s: Session):
    accrue_contracts(s, today())
    s.commit()


def _find_bills(s: Session, show: str, q: str, type: str) -> list[dict]:
    _refresh(s)
    where = [m.Bill.invoice_type == type] if type else []
    if show == "cancelled":
        where.append(m.Bill.cancelled)
    elif show != "all":
        where.append(m.Bill.cancelled.is_(False))
    rows = bills_for(s, *where, limit=20000)
    if show in ("open", "overdue", "paid"):
        rows = [b for b in rows if (b["state"] == "overdue" if show == "overdue" else b["state"] == "paid" if show == "paid" else Decimal(b["balance"]) > 0)]
    elif show == "not_invoiced":
        rows = [b for b in rows if not b["number"] and Decimal(b["balance"]) > 0]
    words = q.lower().split()
    return [b for b in rows if all(w in f"{b['number']} {b['payer']['name']} {b['payer']['number']} {b['text']} {b['event']}".lower() for w in words)]


@router.get("/bills")
def bills(show: Literal["open", "overdue", "not_invoiced", "paid", "cancelled", "all"] = "open", q: str = "", type: str = "",
          party_id: int | None = None, member_number: str | None = None,
          user: m.User = Depends(require_any("billing.view", "payments.receive")), s: Session = Depends(get_db)):
    rows = _find_bills(s, show, q, type)
    if party_id or member_number:  # one payer only
        rows = [b for b in rows if (b["party_id"] == party_id if party_id else b["payer"]["number"] == member_number)]
    return {"total": len(rows), "due": f"{sum((Decimal(b['balance']) for b in rows), ZERO):.3f}", "rows": rows[:300]}


@router.get("/bills.xlsx")
def bills_file(show: Literal["open", "overdue", "not_invoiced", "paid", "cancelled", "all"] = "open", q: str = "", type: str = "",
               user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    rows = _find_bills(s, show, q, type)
    audit(s, user.username, "system", 0, "export_invoices", after={"rows": len(rows)})
    s.commit()
    return excel(["Invoice no.", "Type", "Payer", "Member no.", "For", "Event", "From", "To", "Issued", "Due", "Before VAT", "VAT", "Total", "Balance", "Status"],
                 [[b["number"] or "Not invoiced", b["type"], b["payer"]["name"], b["payer"]["number"], b["text"], b["event"], b["period_from"], b["period_to"], b["issue_date"],
                   b["due_date"], float(b["untaxed"]), float(b["vat"]), float(b["total"]), float(b["balance"]), b["state"].capitalize()] for b in rows])


class BillIn(Payer):
    invoice_type: str = Field(min_length=2, max_length=100)
    lines: list[Line] = Field(min_length=1, max_length=50)
    due_date: date
    event_id: int | None = None
    ledger_id: int | None = None
    note: str | None = Field(None, max_length=500)


@router.post("/bills", status_code=201)
def add_bill(body: BillIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    payer = _payer(s, body)
    if body.event_id:
        _get(s, m.Event, body.event_id, "event")
    if body.due_date < today():
        raise HTTPException(422, "The due date has already passed")
    b = m.Bill(invoice_type=body.invoice_type, event_id=body.event_id, due_date=body.due_date, note=body.note, ledger_id=check(s, body.ledger_id), created_by=user.username, **payer, **make_lines(body.lines))
    s.add(b)
    give_number(s, b, today())
    s.flush()
    audit(s, user.username, "invoice", b.id, "add", after={"number": b.number, "total": str(b.total)})
    s.commit()
    return bills_for(s, m.Bill.id == b.id)[0]


@router.post("/bills/{bill_id}/invoice")
def invoice(bill_id: int, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    """Turn a recurring charge into a numbered invoice, when one is needed."""
    b = _get(s, m.Bill, bill_id, "bill", lock=True)
    if b.cancelled:
        raise HTTPException(409, "This is cancelled")
    if not b.number:
        give_number(s, b, today())
        audit(s, user.username, "invoice", b.id, "issue", after={"number": b.number})
        s.commit()
    return {"number": b.number, "link": link("invoice", b.number)}


class LedgerOf(BaseModel):
    ledger_id: int


@router.put("/bills/{bill_id}/ledger")
def bill_ledger(bill_id: int, body: LedgerOf, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    b = _get(s, m.Bill, bill_id, "bill", lock=True)
    audit(s, user.username, "invoice", b.id, "ledger", before={"ledger_id": b.ledger_id}, after={"ledger_id": body.ledger_id})
    b.ledger_id = check(s, body.ledger_id)
    s.commit()
    return {"ok": True}


class Reason(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/bills/{bill_id}/cancel")
def cancel_bill(bill_id: int, body: Reason, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    b = _get(s, m.Bill, bill_id, "bill", lock=True)
    if sum((a.amount for a in b.paid), ZERO) != ZERO:
        raise HTTPException(409, "Money was received for this. Reverse the receipt first.")
    b.cancelled, b.cancel_reason = True, body.reason.strip()
    audit(s, user.username, "invoice", b.id, "cancel", after={"number": b.number, "reason": body.reason})
    s.commit()
    return {"ok": True}


# ---- recurring charges ---------------------------------------------------
class ContractIn(Payer):
    invoice_type: str = Field(min_length=2, max_length=100)
    title: str = Field(min_length=2, max_length=200)
    start_date: date
    end_date: date | None = None
    every_months: Literal[1, 3, 6, 12]
    amount: Decimal = Money3
    vat_percent: Vat
    auto_invoice: bool = False
    ledger_id: int | None = None


@router.get("/contracts")
def contracts(user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    _refresh(s)
    rows = s.scalars(select(m.Contract).order_by(m.Contract.active.desc(), m.Contract.id.desc())).all()
    who, owed = names(s, rows), {}
    for b in s.scalars(select(m.Bill).where(m.Bill.contract_id.is_not(None), m.Bill.cancelled.is_(False)).options(selectinload(m.Bill.paid))):
        left = balance(b)
        if left > ZERO:
            x = owed.setdefault(b.contract_id, [ZERO, 0])
            x[0], x[1] = x[0] + left, x[1] + 1
    return [{"id": c.id, "payer": _name(who, c), "type": c.invoice_type, "title": c.title, "start_date": c.start_date, "end_date": c.end_date, "every_months": c.every_months,
             "amount": f"{c.amount:.3f}", "vat_percent": c.vat_percent, "auto_invoice": c.auto_invoice, "active": c.active,
             "outstanding": f"{owed.get(c.id, [ZERO])[0]:.3f}", "periods_due": owed.get(c.id, [0, 0])[1],
             "next": _step(c, c.made) if c.active and (c.end_date is None or _step(c, c.made) <= c.end_date) else None} for c in rows]


@router.post("/contracts", status_code=201)
def add_contract(body: ContractIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start date")
    if body.start_date < today() - timedelta(days=3660):
        raise HTTPException(422, "Check the start date")
    check(s, body.ledger_id)
    c = m.Contract(**_payer(s, body), **body.model_dump(exclude={"party_id", "member_number"}), made=0, active=True)
    s.add(c)
    s.flush()
    audit(s, user.username, "contract", c.id, "add", after={"title": c.title, "amount": str(c.amount), "every_months": c.every_months})
    _refresh(s)
    return {"id": c.id}


class End(BaseModel):
    last_day: date
    reason: str = Field(min_length=3, max_length=300)


@router.post("/contracts/{contract_id}/end")
def end_contract(contract_id: int, body: End, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    """No new periods start after the last day. What is already owed stays."""
    c = _get(s, m.Contract, contract_id, "recurring charge", lock=True)
    if body.last_day < c.start_date:
        raise HTTPException(422, "The last day is before the start date")
    c.end_date = body.last_day
    c.active = body.last_day > today()
    audit(s, user.username, "contract", c.id, "end", after={"last_day": str(body.last_day), "reason": body.reason})
    s.commit()
    return {"ok": True}


# ---- general receipts ----------------------------------------------------
class PayBill(BaseModel):
    id: int
    amount: Decimal = Money3


class ReceiptIn(Payer):
    payer_name: str | None = Field(None, max_length=200)  # someone who is not in any list
    method: str | None = None
    parts: list[Part] | None = Field(None, max_length=6)
    ledger_id: int | None = None
    reference: str | None = Field(None, max_length=100)
    bills: list[PayBill] = Field([], max_length=100)
    about: str | None = Field(None, max_length=300)
    amount: Decimal | None = Field(None, gt=0, le=1_000_000, decimal_places=3)
    vat_percent: Vat | None = None  # already inside the amount
    force: bool = False


@router.post("/receipts", status_code=201)
def receive(body: ReceiptIn, request: Request, tasks: BackgroundTasks, user: m.User = Depends(require("payments.receive")), s: Session = Depends(get_db)):
    payer = {} if body.payer_name and not body.party_id and not body.member_number else _payer(s, body)
    day, vat, allocations = today(), ZERO, []
    if body.bills:
        about = []
        for x in sorted(body.bills, key=lambda x: x.id):
            b = _get(s, m.Bill, x.id, "invoice", lock=True)
            if not payer or (b.party_id, b.member_id) != (payer.get("party_id"), payer.get("member_id")):
                raise HTTPException(422, "All invoices must belong to the same payer")
            if not b.number:
                raise HTTPException(409, "Create the invoice first. A receipt is made from an invoice.")
            left = balance(b)
            if x.amount > left:
                raise HTTPException(409, f"Only BD {left:.3f} is left on {b.number or b.lines[0]['text']}")
            allocations.append((b, x.amount))
            vat += b.vat * x.amount / b.total
            about.append(b.number or b.lines[0]["text"])
        amount, about = money(sum((a for _, a in allocations), ZERO)), ", ".join(about)[:300]
    else:
        if not body.amount or not body.about or body.vat_percent is None:
            raise HTTPException(422, "Fill in the amount, on account of, and VAT")
        amount, about = money(body.amount), body.about
        vat = body.amount * body.vat_percent / (100 + body.vat_percent)
    how = read(s, body.parts, body.method, amount)
    name = body.payer_name or None
    if payer:
        name = s.get(m.Party, payer["party_id"]).name if "party_id" in payer else s.get(m.Member, payer["member_id"]).name
    if not body.force and s.scalar(select(m.Payment.id).where(
            m.Payment.kind == "general", m.Payment.paid_on == day, m.Payment.amount == amount, m.Payment.payer_name == name, m.Payment.method == how["method"],
            m.Payment.reverses_id.is_(None), m.Payment.id.not_in(select(m.Payment.reverses_id).where(m.Payment.reverses_id.is_not(None)))).limit(1)):
        raise HTTPException(409, "The same payer, amount and method is already saved today")
    p = m.Payment(kind="general", payer_name=name, about=about, amount=amount, vat=vat.quantize(Decimal("0.001"), ROUND_HALF_UP), **how, ledger_id=check(s, body.ledger_id) if not body.bills else None, reference=body.reference or None,
                  paid_on=day, receipt_no=next_receipt_no(s, day), created_by=user.username, **payer)
    s.add(p)
    s.flush()
    for b, a in allocations:
        s.add(m.BillAllocation(payment_id=p.id, bill_id=b.id, amount=a))
    audit(s, user.username, "payment", p.id, "receive", after={"payer": name, "amount": str(amount), "about": about})
    s.commit()
    from .api_messages import after_payment  # here, because messages need the receipts module
    return {"receipt_no": p.receipt_no, "amount": f"{amount:.3f}", "emailed": after_payment(s, p, request, tasks, user.username)}


@router.get("/receipts")
def receipts(q: str = "", kind: Literal["general", "subscription", "desk", "all"] = "general", day_from: date | None = None, day_to: date | None = None,
             user: m.User = Depends(require_any("payments.receive", "billing.view")), s: Session = Depends(get_db)):
    """Find a receipt. With a search text and no dates it looks through all of them."""
    stmt = select(m.Payment, m.Member.name, m.Member.member_number).outerjoin(m.Member, m.Member.id == m.Payment.member_id)
    if kind != "all":
        stmt = stmt.where(m.Payment.kind == kind)
    if day_from or day_to or not q.strip():
        stmt = stmt.where(m.Payment.paid_on.between(day_from or today() - timedelta(days=30), day_to or today()))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(m.Payment.payer_name.ilike(like), m.Payment.about.ilike(like), m.Payment.receipt_no.ilike(like), m.Member.name.ilike(like), m.Member.member_number == q.strip()))
    rows = s.execute(stmt.order_by(m.Payment.id.desc()).limit(200)).all()
    gone = set(s.scalars(select(m.Payment.reverses_id).where(m.Payment.reverses_id.in_([p.id for p, _, _ in rows])))) if rows else set()
    names_ = dict(s.execute(select(m.Ledger.id, m.Ledger.name)).all())
    return [{"receipt_no": p.receipt_no, "day": p.paid_on, "kind": p.kind, "name": p.payer_name or name, "member_number": number, "about": p.about or "Subscription", "amount": f"{p.amount:.3f}",
             "method": p.method, "method_text": words(p), "by": p.created_by, "ledger": names_.get(p.ledger_id), "returned": p.id in gone, "is_return": p.reverses_id is not None, "reason": p.reason,
             "settled": p.settlement_id is not None} for p, name, number in rows]


# ---- vouchers ------------------------------------------------------------
class VoucherLine(BaseModel):
    """One bill or one person on a voucher."""
    model_config = ConfigDict(str_strip_whitespace=True)
    to: str | None = Field(None, max_length=200)  # who received it, when cash was taken to distribute
    about: str = Field(min_length=2, max_length=300)
    bill: str | None = Field(None, max_length=60)
    amount: Decimal = Money3
    ledger_id: int | None = None


def _lines(s: Session, lines: list[VoucherLine], most: Decimal, distribute: bool) -> list[dict] | None:
    for x in lines:
        check(s, x.ledger_id, ("expense", "other", "income"))
        if distribute and not x.to:
            raise HTTPException(422, "Write who received each amount")
    total = money(sum((x.amount for x in lines), ZERO))
    if total > most or not distribute and lines and total != most:
        raise HTTPException(422, f"The lines add up to BD {total:.3f}, but the voucher is BD {most:.3f}")
    return [{**x.model_dump(), "amount": f"{x.amount:.3f}"} for x in lines] or None


class VoucherIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    pay_to: str = Field(min_length=2, max_length=200)
    party_id: int | None = None
    about: str = Field(min_length=2, max_length=300)
    amount: Decimal = Money3
    method: str | None = None
    parts: list[Part] | None = Field(None, max_length=6)
    ledger_id: int | None = None
    reference: str | None = Field(None, max_length=100)
    lines: list[VoucherLine] = Field([], max_length=100)
    distribute: bool = False  # cash given to one person, who pays it to others
    approver: str | None = Field(None, max_length=100)  # username
    force: bool = False


@router.post("/vouchers", status_code=201)
def add_voucher(body: VoucherIn, user: m.User = Depends(require("vouchers.create")), s: Session = Depends(get_db)):
    how = read(s, body.parts, body.method, body.amount)
    check(s, body.ledger_id, ("expense", "other", "income"))
    lines = _lines(s, body.lines, money(body.amount), body.distribute)
    if body.party_id:
        _get(s, m.Party, body.party_id, "payer")
    day = today()
    refused = select(m.Approval.ref_id).where(m.Approval.kind == "voucher", m.Approval.status == "refused")
    if not body.force and s.scalar(select(m.Voucher.id).where(m.Voucher.paid_on == day, m.Voucher.amount == body.amount, m.Voucher.pay_to == body.pay_to,
                                                              m.Voucher.cancelled.is_(False), m.Voucher.id.not_in(refused)).limit(1)):
        raise HTTPException(409, "The same voucher is already saved today")
    v = m.Voucher(number=next_number(s, m.Voucher.number, "PV", day), paid_on=day, created_by=user.username, **body.model_dump(exclude={"force", "method", "parts", "lines", "approver"}), lines=lines, **how)
    s.add(v)
    s.flush()
    wait = needed(s, "voucher", user)
    if wait:
        ask(s, "voucher", v.id, user, body.approver)
    audit(s, user.username, "voucher", v.id, "add", after={"number": v.number, "pay_to": v.pay_to, "amount": str(v.amount)})
    s.commit()
    return {"number": v.number, "link": link("voucher", v.number), "waiting": wait}


@router.get("/vouchers")
def vouchers(q: str = "", day_from: date | None = None, day_to: date | None = None, user: m.User = Depends(require_any("vouchers.create", "vouchers.approve", "reports.view")),
             s: Session = Depends(get_db)):
    stmt = select(m.Voucher).where(m.Voucher.paid_on.between(day_from or today() - timedelta(days=30), day_to or today()))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(m.Voucher.pay_to.ilike(like), m.Voucher.about.ilike(like), m.Voucher.number.ilike(like)))
    rows = s.scalars(stmt.order_by(m.Voucher.id.desc()).limit(300)).all()
    who, marks = full_names(s), {a.ref_id: a for a in s.scalars(select(m.Approval).where(m.Approval.kind == "voucher", m.Approval.ref_id.in_([v.id for v in rows])).order_by(m.Approval.id))}
    paid = lambda v: not v.cancelled and (v.id not in marks or marks[v.id].status == "approved")
    return {"total": f"{sum((v.amount for v in rows if paid(v)), ZERO):.3f}",
            "waiting": f"{sum((v.amount for v in rows if not v.cancelled and v.id in marks and marks[v.id].status == 'pending'), ZERO):.3f}",
            "rows": [{"id": v.id, "number": v.number, "day": v.paid_on, "pay_to": v.pay_to, "about": v.about, "amount": f"{v.amount:.3f}", "method": v.method, "method_text": words(v),
                      "reference": v.reference, "by": v.created_by, "cancelled": v.cancelled, "cancel_reason": v.cancel_reason, "approval": state(marks.get(v.id), who, user), "link": link("voucher", v.number),
                      "distribute": v.distribute, "lines": v.lines or [], "ledger_id": v.ledger_id} for v in rows]}


@router.put("/vouchers/{voucher_id}/lines")
def distribution(voucher_id: int, body: list[VoucherLine], user: m.User = Depends(require("vouchers.create")), s: Session = Depends(get_db)):
    """The list of who received the cash, written when it is known. The amount of the voucher never changes."""
    v = _get(s, m.Voucher, voucher_id, "voucher", lock=True)
    if not v.distribute or v.cancelled:
        raise HTTPException(409, "Only a voucher for cash to distribute has this list")
    if len(body) > 100:
        raise HTTPException(422, "At most 100 lines")
    before, v.lines = v.lines, _lines(s, body, v.amount, True)
    audit(s, user.username, "voucher", v.id, "distribution", before={"lines": before}, after={"lines": v.lines})
    s.commit()
    return {"ok": True}


@router.post("/vouchers/{voucher_id}/cancel")
def cancel_voucher(voucher_id: int, body: Reason, user: m.User = Depends(require("vouchers.create")), s: Session = Depends(get_db)):
    v = _get(s, m.Voucher, voucher_id, "voucher", lock=True)
    v.cancelled, v.cancel_reason = True, body.reason.strip()
    s.execute(delete(m.Approval).where(m.Approval.kind == "voucher", m.Approval.ref_id == v.id, m.Approval.status == "pending"))
    audit(s, user.username, "voucher", v.id, "cancel", after={"number": v.number, "reason": body.reason})
    s.commit()
    return {"ok": True}


# ---- printable pages (private links, like the receipts) ------------------
@router.get("/members/{member_number}/dues-invoice")
def dues_invoice(member_number: str, months: int = 1, codes: str = "", user: m.User = Depends(require("payments.receive")), s: Session = Depends(get_db)):
    """An invoice for coming or unpaid subscription months. Nothing is saved: the months stay due until they are paid."""
    get_member(s, member_number)
    if not 0 <= months <= 60:
        raise HTTPException(422, "Months must be between 1 and 60")
    return {"url": link("dues", f"{member_number}~{months}~{codes}~{today()}")}


@router.get("/public/documents/{kind}/{no}")
def document(kind: Literal["invoice", "voucher", "dues"], no: str, t: str, s: Session = Depends(get_db)):
    if not hmac.compare_digest(t, _token(kind, no)):
        raise HTTPException(404, "Not found")
    if kind == "invoice":
        b = s.scalar(select(m.Bill).where(m.Bill.number == no))
        if b is None:
            raise HTTPException(404, "Not found")
        x = s.get(m.Party, b.party_id) if b.party_id else s.get(m.Member, b.member_id)
        event = s.get(m.Event, b.event_id) if b.event_id else None
        return {"kind": kind, "number": b.number, "date": b.issue_date, "due_date": b.due_date, "name": x.name, "address": x.address if b.party_id else x.address_bahrain,
                "vat_number": x.vat_number if b.party_id else None, "cr_number": x.cr_number if b.party_id else None, "member_number": None if b.party_id else x.member_number,
                "type": b.invoice_type, "event": event.name if event else None, "period_from": b.period_from, "period_to": b.period_to, "lines": b.lines,
                "untaxed": f"{b.untaxed:.3f}", "vat": f"{b.vat:.3f}", "total": f"{b.total:.3f}", "paid": f"{b.total - balance(b):.3f}" if not b.cancelled else "0.000",
                "balance": f"{balance(b):.3f}", "note": b.note, "cancelled": b.cancelled}
    if kind == "voucher":
        v = s.scalar(select(m.Voucher).where(m.Voucher.number == no))
        if v is None:
            raise HTTPException(404, "Not found")
        return {"kind": kind, "number": v.number, "approval": state(approval_of(s, "voucher", v.id), full_names(s)), "date": v.paid_on, "name": v.pay_to, "about": v.about, "total": f"{v.amount:.3f}", "method": v.method, "method_text": words(v), "reference": v.reference,
                "by": v.created_by, "cancelled": v.cancelled, "distribute": v.distribute, "lines": v.lines or [],
                "left": f"{v.amount - sum((Decimal(x['amount']) for x in v.lines or []), ZERO):.3f}"}
    number, months, codes, day = no.split("~")
    member = get_member(s, number)
    try:
        r = preview_payment(s, member, int(months), [c for c in codes.split(",") if c] or None, date.fromisoformat(day))
    except BillingError as e:
        raise HTTPException(409, str(e))
    finally:
        s.rollback()
    if not r["periods"]:
        raise HTTPException(409, "Nothing is due")
    member = get_member(s, number)
    first, last = min(p["start"] for p in r["periods"]), max(p["end"] for p in r["periods"])
    return {"kind": "invoice", "number": f"Dues {number} {day}", "date": day, "due_date": first, "name": member.name, "address": member.address_bahrain, "vat_number": None, "cr_number": None,
            "member_number": number, "type": "Subscription", "event": None, "period_from": first, "period_to": last,
            "lines": [{"text": x["name"], "quantity": "", "rate": "", "amount": x["amount"], "vat_percent": 10, "vat": ""} for x in r["lines"]],
            "untaxed": r["untaxed"], "vat": r["vat"], "total": r["total"], "paid": f"{Decimal(r['total']) - Decimal(r['amount_due']):.3f}", "balance": r["amount_due"], "note": None, "cancelled": False}


@router.get("/public/documents/{kind}/{no}/qr")
def document_qr(kind: str, no: str, t: str, request: Request):
    if not hmac.compare_digest(t, _token(kind, no)):
        raise HTTPException(404, "Not found")
    out = io.BytesIO()
    segno.make(f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.url.netloc}{link(kind, no)}").save(out, kind="svg", scale=8, omitsize=True)
    return Response(out.getvalue(), media_type="image/svg+xml")
