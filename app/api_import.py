"""Import from Excel or CSV with a window to match the columns. For members, spouses and children, payments of the old software, account receipts and library loans.

The file is sent twice: first to read the headings, then with the chosen matching, as a preview or for real. Nothing is kept in between.
Only the columns that were matched are changed, and an empty cell never removes anything.
"""
import csv
import json
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import BytesIO, StringIO

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_details import COLUMNS, EXTRA
from .api_family import child_age, new_code, too_old
from .api_members import today
from .auth import require
from .deps import get_db
from .importer import _txt, blood_group, cpr, filled, headings, normalize_phone, parse_date
from .numbers import allocate, fits, number_of, problem
from .pay import METHODS
from .jobs import start
from .reports import paid_dates
from .services import audit, set_paid_till
from .upload_format import SHEETS, own_sheets, pick, workbook

router = APIRouter(prefix="/admin/import")
ADMIN = require("users.manage")
CHILDREN = 6
LABEL = {"cpr": "CPR number", "whatsapp": "WhatsApp", "company_name": "Company", "date_joined": "Date joined", "old_member_number": "Old member number", "paid_till": "Paid up to (last membership date)",
         "emergency_bahrain": "Emergency contact Bahrain", "emergency_india": "Emergency contact India", "address_bahrain": "Bahrain address", "address_india": "India address",
         "proposed_by": "Proposed by, name", "seconded_by": "Seconded by, name", "proposed_no": "Proposed by, member number", "seconded_no": "Seconded by, member number"}
word = lambda k: LABEL.get(k) or (k[0].upper() + k[1:]).replace("_", " ")
PERSON = {"name": "name", "dob": "date of birth", "cpr": "CPR", "mobile": "mobile", "email": "email", "blood": "blood group"}
MEMBER = {k: word(k) for k in ["member_number", *(c for c in COLUMNS if c != "member_number"), "proposed_no", "seconded_no", *(e for e in EXTRA if e not in ("spouse", "children")), "paid_till"]}
MEMBER |= {f"spouse_{k}": f"Spouse, {v}" for k, v in PERSON.items()} | {f"child{i}_{k}": f"Child {i}, {v}" for i in range(1, CHILDREN + 1) for k, v in PERSON.items() if k in ("name", "dob", "cpr")}
MEMBER |= {"spouse": "Spouse, name only (old text)", "children": "All children in one cell (names with commas)"}
FAMILY = {"member_number": "Main member number", "old_member_number": "Main member, old number", "member_cpr": "Main member, CPR", "relation": "Relation (spouse, wife, son, daughter)", "name": "Name", "dob": "Date of birth",
          "cpr": "CPR number", "mobile": "Mobile", "whatsapp": "WhatsApp", "email": "Email", "blood": "Blood group", "education": "Highest education", "profession": "Profession", "designation": "Designation",
          "company_name": "Company", "school": "School", "interests": "Areas of interest", "family_number": "Own membership number of the spouse or child"}
PAYMENTS = {"member_number": "Member number", "old_member_number": "Old member number", "member_cpr": "Member CPR", "number": "Invoice or receipt number", "invoice_date": "Invoice date", "paid_on": "Payment date",
            "amount": "Amount", "method": "Payment method", "about": "Details", "paid_till": "Paid up to"}
RECEIPTS = {"number": "Receipt number", "paid_on": "Receipt date", "name": "Received from", "member_number": "Member number", "ledger": "Ledger", "about": "On account of", "amount": "Amount",
            "vat": "VAT percent inside the amount", "method": "Payment method", "bank": "Bank account", "reference": "Reference number"}
LOANS = {"barcode": "Barcode", "book_no": "Book number", "member_number": "Member number", "old_member_number": "Old member number", "member_cpr": "Member CPR", "guest_mobile": "Guest mobile",
         "issued_on": "Issued date", "due_on": "Due date", "returned_on": "Returned date"}
BOOKS = {"barcode": "Barcode", "book_no": "Book number", "name": "Name of the book", "author": "Author", "category": "Category", "publisher": "Publisher", "state": "State (Issued, or empty)"}
KINDS = {"members": ("Members (with spouse and children in the same row, if any)", MEMBER, ["member_number"]), "family": ("Spouses and children", FAMILY, ["name"]),
         "payments": ("Old payments and invoice dates", PAYMENTS, ["number"]),
         "receipts": ("Account receipts, not membership (counted in the accounts)", RECEIPTS, ["number", "paid_on", "name", "ledger", "about", "amount", "method"]),
         "books": ("Library books", BOOKS, ["barcode", "name"]),
         "loans": ("Library transactions (books issued and returned)", LOANS, ["issued_on"])}
