"""Birthdays and wedding days of active members, for the hall screens and for greetings by message.
A member who does not want wishes (no_wishes) is never included."""
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m


def month_day(d: date) -> str:
    return f"{d:%m-%d}"


def days(kind: str, today: date, start: date | None = None, end: date | None = None) -> list[date]:
    """The days whose birthdays are shown now."""
    if kind == "week":
        a, b = today, today + timedelta(days=6)
    elif kind == "month":
        a = today.replace(day=1)
        b = (a + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    elif kind == "dates" and start:
        a, b = start, min(end or start, start + timedelta(days=365))
    else:
        a = b = today
    return [a + timedelta(days=i) for i in range(max((b - a).days, 0) + 1)]


def find(s: Session, what: str, on: list[date]) -> list[tuple[m.Member, date]]:
    """what: birthday or wedding. Members with the day it falls on, in the order of the days."""
    at: dict[str, date] = {}
    for d in on:
        at.setdefault(month_day(d), d)
        if month_day(d) == "02-28" and month_day(d + timedelta(days=1)) == "03-01":
            at.setdefault("02-29", d)  # born on 29 February: the day before 1 March in the other years
    x = m.Member
    date_ = x.date_of_wedding if what == "wedding" else x.date_of_birth
    text = func.to_char(date_, "MM-DD") if s.get_bind().dialect.name == "postgresql" else func.strftime("%m-%d", date_)
    key = text if what == "wedding" else func.coalesce(x.celebrate, text)
    out = []
    for part in (list(at)[i:i + 200] for i in range(0, len(at), 200)):
        out += [(p, at[k]) for p, k in s.execute(select(x, key).where(x.status == "active", x.no_wishes.is_(False), key.in_(part)))]
    return sorted(out, key=lambda r: (r[1], r[0].name))


def joined(s: Session, start: date, end: date | None) -> list[tuple[m.Member, date]]:
    x = m.Member
    rows = s.scalars(select(x).where(x.status == "active", x.no_wishes.is_(False), x.date_joined >= start, x.date_joined <= (end or date.max)).order_by(x.date_joined.desc(), x.name).limit(300))
    return [(p, p.date_joined) for p in rows]
