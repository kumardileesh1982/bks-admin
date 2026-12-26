"""Membership numbers of a family. The number of the main member ends with 0. The spouse has the same number ending with 1,
and the children 2 to 9, the oldest first. Only the last digit is saved, so the numbers follow when the main number changes.
A number that was given is not changed later, because it is printed on the card."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m


def fits(main: str | None) -> bool:
    """Can this main number have family numbers?"""
    return bool(main and len(main) > 1 and main.isdigit() and main.endswith("0"))


def number_of(main: str | None, digit: int | None) -> str | None:
    return main[:-1] + str(digit) if digit and fits(main) else None


def next_main(used: list[str]) -> str:
    """The next number for a new main member: the next one that ends with 0."""
    return str((max((int(n) for n in used if n.isdigit()), default=10000) // 10 + 1) * 10)


def allocate(s: Session, member_id: int | None = None) -> int:
    """Give a number to every spouse and child without one. Returns how many got one."""
    F = m.FamilyMember
    q = select(F.member_id).where(F.active, F.digit.is_(None)).distinct()
    if member_id is not None:
        q = q.where(F.member_id == member_id)
    todo = set(s.scalars(q))
    if not todo:
        return 0
    numbers = dict(s.execute(select(m.Member.id, m.Member.member_number)).all())
    mains, people, n = set(numbers.values()), {}, 0
    for f in s.scalars(select(F).where(F.member_id == member_id) if member_id is not None else select(F).order_by(F.id)):
        if f.member_id in todo:
            people.setdefault(f.member_id, []).append(f)
    for owner, family in people.items():
        main = numbers.get(owner)
        if not fits(main):
            continue
        taken = {f.digit for f in family if f.active and f.digit}
        old = {f.digit for f in family if not f.active and f.digit}  # used by someone who left the family: only when nothing else is free
        free = lambda d: d not in taken and number_of(main, d) not in mains
        for f in sorted((f for f in family if f.active and f.digit is None), key=lambda f: (f.relation != "spouse", f.date_of_birth or date.max, f.id)):
            choice = [1] if f.relation == "spouse" else [*(d for d in range(2, 10) if d not in old), *(d for d in range(2, 10) if d in old)]
            digit = next((d for d in choice if free(d)), None)
            if digit:
                f.digit = digit
                taken.add(digit)
                n += 1
    s.flush()
    return n


def problem(main: str, relation: str, number: str) -> str | None:
    """Why this number cannot be the number of this spouse or child."""
    if not fits(main):
        return f"the main member's number {main} does not end with 0"
    if not number.isdigit() or number[:-1] != main[:-1]:
        return f"{number} does not belong to member {main}"
    if relation == "spouse" and number[-1] != "1":
        return f"the number of a spouse ends with 1, so it must be {number_of(main, 1)}"
    if relation == "child" and number[-1] in "01":
        return "the number of a child ends with 2 to 9"
    return None
