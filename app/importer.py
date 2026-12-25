"""Import members from the Odoo export. Anything doubtful goes to a review list, never guessed."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .services import add_subscription, audit


def normalize_phone(raw) -> tuple[list[str], bool]:
    """Return clean numbers and whether any number looked odd."""
    if raw is None or str(raw).strip() in ("", "nan", "None"):
        return [], False
    out, odd = [], False
    for part in re.split(r"[,/;]|\s{2,}", str(raw)):
        d = re.sub(r"\D", "", part)
        if not d:
            continue
        if len(d) == 8:
            out.append("+973" + d)
        elif d.startswith("973") and len(d) == 11:
            out.append("+" + d)
        elif d.startswith("91") and len(d) == 12:
            out.append("+" + d)
        else:
            out.append(d)
            odd = True
    return out, odd


def parse_date(v) -> date | None:
    if v is None or str(v).strip() in ("", "nan", "NaT", "None"):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y"):
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            pass
    return None


def _txt(v):
    if v is None or str(v).strip() in ("", "nan", "None", "NaT"):
        return None
    s = str(v).strip()
    return s[:-2] if re.fullmatch(r"\d+\.0", s) else s


def cpr(v) -> str | None:
    """Excel drops the zero in front of a number. A CPR has 9 digits, so the zero is put back."""
    t = _txt(v)
    return t.zfill(9) if t and t.isdigit() and 6 <= len(t) < 9 else t


def filled(rows, stop: int = 3000):
    """Rows with something in them. Some programs save a million empty rows: stop after a long empty part."""
    empty = 0
    for r in rows:
        if any(_txt(c) for c in r):
            empty = 0
            yield r
        elif (empty := empty + 1) > stop:
            return


def headings(row) -> list[str]:
    """Clean headings. A repeated one gets .1, .2 and so on: the Odoo file has three "Name" columns
    (member, proposer, seconder), and the member's name must not be replaced by the last one."""
    out, seen = [], {}
    for c in row:
        h = str(c).strip() if c is not None else ""
        n = seen.get(h, 0)
        seen[h] = n + 1
        out.append(f"{h}.{n}" if n and h else h)
    return out


BLOOD = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def blood_group(v) -> str | None:
    text = (_txt(v) or "").upper().replace("POSITIVE", "+").replace("NEGATIVE", "-").replace("VE", "")
    text = re.sub(r"[^ABO+-]", "", text)
    return text if text in BLOOD else None


def import_members(s: Session, rows, who: str = "import") -> dict:
    report = {"created": 0, "skipped_existing": 0, "review": []}
    for i, r in enumerate(rows, start=2):
        number = _txt(r.get("Member Number"))
        if not number:
            report["review"].append({"row": i, "issue": "no member number"})
            continue
        if s.scalar(select(m.Member).where(m.Member.member_number == number)):
            report["skipped_existing"] += 1
            continue
        issues = []
        mobiles, odd1 = normalize_phone(r.get("Mobile"))
        phones, odd2 = normalize_phone(r.get("Phone"))
        joined = parse_date(r.get("Date Joined"))
        upto = parse_date(r.get("Last Membership Date"))
        if not mobiles:
            issues.append("no mobile number")
        if odd1 or odd2:
            issues.append("phone number in an unexpected format")
        if joined is None:
            issues.append("no date joined")
        if upto is None:
            issues.append("no last membership date")
        if _txt(r.get("Blood Group")) and not blood_group(r.get("Blood Group")):
            issues.append("blood group not understood")
        prop = " ".join(x for x in (_txt(r.get("Name.1")), f"({_txt(r.get('Proposed By'))})" if _txt(r.get("Proposed By")) else None) if x)
        sec = " ".join(x for x in (_txt(r.get("Name.2")), f"({_txt(r.get('Seconded By'))})" if _txt(r.get("Seconded By")) else None) if x)
        mem = m.Member(member_number=number, old_member_number=_txt(r.get("Old Member Number")), title=_txt(r.get("Member Title")),
                       name=_txt(r.get("Name")) or "(no name)", cpr=_txt(r.get("CPR No.")),
                       mobile=mobiles[0] if mobiles else None, phone=phones[0] if phones else None,
                       email=_txt(r.get("Email")), address_bahrain=_txt(r.get("Flat")), address_india=_txt(r.get("India Address")),
                       profession=_txt(r.get("Field of Employment")), company_name=_txt(r.get("Company Name")),
                       proposed_by=prop or None, seconded_by=sec or None, date_joined=joined,
                       date_of_birth=parse_date(r.get("Date of Birth")), blood_group=blood_group(r.get("Blood Group")),
                       whatsapp=(normalize_phone(r.get("WhatsApp"))[0] or [None])[0], designation=(_txt(r.get("Designation")) or "")[:100] or None)
        s.add(mem)
        s.flush()
        if upto:
            add_subscription(s, mem, "membership", upto + timedelta(days=1), who)  # starts the day after paid till
        audit(s, who, "member", mem.id, "import", after={"member_number": number})
        report["created"] += 1
        if issues:
            report["review"].append({"row": i, "member_number": number, "issue": "; ".join(issues)})
    return report
