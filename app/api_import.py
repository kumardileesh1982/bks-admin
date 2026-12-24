"""Import from Excel or CSV with a window to match the columns. For members, spouses and children, and payments of the old software.

The file is sent twice: first to read the headings, then with the chosen matching, as a preview or for real. Nothing is kept in between.
Only the columns that were matched are changed, and an empty cell never removes anything.
"""
import csv
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_details import COLUMNS, EXTRA
from .api_family import child_age, new_code, too_old
from .api_members import today
from .auth import require
from .deps import get_db
from .importer import _txt, blood_group, headings, normalize_phone, parse_date
from .services import BillingError, add_subscription, audit, correct_paid_up_to, paid_up_to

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
          "company_name": "Company", "school": "School", "interests": "Areas of interest"}
PAYMENTS = {"member_number": "Member number", "old_member_number": "Old member number", "member_cpr": "Member CPR", "number": "Invoice or receipt number", "invoice_date": "Invoice date", "paid_on": "Payment date",
            "amount": "Amount", "method": "Payment method", "about": "Details", "paid_till": "Paid up to"}
KINDS = {"members": ("Members (with spouse and children in the same row, if any)", MEMBER, ["member_number"]), "family": ("Spouses and children", FAMILY, ["name"]),
         "payments": ("Old payments and invoice dates", PAYMENTS, ["number"])}
# Headings seen in the Odoo and Jotform files, in small letters, for the first guess.
GUESS = {"members": {"member number": "member_number", "membership number": "member_number", "membership no": "member_number", "member no": "member_number", "old member number": "old_member_number", "old membership number": "old_member_number",
                     "member title": "title", "cpr no": "cpr", "cpr no.": "cpr", "cpr number": "cpr", "flat": "address_bahrain", "address": "address_bahrain", "india address": "address_india", "field of employment": "profession", "company name": "company_name",
                     "name.1": "proposed_by", "proposed by": "proposed_no", "name.2": "seconded_by", "seconded by": "seconded_no", "last membership date": "paid_till", "paid till": "paid_till", "paid up to": "paid_till", "full name": "name",
                     "spouse name": "spouse_name", "wife name": "spouse_name", "spouse": "spouse_name", "spouse dob": "spouse_dob", "spouse date of birth": "spouse_dob", "spouse cpr": "spouse_cpr", "spouse mobile": "spouse_mobile",
                     "children": "children", "highest education": "education", "district": "kerala_district", "phone number": "mobile", "whatsapp number": "whatsapp", "vehicle numbers": "vehicles"},
         "family": {"member number": "member_number", "main member": "member_number", "membership number": "member_number", "parent": "member_number", "relationship": "relation", "relation type": "relation", "date of birth": "dob", "birthday": "dob", "cpr no.": "cpr",
                    "cpr no": "cpr", "blood group": "blood", "company": "company_name", "family member": "name", "family name": "name", "school name": "school"},
         "payments": {"member number": "member_number", "membership number": "member_number", "invoice number": "number", "receipt number": "number", "number": "number", "invoice/bill date": "invoice_date", "invoice date": "invoice_date", "payment date": "paid_on",
                      "date": "paid_on", "total": "amount", "amount total": "amount", "total signed": "amount", "journal": "method", "payment method": "method", "last membership date": "paid_till", "paid till": "paid_till", "description": "about", "reference": "about"}}


def _read(file: UploadFile) -> tuple[list[str], list[tuple]]:
    raw = file.file.read(20 * 1024 * 1024)
    try:
        if (file.filename or "").lower().endswith(".csv"):
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252")
            rows = [tuple(r) for r in csv.reader(StringIO(text))]
        else:
            rows = list(load_workbook(BytesIO(raw), read_only=True, data_only=True).active.iter_rows(values_only=True))
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) or CSV file")
    rows = [r for r in rows if any(_txt(c) for c in r)]
    if len(rows) < 2:
        raise HTTPException(422, "The file is empty")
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