# Headings seen in the Odoo and Jotform files, in small letters, for the first guess.
GUESS = {"members": {"member number": "member_number", "membership number": "member_number", "membership no": "member_number", "member no": "member_number", "old member number": "old_member_number", "old membership number": "old_member_number",
                     "member title": "title", "cpr no": "cpr", "cpr no.": "cpr", "cpr number": "cpr", "flat": "address_bahrain", "address": "address_bahrain", "india address": "address_india", "field of employment": "profession", "company name": "company_name",
                     "name.1": "proposed_by", "proposed by": "proposed_no", "name.2": "seconded_by", "seconded by": "seconded_no", "last membership date": "paid_till", "paid till": "paid_till", "paid up to": "paid_till", "full name": "name",
                     "spouse name": "spouse_name", "wife name": "spouse_name", "spouse": "spouse_name", "spouse dob": "spouse_dob", "spouse date of birth": "spouse_dob", "spouse cpr": "spouse_cpr", "spouse mobile": "spouse_mobile",
                     "children": "children", "highest education": "education", "district": "kerala_district", "phone number": "mobile", "whatsapp number": "whatsapp", "vehicle numbers": "vehicles"},
         "family": {"member number": "member_number", "main member": "member_number", "membership number": "member_number", "parent": "member_number", "relationship": "relation", "relation type": "relation", "date of birth": "dob", "birthday": "dob", "cpr no.": "cpr",
                    "cpr no": "cpr", "blood group": "blood", "company": "company_name", "own number": "family_number", "family number": "family_number", "associate number": "family_number", "associate membership number": "family_number", "family member": "name", "family name": "name", "school name": "school"},
         "payments": {"member number": "member_number", "membership number": "member_number", "invoice number": "number", "receipt number": "number", "number": "number", "invoice/bill date": "invoice_date", "invoice date": "invoice_date", "payment date": "paid_on",
                      "date": "paid_on", "total": "amount", "amount total": "amount", "total signed": "amount", "journal": "method", "payment method": "method", "last membership date": "paid_till", "paid till": "paid_till", "description": "about", "reference": "about"},
         "receipts": {"number": "number", "date": "paid_on", "payment date": "paid_on", "customer": "name", "partner": "name", "payer": "name", "description": "about", "total": "amount", "journal": "method", "vat": "vat"},
         "books": {"book no": "book_no", "book no.": "book_no", "name": "name", "title": "name", "book name": "name", "state": "state"},
         "loans": {"member": "member_number", "membership number": "member_number", "book no": "book_no", "book no.": "book_no", "issue date": "issued_on", "return date": "returned_on"}}


def _read(raw: bytes, name: str, kind: str) -> tuple[list[str], list[tuple]]:
    try:
        if name.lower().endswith(".csv"):
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252")
            rows = list(filled(tuple(r) for r in csv.reader(StringIO(text))))
        else:
            ws = pick(load_workbook(BytesIO(raw), read_only=True, data_only=True), kind)
            ws.reset_dimensions()  # some programs write a wrong size
            rows = list(filled(ws.iter_rows(values_only=True)))
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) or CSV file")
    if len(rows) < 2:
        raise HTTPException(422, "There is nothing to import in this sheet. Fill it from row 2.")
    return headings(rows[0]), rows[1:]


def _clean(h: str) -> str:
    return re.sub(r"\s+", " ", h.lower().replace("_", " ")).strip(" *:")


def _guess(kind: str, heads: list[str]) -> dict[str, str]:
    """field: heading"""
    fields, known, out = KINDS[kind][1], GUESS[kind], {}
    names = {**{_clean(v): k for k, v in fields.items()}, **{_clean(k): k for k in fields}, **known}
    for h in heads:
        c = _clean(h)
        k = names.get(c)
        if k is None and kind == "members" and (x := re.fullmatch(r"(?:child|son|daughter|kid)\s*(\d)\s*(.*)", c)) and int(x[1]) <= CHILDREN:
            rest = x[2]
            k = f"child{x[1]}_" + ("dob" if "birth" in rest or "dob" in rest else "cpr" if "cpr" in rest else "name")
        if k and k not in out:
            out[k] = h
    return out


