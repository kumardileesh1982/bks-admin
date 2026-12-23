"""Receipts (with a private share link and QR), daily collection and reversal."""
import hashlib
import hmac
import io
from datetime import date
from decimal import Decimal

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import today
from .auth import require, require_any
from .deps import get_db
from .security import _secret
from .services import BillingError, reverse_payment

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
    rows, vat = {}, Decimal(0)
    for a in p.allocations:
        period = s.get(m.Period, a.period_id)
        vat += period.vat if a.amount > 0 else -period.vat
        for line in s.scalars(select(m.PeriodLine).where(m.PeriodLine.period_id == period.id).order_by(m.PeriodLine.id)):
            person = period.subscription.person
            r = rows.setdefault((person, line.charge_name, line.amount), {
                "item": _item(line.charge_name) + (f" ({person})" if person else ""), "from": period.start_date, "to": period.end_date,
                "amount": line.amount, "months": 0})
            r["from"], r["to"] = min(r["from"], period.start_date), max(r["to"], period.end_date)
            r["months"] += 1
    items = [{**r, "amount": f"{r['amount']:.3f}", "total": f"{r['amount'] * r['months']:.3f}"} for r in rows.values()]
    reversed_ = s.scalar(select(m.Payment.id).where(m.Payment.reverses_id == p.id)) is not None
    return {"receipt_no": p.receipt_no, "date": p.paid_on, "method": p.method, "by": p.created_by,
            "name": member.name if member else p.payer_name, "member_number": member.member_number if member else "",
            "old_member_number": (member.old_member_number if member else None) or "",
            "items": items, "vat": f"{vat:.3f}", "gross": f"{p.amount - vat:.3f}", "net": f"{p.amount:.3f}",
            "reversed": reversed_}


@router.get("/public/receipts/{no}/qr")
def qr(no: str, t: str, request: Request, s: Session = Depends(get_db)):
    _checked(s, no, t)
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    out = io.BytesIO()
    segno.make(f"{scheme}://{request.url.netloc}/static/receipt.html#no={no}&t={t}").save(out, kind="svg", scale=4)
    return Response(out.getvalue(), media_type="image/svg+xml")


@router.get("/receipts/{no}/link")
def link(no: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    _payment(s, no)
    return {"url": f"/static/receipt.html#no={no}&t={token(no)}"}


@router.get("/collection")
def collection(day: date | None = None, user: m.User = Depends(require_any("payments.receive", "reports.view")), s: Session = Depends(get_db)):
    day = day or today()
    rows, methods, staff = [], {}, {}
    for p in s.scalars(select(m.Payment).where(m.Payment.paid_on == day).order_by(m.Payment.id)):
        member = s.get(m.Member, p.member_id) if p.member_id else None
        rows.append({"receipt_no": p.receipt_no, "name": member.name if member else p.payer_name,
                     "method": p.method, "amount": f"{p.amount:.3f}", "by": p.created_by})
        methods[p.method] = methods.get(p.method, 0) + p.amount
        staff[p.created_by] = staff.get(p.created_by, 0) + p.amount
    return {"day": day, "rows": rows, "methods": {k: f"{v:.3f}" for k, v in methods.items()},
            "staff": {k: f"{v:.3f}" for k, v in staff.items()}, "total": f"{sum(methods.values(), Decimal(0)):.3f}"}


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
