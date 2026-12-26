"""Receipts (with a private share link and QR), daily collection and reversal."""
import hashlib
import hmac
import io
from decimal import Decimal

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import today
from .auth import require, require_any
from .permissions import allowed, desk_items
from .api_ledgers import check
from .deps import get_db
from .pay import Part, read, rows as pay_rows, words
from .security import _secret
from .services import BillingError, audit, reverse_payment

router = APIRouter()
ITEMS = {"subscription": "MEMBERSHIP SUBSCRIPTION", "building": "BUILDING MAINTENANCE"}


def token(receipt_no: str) -> str:
    return hmac.new(_secret().encode(), f"receipt:{receipt_no}".encode(), hashlib.sha256).hexdigest()[:32]


def _payment(s: Session, no: str) -> m.Payment:
    p = s.scalar(select(m.Payment).where(m.Payment.receipt_no == no))
    if p is None:
        raise HTTPException(404, "Receipt not found")
    return p


def _checked(s: Session, no: str, t: str) -> m.Payment:
    if not hmac.compare_digest(t, token(no)):
        raise HTTPException(404, "Receipt not found")
    return _payment(s, no)


def _item(name: str) -> str:
    return next((v for k, v in ITEMS.items() if k in name.lower()), name.upper())


@router.get("/public/receipts/{no}")
def receipt(no: str, t: str, s: Session = Depends(get_db)):
    p = _checked(s, no, t)
    member = s.get(m.Member, p.member_id) if p.member_id else None
    reversed_ = s.scalar(select(m.Payment.id).where(m.Payment.reverses_id == p.id)) is not None
    if p.kind != "subscription":
        party, desk = s.get(m.Party, p.party_id) if p.party_id else None, s.get(m.Desk, p.desk_id) if p.desk_id else None
        lines = [{"text": b.lines[0]["text"] + (f" and {len(b.lines) - 1} more" if len(b.lines) > 1 else ""), "invoice": b.number, "from": b.period_from, "to": b.period_to,
                  "amount": f"{a.amount:.3f}"} for a, b in s.execute(select(m.BillAllocation, m.Bill).join(m.Bill, m.Bill.id == m.BillAllocation.bill_id)
                                                                     .where(m.BillAllocation.payment_id == p.id).order_by(m.Bill.id))]
        return {"kind": p.kind, "receipt_no": p.receipt_no, "date": p.paid_on, "method": p.method, "method_text": words(p), "reference": p.reference, "details": p.details, "by": p.created_by, "name": p.payer_name,
                "member_number": member.member_number if member else "", "vat_number": party.vat_number if party else None, "about": p.about, "desk": desk.name if desk else None,
                "lines": lines, "vat": f"{p.vat or 0:.3f}", "gross": f"{p.amount - (p.vat or 0):.3f}", "net": f"{p.amount:.3f}", "reversed": reversed_}
    rows, vat = {}, Decimal(0)
    for a in p.allocations:
        period = s.get(m.Period, a.period_id)
        vat += period.vat if a.amount > 0 else -period.vat
        for line in s.scalars(select(m.PeriodLine).where(m.PeriodLine.period_id == period.id, m.PeriodLine.waived.is_(False)).order_by(m.PeriodLine.id)):
            person = period.subscription.person
            r = rows.setdefault((person, line.charge_name, line.amount), {
                "item": _item(line.charge_name) + (f" ({person})" if person else ""), "from": period.start_date, "to": period.end_date,
                "amount": line.amount, "months": 0})
            r["from"], r["to"] = min(r["from"], period.start_date), max(r["to"], period.end_date)
            r["months"] += 1
    items = [{**r, "amount": f"{r['amount']:.3f}", "total": f"{r['amount'] * r['months']:.3f}"} for r in rows.values()]
    return {"kind": p.kind, "receipt_no": p.receipt_no, "date": p.paid_on, "method": p.method, "method_text": words(p), "by": p.created_by,
            "name": member.name if member else p.payer_name, "member_number": member.member_number if member else "",
            "old_member_number": (member.old_member_number if member else None) or "",
            "items": items, "vat": f"{vat:.3f}", "gross": f"{p.amount - vat:.3f}", "net": f"{p.amount:.3f}",
            "reversed": reversed_}