@router.get("/kinds")
def kinds(user: m.User = Depends(ADMIN)):
    return [{"kind": k, "label": v[0]} for k, v in KINDS.items()]


@router.get("/format.xlsx")
def format_file(user: m.User = Depends(ADMIN)):
    """An empty file with the right headings, a sheet for each kind, and a guide."""
    return Response(workbook(KINDS), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/read")
def read(kind: str = Form(...), file: UploadFile = File(...), user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    if kind != "auto" and kind not in KINDS:
        raise HTTPException(422, "Unknown kind")
    raw, name = file.file.read(20 * 1024 * 1024), file.filename or ""
    if kind != "auto":
        return _look(kind, *_read(raw, name, kind))
    found = own_sheets(raw)
    if not found:
        raise HTTPException(422, "This is not the BKS upload format. Choose what is in the file, and read it again.")
    parts, empty = [], []
    for k in found:
        try:
            parts.append(_look(k, *_read(raw, name, k)))
        except HTTPException:
            empty.append(SHEETS[k])
    if not parts:
        raise HTTPException(422, "All sheets are empty. Fill them from row 2, save the file and choose it again.")
    return {"parts": parts, "empty": empty}


def _look(kind: str, heads: list[str], rows: list[tuple]) -> dict:
    sample = {h: next((str(_txt(r[i])) for r in rows[:200] if i < len(r) and _txt(r[i])), "") for i, h in enumerate(heads) if h}
    return {"kind": kind, "label": KINDS[kind][0], "sheet": SHEETS[kind], "rows": len(rows), "headings": [h for h in heads if h], "sample": {k: v[:60] for k, v in sample.items()}, "fields": [{"key": k, "label": v} for k, v in KINDS[kind][1].items()],
            "guess": _guess(kind, heads), "required": KINDS[kind][2]}


class Work:
    """One run: finds members quickly, and collects what changes and what is wrong."""

    def __init__(self, s: Session, user: m.User, mode: str):
        self.s, self.user, self.mode = s, user, mode
        self.changes, self.problems, self.created, self.updated, self.family = [], [], 0, 0, 0
        everyone = s.scalars(select(m.Member)).all()
        self.by_number = {x.member_number: x for x in everyone}
        self.by_old = {x.old_member_number: x for x in everyone if x.old_member_number}
        self.by_cpr = {cpr(x.cpr): x for x in everyone if x.cpr}
        self.people: dict[int, list] = {}
        for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.active)):
            self.people.setdefault(f.member_id, []).append(f)
        self.paid = set(s.scalars(select(m.Payment.member_id).where(m.Payment.kind == "subscription", m.Payment.member_id.is_not(None)))) | set(s.scalars(select(m.Waiver.member_id)))
        self.moved, self.counted = set(), set()
        self.given: dict[int, m.FamilyMember] = {}
        self.odd: list[tuple[int, str]] = []  # main numbers that do not end with 0
        self.age, self.till, self.now_paid = child_age(s), {}, paid_dates(s)

    def note(self, who: str, field: str, old, new):
        if len(self.changes) < 300:
            self.changes.append({"who": who, "field": field, "old": str(old if old is not None else ""), "new": str(new)})

    def wrong(self, row: int, text: str):
        self.problems.append(f"Row {row}: {text}")

    def member(self, r: dict) -> m.Member | None:
        for key, table in (("member_number", self.by_number), ("old_member_number", self.by_old), ("member_cpr", self.by_cpr)):
            if r.get(key):
                found = table.get(r[key]) or (self.by_old.get(r[key]) if key == "member_number" and r[key] not in self.by_number else None)
                if found:
                    return found
        return None

    def put(self, x, label: str, values: dict, row: int) -> dict:
        """Set what is different. Returns what changed."""
        out = {}
        for k, v in values.items():
            col = type(x).__table__.columns.get(k)
            size = getattr(col.type, "length", None)
            if isinstance(v, str) and size and len(v) > size:
                self.wrong(row, f"{word(k)} is too long")
                continue
            if v is not None and getattr(x, k) != v:
                self.note(label, word(k), getattr(x, k), v)
                setattr(x, k, v)
                out[k] = str(v)
        return out

    def person(self, member: m.Member, relation: str, v: dict, row: int):
        """Add or update a spouse or child."""
        name = v.get("name")
        if not name or len(name) < 2:
            return
        mine = self.people.setdefault(member.id, [])
        found = next((f for f in mine if v.get("cpr") and cpr(f.cpr) == v["cpr"]), None) or next((f for f in mine if f.name.strip().lower() == name.lower()), None)
        dob = parse_date(v.get("dob"))
        if v.get("dob") and dob is None:
            self.wrong(row, f"{name}: the date of birth is not understood")
        if relation == "child" and dob and not found and too_old(dob, today(), self.age):
            self.wrong(row, f"{name}: a child over {self.age} is not added")
            return
        phone = lambda k: (normalize_phone(v.get(k))[0] or [None])[0]
        values = {"cpr": v.get("cpr"), "date_of_birth": dob, "mobile": phone("mobile"), "whatsapp": phone("whatsapp"), "email": v.get("email"), "blood_group": blood_group(v.get("blood")),
                  **{k: v.get(k) for k in ("education", "profession", "designation", "company_name", "school", "interests")}}
        if values["cpr"] and (found is None or found.in_bahrain is None):
            values["in_bahrain"] = True
        if relation == "spouse" and values["company_name"] and (found is None or found.working is None):
            values["working"] = True
        if found:
            self.number(member, found, v.get("family_number"), row)
            if self.mode != "add" and self.put(found, f"{found.name} ({member.member_number})", values, row):
                self.updated += 1
            return
        if self.mode == "update":
            return
        if relation == "spouse" and any(f.relation == "spouse" for f in mine):
            self.wrong(row, f"{name}: member {member.member_number} already has a spouse")
            return
        f = m.FamilyMember(member_id=member.id, relation=relation, name=name[:200], code=new_code("F"), active=True)
        self.s.add(f)
        mine.append(f)
        self.number(member, f, v.get("family_number"), row)
        self.family += 1
        self.note(f"{member.member_number} {member.name}", "Spouse" if relation == "spouse" else "Child", "", name)
        n = len(self.changes)
        self.put(f, name, values, row)
        del self.changes[n:]  # one line is enough for a new person

    def number(self, member: m.Member, f: m.FamilyMember, number: str | None, row: int):
        """The own number from the file. Without it, finish() gives the next one."""
        if not number or number_of(member.member_number, f.digit) == number or f.digit and self.mode == "add":
            return
        wrong = problem(member.member_number, f.relation, number) or ("another main member has this number" if number in self.by_number else None)
        digit = int(number[-1]) if not wrong else 0
        holder = next((x for x in self.people.get(member.id, []) if digit and x is not f and x.digit == digit), None)
        if holder is not None and id(holder) in self.given:
            wrong = f"{number} is written for two people"
        if wrong:
            self.wrong(row, f"{f.name}: {wrong}")
            return
        if holder is not None:
            holder.digit = None  # gets another one at the end
        if f.id:
            self.note(f"{f.name} ({member.member_number})", "Own number", number_of(member.member_number, f.digit), number)
            self.updated += 1
        f.digit = digit
        self.given[id(f)] = f

    def paid_till(self, member: m.Member, day: date | None, row: int):
        """Kept until finish(), so all members are changed in a few steps."""
        now = self.now_paid.get(member.id)
        if day is None or day == now:
            return
        if member.id in self.paid:
            self.wrong(row, f"{member.member_number}: paid up to is not changed, because payments or waive offs are saved here")
            return
        if now is not None:
            self.note(f"{member.member_number} {member.name}", "Paid up to", now, day)
        self.moved.add(member.id)
        self.till[member.id] = day

    def finish(self):
        self.updated += len(self.moved - self.counted)  # members where only the paid-up-to date is new
        if self.till:
            set_paid_till(self.s, self.till, self.user.username)
        self.s.flush()
        allocate(self.s)
        if self.odd:
            row, number = self.odd[0]
            self.wrong(row, f"{number}: the number is saved, but it does not end with 0, so the family cannot get numbers" + (f". The same for {len(self.odd) - 1} more" if len(self.odd) > 1 else ""))


