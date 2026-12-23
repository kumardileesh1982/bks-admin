"""Desk collections: the service, the name and the amount. The desk hands the money to the office when it settles."""
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .api_lists import replace, values
from .api_members import METHODS, today
from .auth import require
from .billing import ZERO, money
from .deps import get_db
from .services import audit, next_number

router = APIRouter()
USE = require("desks.receive")


def _desk(s: Session, desk_id: int, lock: bool = False) -> m.Desk:
    d = s.get(m.Desk, desk_id, with_for_update=lock)
    if d is None or not d.active:
        raise HTTPException(404, "No such desk")
    return d


def unsettled(s: Session) -> dict[int, dict[str, Decimal]]:
    out: dict = {}
    for desk, method, total in s.execute(select(m.Payment.desk_id, m.Payment.method, func.sum(m.Payment.amount)).where(
            m.Payment.kind == "desk", m.Payment.settlement_id.is_(None)).group_by(m.Payment.desk_id, m.Payment.method)):
        out.setdefault(desk, {})[method] = money(total)
    return out


@router.get("/desks")
def desks(user: m.User = Depends(USE), s: Session = Depends(get_db)):
    open_ = unsettled(s)
    now = dict(s.execute(select(m.Payment.desk_id, func.sum(m.Payment.amount)).where(m.Payment.kind == "desk", m.Payment.paid_on == today()).group_by(m.Payment.desk_id)).all())
    return [{"id": d.id, "name": d.name, "services": values(s, f"desk:{d.id}"), "today": f"{money(now.get(d.id) or 0):.3f}",
             "unsettled": f"{sum(open_.get(d.id, {}).values(), ZERO):.3f}", "by_method": {k: f"{v:.3f}" for k, v in open_.get(d.id, {}).items()}}
            for d in s.scalars(select(m.Desk).where(m.Desk.active).order_by(m.Desk.id))]


class DeskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=100)
    services: list[str] = Field(min_length=1, max_length=50)
    active: bool = True


@router.post("/desks", status_code=201)
def add(body: DeskIn, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    d = m.Desk(name=body.name)
    s.add(d)
    s.flush()
    replace(s, f"desk:{d.id}", body.services)
    audit(s, user.username, "desk", d.id, "add", after=body.model_dump())
    s.commit()
    return {"id": d.id}


@router.put("/desks/{desk_id}")
def edit(desk_id: int, body: DeskIn, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    d = _desk(s, desk_id, lock=True)
    if not body.active and unsettled(s).get(d.id):
        raise HTTPException(409, "Settle this desk first")
    d.name, d.active = body.name, body.active
    replace(s, f"desk:{d.id}", body.services)
    audit(s, user.username, "desk", d.id, "edit", after=body.model_dump())
    s.commit()
    return {"ok": True}


class Pay(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    service: str = Field(min_length=2, max_length=200)
    name: str = Field(min_length=2, max_length=200)
    amount: Decimal = Field(gt=0, le=100000, decimal_places=3)
    method: str = "cash"


@router.post("/desks/{desk_id}/payments", status_code=201)
def receive(desk_id: int, body: Pay, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    d = _desk(s, desk_id, lock=True)
    if body.method not in METHODS or body.service not in values(s, f"desk:{d.id}"):
        raise HTTPException(422, "Choose the service and the payment method")
    p = m.Payment(kind="desk", desk_id=d.id, payer_name=body.name, about=body.service, amount=body.amount, method=body.method, paid_on=today(),
                  receipt_no=next_number(s, m.Payment.receipt_no, "DSK", today()), created_by=user.username)
    s.add(p)
    s.flush()
    audit(s, user.username, "payment", p.id, "desk_receive", after={"desk": d.name, "service": body.service, "amount": str(body.amount)})
    s.commit()
    return {"receipt_no": p.receipt_no, "amount": f"{p.amount:.3f}"}


@router.get("/desks/payments")
def payments(desk_id: int | None = None, open: bool = False, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    stmt = select(m.Payment, m.Desk.name, m.Settlement.day).join(m.Desk, m.Desk.id == m.Payment.desk_id).outerjoin(
        m.Settlement, m.Settlement.id == m.Payment.settlement_id).where(m.Payment.kind == "desk")
    if desk_id:
        stmt = stmt.where(m.Payment.desk_id == desk_id)
    if open:
        stmt = stmt.where(m.Payment.settlement_id.is_(None))
    return [{"receipt_no": p.receipt_no, "day": p.paid_on, "desk": desk, "about": p.about, "name": p.payer_name, "amount": f"{p.amount:.3f}", "method": p.method, "by": p.created_by,
             "settled": day} for p, desk, day in s.execute(stmt.order_by(m.Payment.id.desc()).limit(100))]


class Settle(BaseModel):
    total: Decimal  # what the staff saw and counted


@router.post("/desks/{desk_id}/settle")
def settle(desk_id: int, body: Settle, user: m.User = Depends(require("desks.settle")), s: Session = Depends(get_db)):
    d = _desk(s, desk_id, lock=True)  # no new collection can slip in while settling
    rows = s.scalars(select(m.Payment).where(m.Payment.kind == "desk", m.Payment.desk_id == d.id, m.Payment.settlement_id.is_(None))).all()
    by: dict[str, Decimal] = {}
    for p in rows:
        by[p.method] = by.get(p.method, ZERO) + p.amount
    total = money(sum(by.values(), ZERO))
    if not rows:
        raise HTTPException(409, "Nothing to settle")
    if total != money(body.total):
        raise HTTPException(409, f"The amount changed to BD {total:.3f}. Check it and settle again.")
    x = m.Settlement(desk_id=d.id, day=today(), total=total, by_method={k: f"{v:.3f}" for k, v in by.items()}, created_by=user.username)
    s.add(x)
    s.flush()
    for p in rows:
        p.settlement_id = x.id
    audit(s, user.username, "desk", d.id, "settle", after={"total": str(total), "payments": len(rows)})
    s.commit()
    return {"total": f"{total:.3f}", "payments": len(rows)}


@router.get("/desks/settlements")
def settlements(user: m.User = Depends(USE), s: Session = Depends(get_db)):
    return [{"id": x.id, "desk": name, "day": x.day, "total": f"{x.total:.3f}", "by_method": x.by_method, "by": x.created_by}
            for x, name in s.execute(select(m.Settlement, m.Desk.name).join(m.Desk, m.Desk.id == m.Settlement.desk_id).order_by(m.Settlement.id.desc()).limit(50))]