@router.get("/public/receipts/{no}/qr")
def qr(no: str, t: str, request: Request, s: Session = Depends(get_db)):
    _checked(s, no, t)
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    out = io.BytesIO()
    segno.make(f"{scheme}://{request.url.netloc}/static/receipt.html#no={no}&t={t}").save(out, kind="svg", scale=8, omitsize=True)
    return Response(out.getvalue(), media_type="image/svg+xml")


def may_open(user: m.User, p: m.Payment):
    """A desk login opens only the receipts of its own desks."""
    if p.kind == "desk" and desk_items(user, p.desk_id) is None or p.kind != "desk" and not any(allowed(user, x) for x in ("members.view", "billing.view", "payments.receive")):
        raise HTTPException(403, "This receipt is not from one of your desks")


@router.get("/receipts/{no}/link")
def link(no: str, user: m.User = Depends(require_any("members.view", "desks.receive", "billing.view")), s: Session = Depends(get_db)):
    may_open(user, _payment(s, no))
    return {"url": f"/static/receipt.html#no={no}&t={token(no)}"}


class Reason(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/receipts/{no}/reverse")
def reverse(no: str, body: Reason, user: m.User = Depends(require("payments.reverse")), s: Session = Depends(get_db)):
    try:
        rev = reverse_payment(s, _payment(s, no), body.reason, user.username, today())
    except BillingError as e:
        raise HTTPException(409, str(e))
    s.commit()
    return {"receipt_no": rev.receipt_no}


class Change(BaseModel):
    parts: list[Part] | None = Field(None, max_length=6)
    ledger_id: int | None = None
    reference: str | None = Field(None, max_length=100)


@router.get("/receipts/{no}/how")
def how(no: str, user: m.User = Depends(require_any("payments.receive", "desks.receive", "billing.view")), s: Session = Depends(get_db)):
    """What can still be changed on a receipt, and what a new receipt would start with."""
    p = _payment(s, no)
    member = s.get(m.Member, p.member_id) if p.member_id else None
    bills = s.execute(select(m.BillAllocation.bill_id).where(m.BillAllocation.payment_id == p.id)).scalars().all()
    returned = p.reverses_id is not None or s.scalar(select(m.Payment.id).where(m.Payment.reverses_id == p.id)) is not None
    return {"receipt_no": no, "kind": p.kind, "name": p.payer_name or (member.name if member else ""), "member_number": member.member_number if member else None, "party_id": p.party_id,
            "about": p.about, "amount": f"{p.amount:.3f}", "vat_percent": 10 if p.vat else 0, "ledger_id": p.ledger_id, "reference": p.reference, "bills": bills, "returned": returned, "settled": p.settlement_id is not None,
            "parts": pay_rows(p)}


@router.put("/receipts/{no}/how")
def change(no: str, body: Change, user: m.User = Depends(require("payments.reverse")), s: Session = Depends(get_db)):
    """The ledger and the way it was paid may be corrected. For anything else the receipt is returned and a new one is made."""
    p = s.scalar(select(m.Payment).where(m.Payment.receipt_no == no).with_for_update())
    if p is None:
        raise HTTPException(404, "Receipt not found")
    if p.reverses_id or s.scalar(select(m.Payment.id).where(m.Payment.reverses_id == p.id)):
        raise HTTPException(409, "This receipt is returned")
    if p.settlement_id:
        raise HTTPException(409, "This desk money is already settled with the office. Return the receipt instead.")
    before = {"paid": words(p), "ledger_id": p.ledger_id, "reference": p.reference}
    if body.parts:
        for k, v in read(s, body.parts, None, p.amount).items():
            setattr(p, k, v)
    if p.kind == "general" and body.ledger_id:
        for b in s.scalars(select(m.Bill).join(m.BillAllocation, m.BillAllocation.bill_id == m.Bill.id).where(m.BillAllocation.payment_id == p.id)):
            b.ledger_id = check(s, body.ledger_id)  # the receipt follows its invoice
        p.ledger_id = check(s, body.ledger_id)
    p.reference = body.reference or None
    audit(s, user.username, "payment", p.id, "change", before=before, after={"paid": words(p), "ledger_id": p.ledger_id, "reference": p.reference})
    s.commit()
    return {"ok": True}
