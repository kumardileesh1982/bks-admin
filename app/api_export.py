"""Everything in one Excel file, and all photos in one zip, for the admin. Written to a temporary file row by row, so a large list needs little memory."""
import os
import re
import tempfile
import zipfile
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from . import models as m
from .api_details import COLUMNS, EXTRA
from .api_members import today
from .auth import require
from .deps import get_db
from .groups import all_groups, of, vip_id
from .numbers import number_of
from .pay import words
from .reports import dues, paid_dates
from .services import audit

router = APIRouter(prefix="/admin/export")
ADMIN = require("users.manage")


def _file(suffix: str) -> str:
    f = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    f.close()
    return f.name


def _title(k: str) -> str:
    return "CPR" if k == "cpr" else (k[0].upper() + k[1:]).replace("_", " ")


@router.get("/all.xlsx")
def everything(user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    day = today()
    owed: dict[str, Decimal] = {}
    for x in dues(s, day, day, only_active=False):
        owed[x["member_number"]] = owed.get(x["member_number"], Decimal(0)) + x["due"]
    paid = paid_dates(s)
    wb = Workbook(write_only=True)

    def sheet(title: str, head: list[str], rows):
        ws = wb.create_sheet(title)
        ws.freeze_panes = "A2"
        for i in range(len(head)):
            ws.column_dimensions[chr(65 + i) if i < 26 else "A" + chr(39 + i)].width = 20
        cells = []
        for h in head:
            c = WriteOnlyCell(ws, h)
            c.font = Font(bold=True)
            cells.append(c)
        ws.append(cells)
        for r in rows:
            out = []
            for v in r:
                if isinstance(v, Decimal):
                    v = WriteOnlyCell(ws, float(v))
                    v.number_format = "0.000"
                elif isinstance(v, datetime):
                    v = v.replace(tzinfo=None)
                elif isinstance(v, str):
                    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)[:32000]
                    if v.startswith("="):  # text is never run as a formula
                        v = WriteOnlyCell(ws, v)
                        v.data_type = "s"
                elif isinstance(v, bool):
                    v = "Yes" if v else ""
                out.append(v)
            ws.append(out)

    M, F, P = m.Member, m.FamilyMember, m.Payment
    member = dict((i, (n, name)) for i, n, name in s.execute(select(M.id, M.member_number, M.name)))
    who = lambda i: member.get(i, ("", ""))
    group, vip, seen = {g.id: g.name for g in all_groups(s)}, vip_id(s), {}
    for a in s.scalars(select(m.Approval).where(m.Approval.kind == "voucher").order_by(m.Approval.id)):
        seen[a.ref_id] = a
    sheet("Members", ["Member number", *map(_title, COLUMNS), *map(_title, EXTRA), "Status", "Categories", "Birthday celebrated on", "No wishes", "Paid up to", "Total due (BD)"],
          ([x.member_number, *(getattr(x, c) for c in COLUMNS), *((x.extra or {}).get(e) for e in EXTRA), x.status, ", ".join(group[g] for g in of(x.vip, x.groups, vip) if g in group), x.celebrate, x.no_wishes, paid.get(x.id), owed.get(x.member_number, Decimal(0))]
           for x in s.scalars(select(M).order_by(M.member_number).execution_options(yield_per=500))))
    names = ["relation", "name", "date_of_birth", "cpr", "mobile", "whatsapp", "email", "blood_group", "education", "profession", "designation", "company_name", "school", "interests", "in_bahrain", "working", "active"]
    sheet("Family", ["Own number", "Main member number", "Main member", *map(_title, names)], ([number_of(who(x.member_id)[0], x.digit), *who(x.member_id), *(getattr(x, c) for c in names)] for x in s.scalars(select(F).order_by(F.member_id, F.id).execution_options(yield_per=500))))
    sheet("Subscriptions", ["Member number", "Main member", "Subscription", "For", "Next month starts", "Stopped on"],
          ([*who(i), t, p or "Member", n, e] for i, t, p, n, e in s.execute(select(m.MemberSubscription.member_id, m.SubscriptionType.name, m.MemberSubscription.person, m.MemberSubscription.next_start, m.MemberSubscription.ended_on)
                                                                           .join(m.SubscriptionType, m.SubscriptionType.id == m.MemberSubscription.type_id).order_by(m.MemberSubscription.member_id))))
    span = {i: (a, b) for i, a, b in s.execute(select(m.Allocation.payment_id, func.min(m.Period.start_date), func.max(m.Period.end_date)).join(m.Period, m.Period.id == m.Allocation.period_id).group_by(m.Allocation.payment_id))}
    ledger, desk = dict(s.execute(select(m.Ledger.id, m.Ledger.name)).all()), dict(s.execute(select(m.Desk.id, m.Desk.name)).all())
    gone = set(s.scalars(select(P.reverses_id).where(P.reverses_id.is_not(None))))
    sheet("Payments", ["Receipt", "Date", "Kind", "Member number", "Name", "On account of", "From", "To", "Amount (BD)", "VAT inside (BD)", "Paid by", "Reference", "Ledger", "Desk", "Returned", "Reason", "Received by"],
          ([p.receipt_no, p.paid_on, p.kind, who(p.member_id)[0], p.payer_name or who(p.member_id)[1], p.about or "Subscription", *span.get(p.id, (None, None)), p.amount, p.vat, words(p), p.reference, ledger.get(p.ledger_id),
            desk.get(p.desk_id), "Yes" if p.id in gone or p.reverses_id else "", p.reason, p.created_by] for p in s.scalars(select(P).order_by(P.id).execution_options(yield_per=500))))
    O, B, V = m.OldPayment, m.Bill, m.Voucher
    sheet("Old payments", ["Member number", "Name", "Number", "Invoice date", "Payment date", "Paid up to", "Amount (BD)", "Paid by", "Details"],
          ([*who(x.member_id), x.number, x.invoice_date, x.paid_on, x.paid_till, x.amount, x.method, x.about] for x in s.scalars(select(O).order_by(O.id).execution_options(yield_per=500))))
    party = dict(s.execute(select(m.Party.id, m.Party.name)).all())
    got = dict(s.execute(select(m.BillAllocation.bill_id, func.sum(m.BillAllocation.amount)).group_by(m.BillAllocation.bill_id)).all())
    sheet("Invoices", ["Invoice", "Type", "Payer", "Member number", "Date", "Due date", "Total (BD)", "Received (BD)", "Cancelled"],
          ([x.number or "Not invoiced", x.invoice_type, party.get(x.party_id) or who(x.member_id)[1], who(x.member_id)[0], x.issue_date, x.due_date, x.total, Decimal(got.get(x.id) or 0), x.cancelled] for x in s.scalars(select(B).order_by(B.id).execution_options(yield_per=500))))
    sheet("Vouchers", ["Voucher", "Date", "Paid to", "On account of", "Amount (BD)", "Paid by", "Reference", "Cancelled", "By", "Approval", "Decided by"],
          ([x.number, x.paid_on, x.pay_to, x.about, x.amount, words(x), x.reference, x.cancelled, x.created_by, seen[x.id].status if x.id in seen else "", seen[x.id].decided_by if x.id in seen else ""] for x in s.scalars(select(V).order_by(V.id).execution_options(yield_per=500))))
    guest = {g.id: g for g in s.scalars(select(m.LibraryGuest))}
    sheet("Library transactions", ["Barcode", "Book number", "Book", "Member number", "Name", "Issued", "Due", "Returned"],
          ([b.barcode, b.book_no, b.name, "Guest" if l.guest_id else who(l.member_id)[0], guest[l.guest_id].name if l.guest_id else who(l.member_id)[1], l.issued_on, l.due_on, l.returned_on]
           for l, b in s.execute(select(m.Loan, m.Book).join(m.Book, m.Book.id == m.Loan.book_id).order_by(m.Loan.id).execution_options(yield_per=500))))
    sheet("Library books", ["Barcode", "Book number", "Name", "Author", "Category", "Publisher", "Issued"], ([b.barcode, b.book_no, b.name, b.author, b.category, b.publisher, b.issued] for b in s.scalars(select(m.Book).order_by(m.Book.name).execution_options(yield_per=500))))
    sheet("Library guests", ["Name", "Mobile", "Joined", "Deposit (BD)", "Refunded on"], ([g.name, g.mobile, g.joined_on, g.deposit, g.refunded_on] for g in guest.values()))
    sheet("Waive offs", ["Member number", "Name", "Months", "Reason", "Committee decision", "Requested by", "Status"], ([*who(w.member_id), len(w.period_ids), w.reason, w.committee_ref, w.requested_by, w.status] for w in s.scalars(select(m.Waiver).order_by(m.Waiver.id))))
    sheet("Status changes", ["Member number", "Name", "Status", "From", "Until", "Reason", "By"], ([*who(e.member_id), e.status, e.from_date, e.until_date, e.reason, e.created_by] for e in s.scalars(select(m.MemberStatusEvent).order_by(m.MemberStatusEvent.id))))
    sheet("Staff and guests", ["Kind", "Name", "Mobile", "Work or room", "Vehicles", "From", "Until", "Active", "Added by"],
          ([p.kind, p.name, p.mobile, p.detail, p.plates, p.start, p.end, p.active, p.created_by] for p in s.scalars(select(m.AccessPerson).order_by(m.AccessPerson.name))))
    path = _file(".xlsx")
    wb.save(path)
    audit(s, user.username, "system", 0, "export_everything")
    s.commit()
    return FileResponse(path, filename=f"BKS all data {day}.xlsx", background=BackgroundTask(os.unlink, path))