def _members(w: Work, rows: list[tuple[int, dict]]):
    seen, later = set(), []
    for i, r in rows:
        number = r.get("member_number")
        if not number:
            w.wrong(i, "no member number")
            continue
        if number in seen or len(number) > 20:
            w.wrong(i, f"{number}: listed twice, or too long")
            continue
        seen.add(number)
        x, new = w.by_number.get(number), False
        if x is not None and r.get("cpr") and x.cpr and cpr(x.cpr) != r["cpr"]:
            w.wrong(i, f"{number}: the CPR does not match")
            continue
        values = {}
        for k in COLUMNS:
            v = r.get(k)
            if v is None or k in ("member_number", "proposed_by", "seconded_by"):
                continue
            if k.startswith("date_"):
                v = parse_date(v)
            elif k in ("mobile", "whatsapp", "phone"):
                v = (normalize_phone(v)[0] or [None])[0]
            elif k == "blood_group":
                v = blood_group(v)
            if v is None:
                w.wrong(i, f"{number}: {word(k)} is not understood")
            else:
                values[k] = v
        for k in ("proposed", "seconded"):
            text = " ".join(filter(None, (r.get(f"{k}_by"), f"({r[k + '_no']})" if r.get(f"{k}_no") else None)))
            if text:
                values[f"{k}_by"] = text
        other = w.by_cpr.get(values.get("cpr")) if values.get("cpr") else None
        if other is not None and other is not x:
            w.wrong(i, f"{number}: this CPR belongs to member {other.member_number}")
            continue
        if x is None:
            if w.mode == "update":
                w.wrong(i, f"{number}: no such member")
                continue
            if not values.get("name"):
                w.wrong(i, f"{number}: no name")
                continue
            x, new = m.Member(member_number=number, name=values["name"][:200], extra={}), True
            w.s.add(x)
            w.by_number[number] = x
            w.created += 1
            if number.isdigit() and not fits(number):
                w.odd.append((i, number))
            w.note(f"{number} {x.name}", "New member", "", x.name)
        n = len(w.changes)
        if new or w.mode != "add":
            changed = w.put(x, f"{number} {x.name}", values, i)
            extra = {k: r[k] for k in EXTRA if r.get(k) and (x.extra or {}).get(k) != r[k]}
            if extra:
                for k, v in extra.items():
                    w.note(f"{number} {x.name}", word(k), (x.extra or {}).get(k), v)
                x.extra = {**(x.extra or {}), **extra}
            if x.cpr:
                w.by_cpr[cpr(x.cpr)] = x
            if new:
                del w.changes[n:]
            elif changed or extra:
                w.updated += 1
                w.counted.add(x.id)
                audit(w.s, w.user.username, "member", x.id, "import_update", after={**changed, **extra})
        later.append((i, r, x, new))
    w.s.flush()  # the new members get their numbers inside the database together
    for i, r, x, new in later:
        number = x.member_number
        if new or w.mode != "add":
            w.paid_till(x, parse_date(r.get("paid_till")), i)
            if r.get("paid_till") and parse_date(r["paid_till"]) is None:
                w.wrong(i, f"{number}: the paid up to date is not understood")
        if new:
            w.counted.add(x.id)
            audit(w.s, w.user.username, "member", x.id, "import", after={"member_number": number})
        part = lambda p: {k: r.get(f"{p}_{k}") for k in PERSON}
        w.person(x, "spouse", part("spouse") if r.get("spouse_name") else {"name": r.get("spouse")}, i)
        for c in range(1, CHILDREN + 1):
            w.person(x, "child", part(f"child{c}"), i)
        for name in re.split(r"[,;\n]", r.get("children") or ""):
            w.person(x, "child", {"name": name.strip()}, i)


