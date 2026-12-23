"""Dues and paid-up-to dates for all members at once, worked out in the database."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .billing import ZERO, money
from .services import accrue_all


def _unpaid():
    """Unpaid months with their balance: the charges plus VAT, less what was paid. The same rule as services.balance."""
    lines = select(m.PeriodLine.period_id, func.sum(m.PeriodLine.amount).label("t")).where(m.PeriodLine.waived.is_(False)).group_by(m.PeriodLine.period_id).subquery()
    paid = select(m.Allocation.period_id, func.sum(m.Allocation.amount).label("t")).group_by(m.Allocation.period_id).subquery()
    left = m.Period.vat + func.coalesce(lines.c.t, 0) - func.coalesce(paid.c.t, 0)
    return (select(m.Period.subscription_id, m.Period.start_date, left.label("left"))
            .outerjoin(lines, lines.c.period_id == m.Period.id).outerjoin(paid, paid.c.period_id == m.Period.id)
            .where(m.Period.waived.is_(False), left > Decimal("0.0004")))


def paid_dates(s: Session, member_id: int | None = None) -> dict[int, date]:
    """Member id to the date the membership is paid up to."""
    u = _unpaid().subquery()
    first = select(u.c.subscription_id, func.min(u.c.start_date).label("d")).group_by(u.c.subscription_id).subquery()
    q = (select(m.MemberSubscription.member_id, func.coalesce(first.c.d, m.MemberSubscription.next_start))
         .join(m.SubscriptionType, m.SubscriptionType.id == m.MemberSubscription.type_id)
         .outerjoin(first, first.c.subscription_id == m.MemberSubscription.id)
         .where(m.SubscriptionType.code == "membership", m.MemberSubscription.person == ""))
    if member_id is not None:
        q = q.where(m.MemberSubscription.member_id == member_id)
    return {i: (d if isinstance(d, date) else date.fromisoformat(d)) - timedelta(days=1) for i, d in s.execute(q)}


def dues(s: Session, as_of: date, today: date, code: str | None = None, only_active: bool = True) -> list[dict]:
    """Every subscription not paid up to `as_of`. A date in the future is worked out but not saved."""
    accrue_all(s, min(as_of, today))
    s.commit()
    if as_of > today:
        accrue_all(s, as_of)
    try:
        months: dict[int, list] = {}
        for sub, start, left in s.execute(_unpaid().where(m.Period.start_date <= as_of)):
            months.setdefault(sub, []).append((start, money(left)))
        q = (select(m.MemberSubscription.id, m.MemberSubscription.person, m.MemberSubscription.family_id, m.SubscriptionType.code, m.SubscriptionType.name.label("sub"),
                    m.Member.member_number, m.Member.old_member_number, m.Member.name, m.Member.mobile, m.Member.email, m.Member.status)
             .join(m.Member, m.Member.id == m.MemberSubscription.member_id)
             .join(m.SubscriptionType, m.SubscriptionType.id == m.MemberSubscription.type_id).order_by(m.Member.name, m.MemberSubscription.id))
        if code:
            q = q.where(m.SubscriptionType.code == code)
        if only_active:
            q = q.where(m.Member.status == "active")
        out = []
        for r in s.execute(q):
            mine = months.get(r.id)
            if mine:
                out.append({"member_number": r.member_number, "old_member_number": r.old_member_number, "name": r.name, "mobile": r.mobile,
                            "email": r.email, "status": r.status, "code": r.code, "family_id": r.family_id, "subscription": r.sub + (f" - {r.person}" if r.person else ""),
                            "paid_up_to": min(d for d, _ in mine) - timedelta(days=1), "months": len(mine),
                            "due": money(sum((x for _, x in mine), ZERO))})
        return out
    finally:
        s.rollback()