@router.get("/photos.zip")
def photos(user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    """The names fit the Bulk photo upload: 10245.jpg. Family members are 10245_Name.jpg."""
    numbers = dict(s.execute(select(m.Member.id, m.Member.member_number)).all())
    family = dict(s.execute(select(m.FamilyMember.id, m.FamilyMember.name)).all())
    keys, path, used = s.execute(select(m.Photo.member_id, m.Photo.slot).order_by(m.Photo.member_id, m.Photo.slot)).all(), _file(".zip"), set()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:  # a JPEG does not get smaller
        for member_id, slot in keys:
            number = re.sub(r"[^\w-]", "", numbers.get(member_id, str(member_id)))
            tail = "" if slot == "member" else "_" + (slot if slot in ("associate", "family") else re.sub(r"[^\w]+", "_", family.get(int(slot[1:]), slot)).strip("_"))
            name = number + tail
            if name in used:
                name += "_" + slot
            used.add(name)
            z.writestr(name + ".jpg", s.scalar(select(m.Photo.data).where(m.Photo.member_id == member_id, m.Photo.slot == slot)))
    audit(s, user.username, "system", 0, "export_photos", after={"photos": len(keys)})
    s.commit()
    return FileResponse(path, filename=f"BKS photos {today()}.zip", media_type="application/zip", background=BackgroundTask(os.unlink, path))