RELATION = {"spouse": "spouse", "wife": "spouse", "husband": "spouse", "associate": "spouse", "child": "child", "son": "child", "daughter": "child", "children": "child", "kid": "child"}


def _family(w: Work, rows: list[tuple[int, dict]]):
    main = None
    for i, r in rows:
        if any(r.get(k) for k in ("member_number", "old_member_number", "member_cpr")):
            main = w.member(r)
            if main is None:
                w.wrong(i, "the main member is not found")
        elif main is None:
            w.wrong(i, "no main member")  # otherwise the row belongs to the member above, as in an Odoo export
        if main is None or not r.get("name"):
            continue
        relation = next((v for k, v in RELATION.items() if k in (r.get("relation") or "").lower()), None)
        if relation is None:
            w.wrong(i, f"{r['name']}: the relation is not understood. Use spouse, wife, husband, son, daughter or child")
            continue
        w.person(main, relation, r, i)


def _payments(w: Work, rows: list[tuple[int, dict]]):
    have = {(p.member_id, p.number): p for p in w.s.scalars(select(m.OldPayment))}
    till: dict[int, tuple[date, int]] = {}
    for i, r in rows:
        member, number = w.member(r), r.get("number")
        if member is None:
            w.wrong(i, "the member is not found")
            continue
        if number is None:
            w.wrong(i, f"{member.member_number}: no invoice or receipt number")
            continue
        values = {k: parse_date(r.get(k)) for k in ("invoice_date", "paid_on", "paid_till")}
        for k in values:
            if r.get(k) and values[k] is None:
                w.wrong(i, f"{number}: {word(k)} is not understood")
        if r.get("amount"):
            try:
                values["amount"] = Decimal(re.sub(r"[^\d.\-]", "", r["amount"])).quantize(Decimal("0.001"))
            except InvalidOperation:
                w.wrong(i, f"{number}: the amount is not understood")
        values.update(method=r.get("method"), about=(r.get("about") or "")[:300] or None)
        p = have.get((member.id, number[:50]))
        if p is None:
            if w.mode == "update":
                w.wrong(i, f"{number}: not in the system yet")
                continue
            p = have[(member.id, number[:50])] = m.OldPayment(member_id=member.id, number=number[:50])
            w.s.add(p)
            w.created += 1
            w.note(f"{member.member_number} {member.name}", "Old payment", "", number)
            n = len(w.changes)
            w.put(p, number, values, i)
            del w.changes[n:]
        elif w.mode != "add" and w.put(p, f"{member.member_number} {number}", values, i):
            w.updated += 1
        if values["paid_till"] and values["paid_till"] > till.get(member.id, (date.min, 0))[0]:
            till[member.id] = (values["paid_till"], i)
    for x in list(w.by_number.values()):
        if x.id in till:
            w.paid_till(x, *till[x.id])


