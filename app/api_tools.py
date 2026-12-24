"""Excel export and update, testing-only data clear, and member status."""
from datetime import date, timedelta
from io import BytesIO

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from . import models as m
from .api_details import COLUMNS, EXTRA
from .api_members import get_member, today
from .auth import require
from .deps import get_db
from .importer import _txt, parse_date
from .services import add_subscription, audit, paid_up_to, set_member_status

router = APIRouter()
FIELDS = [c for c in COLUMNS if c != "cpr"] + EXTRA
HEADER = ["name", "member_number", "cpr"] + [f for f in FIELDS if f != "name"] + ["paid_till"]
DATES = {"date_joined", "date_of_birth", "paid_till"}


def _membership(member):
    return next((x for x in member.subscriptions if x.type.code == "membership" and not x.person), None)


def _value(member, key):
    if key == "paid_till":
        sub = _membership(member)
        return paid_up_to(sub) if sub else None
    return (member.extra or {}).get(key) if key in EXTRA else getattr(member, key)


@router.get("/admin/members.xlsx")
def export(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    wb = Workbook()
    ws = wb.active
    ws.append(HEADER)
    ws.freeze_panes = "B2"  # member name and headings stay visible
    ws.column_dimensions["A"].width = 32
    for member in s.scalars(select(m.Member).order_by(m.Member.member_number)):
        ws.append([_value(member, k) for k in HEADER])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # text is never run as a formula
    out = BytesIO()
    wb.save(out)
    audit(s, user.username, "system", 0, "export_members")
    s.commit()
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/admin/update-members")
def update_members(file: UploadFile = File(...), apply: bool = False,
                   user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    try:
        rows = load_workbook(BytesIO(file.file.read(10 * 1024 * 1024)), read_only=True, data_only=True).active.iter_rows(values_only=True)
        header = [str(c).strip() if c is not None else "" for c in next(rows)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    if not {"member_number", "cpr"} <= set(header):
        raise HTTPException(422, "The file needs the member_number and cpr columns. Download the file first and edit it.")
    changes, problems, seen = [], [], set()
    for i, row in enumerate(rows, start=2):
        r = dict(zip(header, row))
        number = _txt(r.get("member_number"))
        if not number:
            continue
        member = s.scalar(select(m.Member).where(m.Member.member_number == number))
        cpr = _txt(r.get("cpr"))
        if member is None or number in seen or (member.cpr and cpr != member.cpr):
            why = "member not found" if member is None else "listed twice" if number in seen else "CPR does not match"
            problems.append(f"Row {i} ({number}): {why}")
            continue
        seen.add(number)
        new = {}
        if cpr and not member.cpr:
            new["cpr"] = cpr
        for k in FIELDS + ["paid_till"]:
            raw = r.get(k)
            if _txt(raw) is None:
                continue
            v = parse_date(raw) if k in DATES else _txt(raw)
            col = m.Member.__table__.columns.get(k)
            limit = getattr(col.type, "length", None) if col is not None else None
            if v is None or (limit and len(v) > limit):
                problems.append(f"Row {i} ({number}): {k} is not valid")
            elif v != _value(member, k):
                new[k] = v
        if "paid_till" in new:
            used = (s.scalar(select(m.Payment.id).where(m.Payment.member_id == member.id, m.Payment.kind == "subscription").limit(1))
                    or s.scalar(select(m.Waiver.id).where(m.Waiver.member_id == member.id).limit(1)))
            if used:
                new.pop("paid_till")
                problems.append(f"Row {i} ({number}): paid_till not changed, this member has payments or waivers")
        for k, v in new.items():
            old = member.cpr if k == "cpr" else _value(member, k)
            changes.append({"member_number": number, "field": k, "old": str(old or ""), "new": str(v)})
            if not apply:
                continue
            if k == "paid_till":
                start, sub = v + timedelta(days=1), _membership(member)
                if sub is None:
                    add_subscription(s, member, "membership", start, user.username)
                else:
                    for p in list(sub.periods):
                        s.execute(delete(m.PeriodLine).where(m.PeriodLine.period_id == p.id))
                        s.execute(delete(m.Period).where(m.Period.id == p.id))
                    s.expire(sub, ["periods"])
                    sub.next_start, sub.anchor_day = start, start.day
            elif k in EXTRA:
                member.extra = {**(member.extra or {}), k: v}
            else:
                setattr(member, k, v)
        if apply and new:
            audit(s, user.username, "member", member.id, "excel_update", after={k: str(v) for k, v in new.items()})
    if apply:
        s.commit()
    return {"applied": apply, "changes": changes, "problems": problems}


def _live(s: Session) -> bool:
    return s.scalar(select(m.AuditLog.id).where(m.AuditLog.action == "go_live").limit(1)) is not None


class Confirm(BaseModel):
    confirm: str


@router.get("/admin/test-mode")
def test_mode(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    return {"live": _live(s)}


@router.post("/admin/clear-test-data")
def clear(body: Confirm, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    if _live(s):
        raise HTTPException(403, "The system is live. Member records can no longer be deleted.")
    if body.confirm != "DELETE TEST DATA":
        raise HTTPException(422, "Type DELETE TEST DATA to confirm")
    s.execute(update(m.Payment).values(reverses_id=None))
    for table in (m.Message, m.Problem, m.OfferUse, m.PrivilegeCode, m.BillAllocation, m.Bill, m.Contract, m.Allocation, m.Payment, m.Settlement, m.Voucher, m.WaiverApproval, m.Waiver, m.PeriodLine, m.Period,
                  m.MemberSubscription, m.MemberStatusEvent,
                  m.AccessOverride, m.FamilyOverride, m.MemberCard, m.Loan, m.LibraryReceipt, m.LibraryGuest, m.FamilyMember, m.MemberLogin, m.Photo, m.OldPayment):
        s.execute(delete(table))
    s.execute(delete(m.AccessLog).where(m.AccessLog.member_id.is_not(None)))
    s.execute(update(m.Book).values(issued=False))  # the loans are gone, so every book is back
    n = s.execute(delete(m.Member)).rowcount
    audit(s, user.username, "system", 0, "clear_test_data", after={"members": n})
    s.commit()
    return {"removed": n}


@router.post("/admin/go-live")
def go_live(body: Confirm, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    if body.confirm != "GO LIVE":
        raise HTTPException(422, "Type GO LIVE to confirm")
    audit(s, user.username, "system", 0, "go_live")
    s.commit()
    return {"live": True}


class Status(BaseModel):
    status: str
    until: date | None = None  # on hold only: back to active on this day
    reason: str = Field(min_length=3, max_length=300)


@router.post("/members/{member_number}/status")
def status(member_number: str, body: Status, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    if body.status not in ("active", "on_hold", "left"):
        raise HTTPException(422, "Status must be active, on_hold or left")
    if body.until and (body.status != "on_hold" or body.until <= today()):
        raise HTTPException(422, "An end date is only for On hold, and must be after today")
    set_member_status(s, get_member(s, member_number), body.status, body.reason, user.username, today(), body.until)
    s.commit()
    return {"status": body.status}