@router.post("/read")
def read(kind: str = Form(...), file: UploadFile = File(...), user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    if kind not in KINDS:
        raise HTTPException(422, "Unknown kind")
    heads, rows = _read(file)
    sample = {h: next((str(_txt(r[i])) for r in rows[:200] if i < len(r) and _txt(r[i])), "") for i, h in enumerate(heads) if h}
    return {"rows": len(rows), "headings": [h for h in heads if h], "sample": {k: v[:60] for k, v in sample.items()}, "fields": [{"key": k, "label": v} for k, v in KINDS[kind][1].items()],
            "guess": _guess(kind, heads), "required": KINDS[kind][2]}


class Work:
    """One run: finds members quickly, and collects what changes and what is wrong."""

    def __init__(self, s: Session, user: m.User, mode: str):
        self.s, self.user, self.mode = s, user, mode
        self.changes, self.problems, self.created, self.updated, self.family = [], [], 0, 0, 0
        everyone = s.scalars(select(m.Member)).all()
        self.by_number = {x.member_number: x for x in everyone}
        self.by_old = {x.old_member_number: x for x in everyone if x.old_member_number}
        self.by_cpr = {x.cpr: x for x in everyone if x.cpr}
        self.people: dict[int, list] = {}
        for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.active)):
            self.people.setdefault(f.member_id, []).append(f)
        self.paid = set(s.scalars(select(m.Payment.member_id).where(m.Payment.kind == "subscription", m.Payment.member_id.is_not(None)))) | set(s.scalars(select(m.Waiver.member_id)))
        self.age = child_age(s)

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
        found = next((f for f in mine if v.get("cpr") and f.cpr == v["cpr"]), None) or next((f for f in mine if f.name.strip().lower() == name.lower()), None)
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
        self.family += 1
        self.note(f"{member.member_number} {member.name}", "Spouse" if relation == "spouse" else "Child", "", name)
        n = len(self.changes)
        self.put(f, name, values, row)
        del self.changes[n:]  # one line is enough for a new person

    def paid_till(self, member: m.Member, day: date | None, row: int):
        if day is None:
            return
        sub = next((x for x in member.subscriptions if x.type.code == "membership" and not x.person), None)
        if sub is None:
            add_subscription(self.s, member, "membership", day + timedelta(days=1), self.user.username)
        elif paid_up_to(sub) != day:
            if member.id in self.paid:
                self.wrong(row, f"{member.member_number}: paid up to is not changed, because payments or waive offs are saved here")
                return
            self.note(f"{member.member_number} {member.name}", "Paid up to", paid_up_to(sub), day)
            try:
                correct_paid_up_to(self.s, sub, day)
            except BillingError as e:
                self.wrong(row, f"{member.member_number}: {e}")


def _members(w: Work, rows: list[tuple[int, dict]]):
    seen = set()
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
        if x is not None and r.get("cpr") and x.cpr and x.cpr != r["cpr"]:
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
            w.s.flush()
            w.by_number[number] = x
            w.created += 1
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
                w.by_cpr[x.cpr] = x
            if new:
                del w.changes[n:]
            elif changed or extra:
                w.updated += 1
                audit(w.s, w.user.username, "member", x.id, "import_update", after={**changed, **extra})
            w.paid_till(x, parse_date(r.get("paid_till")), i)
            if r.get("paid_till") and parse_date(r["paid_till"]) is None:
                w.wrong(i, f"{number}: the paid up to date is not understood")
        if new:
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


@router.post("/run")
def run(kind: str = Form(...), matching: str = Form(...), mode: str = Form("both"), apply: bool = Form(False), file: UploadFile = File(...),
        user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    if kind not in KINDS or mode not in ("add", "update", "both"):
        raise HTTPException(422, "Unknown choice")
    heads, rows = _read(file)
    try:
        match = {k: v for k, v in json.loads(matching).items() if v}
    except (ValueError, AttributeError):
        raise HTTPException(422, "The matching is not correct")
    if not set(match) <= set(KINDS[kind][1]) or not set(match.values()) <= set(heads):
        raise HTTPException(422, "The matching does not fit this file")
    lost = [KINDS[kind][1][k] for k in KINDS[kind][2] if k not in match]
    if lost or kind != "members" and not {"member_number", "old_member_number", "member_cpr"} & set(match):
        raise HTTPException(422, "Choose the column for: " + ", ".join(lost or ["the main member"]))
    at = {k: heads.index(v) for k, v in match.items()}
    clean = [(i, {k: _keep(r[c]) if c < len(r) else None for k, c in at.items()}) for i, r in enumerate(rows, start=2)]
    w = Work(s, user, mode)
    {"members": _members, "family": _family, "payments": _payments}[kind](w, clean)
    out = {"applied": apply, "rows": len(rows), "created": w.created, "updated": w.updated, "family": w.family, "changes": w.changes, "problems": w.problems[:300], "problem_count": len(w.problems)}
    if apply:
        audit(s, user.username, "system", 0, "import_" + kind, after={k: out[k] for k in ("rows", "created", "updated", "family", "problem_count")})
        s.commit()
    else:
        s.rollback()  # a preview never saves anything
    return out


def _keep(v) -> str | None:
    """Text of a cell. Dates stay readable for parse_date."""
    t = _txt(v)
    return t[:10] if t and re.fullmatch(r"\d{4}-\d\d-\d\d 00:00:00", t) else t


@router.get("/old-payments/{member_number}")
def old_payments(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    rows = s.scalars(select(m.OldPayment).join(m.Member, m.Member.id == m.OldPayment.member_id).where(m.Member.member_number == member_number)
                     .order_by(m.OldPayment.paid_on.desc(), m.OldPayment.invoice_date.desc(), m.OldPayment.id.desc()).limit(200))
    return [{"number": p.number, "invoice_date": p.invoice_date, "paid_on": p.paid_on, "paid_till": p.paid_till, "amount": f"{p.amount:.3f}" if p.amount is not None else None, "method": p.method, "about": p.about} for p in rows]