def _amount(text: str | None) -> Decimal | None:
    try:
        v = Decimal((text or "").upper().replace("BD", "").replace(",", "").strip()).quantize(Decimal("0.001"))
        return v if 0 < v <= 1_000_000 else None
    except InvalidOperation:
        return None


def _receipts(w: Work, rows: list[tuple[int, dict]]):
    """Real receipts of the accounts, with their own old numbers. A saved receipt is never changed, so a row that is already here is left out."""
    s = w.s
    have = set(s.scalars(select(m.Payment.receipt_no)))
    ledgers = {x.name.lower(): x for x in s.scalars(select(m.Ledger).where(m.Ledger.active))}
    parties = {x.name.lower(): x.id for x in s.scalars(select(m.Party))}
    made = []
    ways = {**{k: k for k in METHODS}, **{v.lower(): k for k, v in METHODS.items()}, "benefit pay": "benefitpay", "benefit": "benefitpay", "transfer": "bank", "check": "cheque"}
    for i, r in rows:
        number, name, about, day, amount = (r.get("number") or "").replace("/", "-"), r.get("name"), r.get("about"), parse_date(r.get("paid_on")), _amount(r.get("amount"))
        ledger, bank = ledgers.get((r.get("ledger") or "").lower()), ledgers.get((r.get("bank") or "").lower())
        way, vat = ways.get((r.get("method") or "").lower()), {None: 0, "0": 0, "0%": 0, "10": 10, "10%": 10, "0.1": 10}.get(r.get("vat"))
        member = w.member(r) if r.get("member_number") else None
        why = ("no receipt number" if not number else f"{number}: already saved, or twice in the file" if number in have else
               f"{number}: the number is too long, or starts with BKS-, which only this system gives" if len(number) > 27 or number.upper().startswith(("BKS-", "DSK-")) else
               f"{number}: write who paid and what it is for" if not name or not about else f"{number}: the date is not understood, or is after today" if day is None or day > today() else
               f"{number}: the amount is not understood" if amount is None else f"{number}: VAT must be 0 or 10" if vat is None else
               f"{number}: the payment method must be {', '.join(METHODS.values())}" if way is None else
               f"{number}: ledger {r.get('ledger')} is not in Ledgers and banks" if ledger is None or ledger.kind not in ("income", "other") else
               f"{number}: bank account {r['bank']} is not in Ledgers and banks" if r.get("bank") and (bank is None or bank.kind != "bank") else
               f"{number}: member {r['member_number']} is not found" if r.get("member_number") and member is None else None)
        if why or w.mode == "update":
            w.wrong(i, why or f"{number}: saved receipts are not changed. Choose Only add new records.")
            continue
        have.add(number)
        party = None if member else parties.get(name.lower())
        p = m.Payment(kind="general", receipt_no=number, paid_on=day, payer_name=(member.name if member else name)[:200], member_id=member.id if member else None, party_id=party, about=about[:300], amount=amount,
                      vat=(amount * vat / (100 + vat)).quantize(Decimal("0.001"), ROUND_HALF_UP), method=way, account_id=bank.id if bank and way != "cash" else None, ledger_id=ledger.id,
                      reference=(r.get("reference") or "")[:100] or None, created_by=w.user.username)
        s.add(p)
        made.append(p)
        w.created += 1
        w.note(p.payer_name, f"Receipt {number}, {day:%d/%m/%Y}", "", f"BD {amount:.3f}")
    s.flush()
    for p in made:
        audit(s, w.user.username, "payment", p.id, "import", after={"number": p.receipt_no, "payer": p.payer_name, "amount": str(p.amount)})


