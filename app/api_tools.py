"""Excel export and update, testing-only data clear, and member status."""
from datetime import date, timedelta
from io import BytesIO

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from . import models as m
from .api_details import COLUMNS, EXTRA
from .api_ledgers import seed_ledgers
from .api_lists import seed_lists
from .api_members import get_member, today
from .wifi.models import TABLES as WIFI
from .auth import require
from .deps import get_db
from .importer import _txt, cpr, filled, parse_date
from .jobs import start
from .reports import paid_dates
from .services import accrue_all, audit, paid_up_to, set_member_status, set_paid_till

router = APIRouter()
FIELDS = [c for c in COLUMNS if c != "cpr"] + EXTRA
HEADER = ["name", "member_number", "cpr"] + [f for f in FIELDS if f != "name"] + ["paid_till"]
DATES = {"date_joined", "date_of_birth", "date_of_wedding", "paid_till"}


def _value(member, key):
    return (member.extra or {}).get(key) if key in EXTRA else getattr(member, key)


@router.get("/admin/members.xlsx")
def export(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    wb = Workbook()
    ws = wb.active
    ws.append(HEADER)
    ws.freeze_panes = "B2"  # member name and headings stay visible
    ws.column_dimensions["A"].width = 32
    paid = paid_dates(s)
    for member in s.scalars(select(m.Member).order_by(m.Member.member_number)):
        ws.append([paid.get(member.id) if k == "paid_till" else _value(member, k) for k in HEADER])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # text is never run as a formula
    out = BytesIO()
    wb.save(out)
    audit(s, user.username, "system", 0, "export_members")
    s.commit()
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/admin/update-members")
def update_members(file: UploadFile = File(...), apply: bool = False, beside: bool = False,
                   user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    raw = file.file.read(20 * 1024 * 1024)
    work = lambda own, who: _update(own, who, raw, apply)
    return start(s, user, work) if beside else work(s, user)


def _update(s: Session, user: m.User, raw: bytes, apply: bool) -> dict:
    try:
        ws = load_workbook(BytesIO(raw), read_only=True, data_only=True).active
        ws.reset_dimensions()
        rows = filled(ws.iter_rows(values_only=True))
        header = [str(c).strip() if c is not None else "" for c in next(rows)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    if not {"member_number", "cpr"} <= set(header):
        raise HTTPException(422, "This is another kind of file. Here use only the file from the Download members button. For the BKS upload format, use the Import part at the top of this page.")
    members = {x.member_number: x for x in s.scalars(select(m.Member))}
    paid, till = paid_dates(s), {}
    used = set(s.scalars(select(m.Payment.member_id).where(m.Payment.kind == "subscription", m.Payment.member_id.is_not(None)))) | set(s.scalars(select(m.Waiver.member_id)))
    changes, problems, seen = [], [], set()
    for i, row in enumerate(rows, start=2):
        r = dict(zip(header, row))
        number = _txt(r.get("member_number"))
        if not number:
            continue
        member, code = members.get(number), cpr(r.get("cpr"))
        if member is None or number in seen or (member.cpr and code != cpr(member.cpr)):
            why = "member not found" if member is None else "listed twice" if number in seen else "CPR does not match"
            problems.append(f"Row {i} ({number}): {why}")
            continue
        seen.add(number)
        new = {}
        if code and not member.cpr:
            new["cpr"] = code
        now = lambda k: paid.get(member.id) if k == "paid_till" else _value(member, k)
        for k in FIELDS + ["paid_till"]:
            raw_ = r.get(k)
            if _txt(raw_) is None:
                continue
            v = parse_date(raw_) if k in DATES else _txt(raw_)
            col = m.Member.__table__.columns.get(k)
            limit = getattr(col.type, "length", None) if col is not None else None
            if v is None or (limit and len(v) > limit):
                problems.append(f"Row {i} ({number}): {k} is not valid")
            elif v != now(k):
                new[k] = v
        if "paid_till" in new and member.id in used:
            new.pop("paid_till")
            problems.append(f"Row {i} ({number}): paid_till not changed, this member has payments or waivers")
        for k, v in new.items():
            old = member.cpr if k == "cpr" else now(k)
            changes.append({"member_number": number, "field": k, "old": str(old or ""), "new": str(v)})
        if not apply or not new:
            continue
        for k, v in new.items():
            if k == "paid_till":
                till[member.id] = v
            elif k in EXTRA:
                member.extra = {**(member.extra or {}), k: v}
            else:
                setattr(member, k, v)
        audit(s, user.username, "member", member.id, "excel_update", after={k: str(v) for k, v in new.items()})
    if apply:
        if till:
            set_paid_till(s, till, user.username)
        s.commit()
    return {"applied": apply, "count": len(changes), "changes": changes[:300], "problem_count": len(problems), "problems": problems[:300]}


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
    for table in (m.Message, m.Problem, m.OfferUse, m.PrivilegeCode, m.PaymentClaim, m.BillAllocation, m.Bill, m.Contract, m.Allocation, m.Payment, m.Settlement, m.Voucher, m.Approval, m.WaiverApproval, m.Waiver, m.PeriodLine, m.Period,
                  m.MemberSubscription, m.MemberStatusEvent,
                  m.AccessOverride, m.FamilyOverride, m.MemberCard, m.Loan, m.LibraryReceipt, m.LibraryGuest, m.FamilyLogin, m.MemberRequest, m.FamilyMember, m.MemberLogin, m.Photo, m.OldPayment, *WIFI):
        s.execute(delete(table))
    s.execute(delete(m.AccessLog).where(m.AccessLog.member_id.is_not(None)))
    s.execute(update(m.Book).values(issued=False))  # the loans are gone, so every book is back
    n = s.execute(delete(m.Member)).rowcount
    audit(s, user.username, "system", 0, "clear_test_data", after={"members": n})
    s.commit()
    return {"removed": n}


# What can be cleared before the real start. Children come before the tables they point to.
FRESH = {
    "money": ("Payments, receipts, invoices, recurring charges, vouchers, waive offs and desk collections",
              (m.PaymentClaim, m.BillAllocation, m.Bill, m.Contract, m.Allocation, m.Payment, m.Settlement, m.Voucher, m.WaiverApproval, m.Waiver)),
    "setup": ("Settings, ledgers and bank accounts, desks, lists and message texts, back to the starting choices",
              (m.TallyLedger, m.Ledger, m.Desk, m.ListItem, m.MessageText)),
    "activity": ("Events and passes, offers, payers and sponsors, notices, hall screens, messages and reported problems",
                 (m.OfferUse, m.PrivilegeCode, m.Offer, m.EventPass, m.Event, m.Party, m.Notice, m.Display, m.Picture, m.Message, m.Problem)),
    "access": ("Gates, entry log and manual allow or block", (m.GateCommand, m.AccessLog, m.AccessDevice, m.AccessOverride, m.FamilyOverride)),
    "people": ("Staff and guests added in Access control", (m.AccessPerson,)),
    "wifi": ("Member Wi-Fi: devices, history, use and blocks", WIFI),
    "library": ("Library loans, guests and deposits. The books stay", (m.Loan, m.LibraryReceipt, m.LibraryGuest)),
    "old": ("Payment history brought from the old software", (m.OldPayment,)),
}
KEEP_KEYS = ("gateway_key", "gateway_seen", "padasala_key", "site_url")  # links to other systems, not choices


@router.get("/admin/start-fresh")
def fresh_info(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    count = lambda *tables: sum(s.scalar(select(func.count()).select_from(t)) for t in tables)
    return {"live": _live(s), "members": count(m.Member), "family": count(m.FamilyMember),
            "parts": [{"code": k, "name": name, "records": count(*tables), "on": k not in ("library", "old", "people")} for k, (name, tables) in FRESH.items()]}


class Fresh(BaseModel):
    parts: list[str] = Field(min_length=1, max_length=10)
    confirm: str


@router.post("/admin/start-fresh")
def start_fresh(body: Fresh, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    """Clear the chosen parts and keep every member with the same paid-up-to dates. Not possible after Go live."""
    parts = set(body.parts)
    if _live(s):
        raise HTTPException(403, "The system is live. Payments and settings can no longer be cleared.")
    if not parts <= set(FRESH):
        raise HTTPException(422, "Unknown choice")
    if body.confirm.strip() != "START FRESH":
        raise HTTPException(422, "Type START FRESH to confirm")
    if parts & {"setup", "activity"} and "money" not in parts:
        raise HTTPException(422, "Payments must be cleared too, because they use the desks, ledgers, events and payers")
    if "money" in parts:
        # The months are made again from the day after the paid-up-to date, so what each member owes stays the same.
        for sub in s.scalars(select(m.MemberSubscription).options(selectinload(m.MemberSubscription.periods).options(selectinload(m.Period.lines), selectinload(m.Period.allocations)))
                             .with_for_update(of=m.MemberSubscription)).all():
            sub.next_start = paid_up_to(sub) + timedelta(days=1)
        s.flush()
        s.execute(update(m.Payment).values(reverses_id=None))
    removed = {}
    for k in FRESH:
        if k in parts:
            removed[k] = sum(s.execute(delete(t).execution_options(synchronize_session=False)).rowcount for t in FRESH[k][1])
    if "money" in parts:
        s.execute(delete(m.Approval).where(m.Approval.kind.in_(("voucher", "payment"))).execution_options(synchronize_session=False))
        for t in (m.PeriodLine, m.Period):
            s.execute(delete(t).execution_options(synchronize_session=False))
    if "activity" in parts and "access" not in parts:  # the events are gone, so no gate can wait for one
        s.execute(update(m.AccessDevice).values(event_id=None, mode="members").execution_options(synchronize_session=False))
        s.execute(delete(m.Setting).where(m.Setting.key == "gate_mode").execution_options(synchronize_session=False))
    if "library" in parts:
        s.execute(update(m.Book).values(issued=False).execution_options(synchronize_session=False))
    if "setup" in parts:
        s.execute(delete(m.Setting).where(m.Setting.key.not_in(KEEP_KEYS)).execution_options(synchronize_session=False))
    s.expire_all()
    if "setup" in parts:
        seed_lists(s)
        s.flush()
        seed_ledgers(s)
        s.add(m.Setting(key="groups_seeded", value="1"))  # the categories stay with the members
    if "money" in parts:
        accrue_all(s, today())
    audit(s, user.username, "system", 0, "start_fresh", after=removed)
    s.commit()
    return {"removed": removed, "members": s.scalar(select(func.count()).select_from(m.Member))}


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
    member = get_member(s, member_number)
    if member.status in ("pending", "refused"):
        raise HTTPException(409, "This membership must be approved first")
    set_member_status(s, member, body.status, body.reason, user.username, today(), body.until)
    s.commit()
    return {"status": body.status}