def _books(w: Work, rows: list[tuple[int, dict]]):
    have = {b.barcode: b for b in w.s.scalars(select(m.Book))}
    seen = set()
    for i, r in rows:
        code, name = r.get("barcode"), r.get("name")
        if not code or not name and code not in have or code in seen or len(code) > 40:
            w.wrong(i, f"{code}: listed twice, or too long" if code and (code in seen or len(code) > 40) else f"{code}: no name" if code else "no barcode")
            continue
        seen.add(code)
        values = {k: r.get(k) for k in ("name", "book_no", "author", "category", "publisher")}
        b = have.get(code)
        if b is None:
            if w.mode == "update":
                w.wrong(i, f"{code}: this book is not in the system yet")
                continue
            b = have[code] = m.Book(barcode=code, name=name[:300], issued=(r.get("state") or "").lower() == "issued")
            w.s.add(b)
            w.created += 1
            w.note(code, "New book", "", name)
            n = len(w.changes)
            w.put(b, code, values, i)
            del w.changes[n:]
        elif w.mode != "add" and w.put(b, f"{code} {b.name}", values, i):
            w.updated += 1


def _loans(w: Work, rows: list[tuple[int, dict]]):
    """Books that were issued before. An open row puts the book out; a row with a returned date is only history."""
    s = w.s
    books, by_no = {}, {}
    for b in s.scalars(select(m.Book)):
        books[b.barcode] = b
        if b.book_no:
            by_no.setdefault(b.book_no.lower(), []).append(b)
    guests = {re.sub(r"\D", "", g.mobile)[-8:]: g for g in s.scalars(select(m.LibraryGuest))}
    have, out = {}, {}
    for l in s.scalars(select(m.Loan)):
        have[(l.book_id, l.member_id, l.guest_id, l.issued_on)] = l
        if l.returned_on is None:
            out[l.book_id] = l
    row = s.get(m.Setting, "library_days")
    days = int(row.value) if row else 14
    for i, r in rows:
        same = by_no.get((r.get("book_no") or "").lower(), [])
        b = books.get(r["barcode"]) if r.get("barcode") else same[0] if len(same) == 1 else None
        if b is None:
            w.wrong(i, f"{len(same)} copies have the book number {r['book_no']}. Write the barcode." if len(same) > 1 else f"the book {r.get('barcode') or r.get('book_no') or ''} is not found")
            continue
        member = w.member(r)
        guest = guests.get(re.sub(r"\D", "", r["guest_mobile"])[-8:]) if member is None and r.get("guest_mobile") else None
        if member is None and guest is None:
            w.wrong(i, f"{b.name}: the member or guest is not found")
            continue
        day, due, back = (parse_date(r.get(k)) for k in ("issued_on", "due_on", "returned_on"))
        if day is None or day > today() or any(r.get(k) and v is None for k, v in (("due_on", due), ("returned_on", back))) or due and due < day or back and not day <= back <= today():
            w.wrong(i, f"{b.name}: check the dates")
            continue
        who = member.name if member else guest.name
        key = (b.id, member.id if member else None, guest.id if guest else None, day)
        old = have.get(key)
        if old is not None:
            if w.mode == "add":
                continue
            changed = False
            if back and old.returned_on is None:
                w.note(who, f"{b.name}, returned", "", back)
                old.returned_on, b.issued, changed = back, False, True
                out.pop(b.id, None)
            if due and due != old.due_on:
                w.note(who, f"{b.name}, due date", old.due_on, due)
                old.due_on, changed = due, True
            w.updated += changed
            continue
        if w.mode == "update":
            w.wrong(i, f"{b.name}: this issue is not in the system yet")
            continue
        if back is None and b.id in out:
            w.wrong(i, f"{b.name}: the book is already out with someone")
            continue
        l = have[key] = m.Loan(book_id=b.id, member_id=key[1], guest_id=key[2], issued_on=day, due_on=due or day + timedelta(days=days), returned_on=back)
        s.add(l)
        if back is None:
            b.issued, out[b.id] = True, l
        w.created += 1
        w.note(who, b.name, "", f"issued {day:%d/%m/%Y}" + (f", returned {back:%d/%m/%Y}" if back else ", still out"))


@router.post("/run")
def run(kind: str = Form(""), matching: str = Form("{}"), parts: str = Form(""), mode: str = Form("both"), apply: bool = Form(False), beside: bool = Form(False), file: UploadFile = File(...),
        user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    """`beside`: do it beside the website, and answer at once with the number of the job."""
    try:
        todo = [(x["kind"], json.dumps(x["matching"])) for x in json.loads(parts)] if parts else [(kind, matching)]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "The matching is not correct")
    if not todo or any(k not in KINDS for k, _ in todo) or mode not in ("add", "update", "both"):
        raise HTTPException(422, "Unknown choice")
    todo.sort(key=lambda x: list(SHEETS).index(x[0]))  # members first, because the others belong to them
    raw, name = file.file.read(20 * 1024 * 1024), file.filename or ""

    def work(own, who):
        """All sheets together: either everything is saved, or nothing."""
        out = [_work(own, who, k, x, mode, raw, name) for k, x in todo]
        for (k, _), x in zip(todo, out):
            x["applied"] = apply
            if apply:
                audit(own, who.username, "system", 0, "import_" + k, after={i: x[i] for i in ("rows", "created", "updated", "family", "problem_count")})
        own.commit() if apply else own.rollback()  # a preview never saves anything
        return {"parts": out} if parts else out[0]
    return start(s, user, work) if beside else work(s, user)


def _work(s: Session, user: m.User, kind: str, matching: str, mode: str, raw: bytes, name: str) -> dict:
    heads, rows = _read(raw, name, kind)
    try:
        match = {k: v for k, v in json.loads(matching).items() if v}
    except (ValueError, AttributeError):
        raise HTTPException(422, "The matching is not correct")
    if not set(match) <= set(KINDS[kind][1]) or not set(match.values()) <= set(heads):
        raise HTTPException(422, "The matching does not fit this file")
    lost = [KINDS[kind][1][k] for k in KINDS[kind][2] if k not in match]
    if kind == "loans" and not {"barcode", "book_no"} & set(match):
        lost.append("Barcode")
    if kind in ("family", "payments", "loans") and not {"member_number", "old_member_number", "member_cpr", *(["guest_mobile"] if kind == "loans" else [])} & set(match):
        lost.append("the member")
    if lost:
        raise HTTPException(422, f"{SHEETS[kind]}: choose the column for " + ", ".join(lost))
    at = {k: heads.index(v) for k, v in match.items()}
    clean = [(i, {k: (cpr if k.endswith("cpr") else _keep)(r[c]) if c < len(r) else None for k, c in at.items()}) for i, r in enumerate(rows, start=2)]
    w = Work(s, user, mode)
    {"members": _members, "family": _family, "payments": _payments, "receipts": _receipts, "books": _books, "loans": _loans}[kind](w, clean)
    w.finish()
    s.flush()  # the next sheet sees what this one added
    return {"kind": kind, "sheet": SHEETS[kind], "rows": len(rows), "created": w.created, "updated": w.updated, "family": w.family, "changes": w.changes, "problems": sorted(w.problems, key=lambda p: int(p[4:].split(":")[0]))[:300], "problem_count": len(w.problems)}


def _keep(v) -> str | None:
    """Text of a cell. Dates stay readable for parse_date."""
    t = _txt(v)
    return t[:10] if t and re.fullmatch(r"\d{4}-\d\d-\d\d 00:00:00", t) else t


@router.get("/old-payments/{member_number}")
def old_payments(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    rows = s.scalars(select(m.OldPayment).join(m.Member, m.Member.id == m.OldPayment.member_id).where(m.Member.member_number == member_number)
                     .order_by(m.OldPayment.paid_on.desc(), m.OldPayment.invoice_date.desc(), m.OldPayment.id.desc()).limit(200))
    return [{"number": p.number, "invoice_date": p.invoice_date, "paid_on": p.paid_on, "paid_till": p.paid_till, "amount": f"{p.amount:.3f}" if p.amount is not None else None, "method": p.method, "about": p.about} for p in rows]
