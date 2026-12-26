"""Detailed member search with filters, and Excel export of the chosen members."""
from collections import Counter
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import clean_plate, plates_of
from .api_access import excel
from .api_details import COLUMNS, EXTRA
from .api_members import today
from .auth import require
from .deps import get_db
from .groups import all_groups, of, vip_id
from .numbers import number_of
from .permissions import allowed
from .reports import dues, paid_dates
from .services import apply_expired_holds, audit

router = APIRouter()
# Filters where the choices are the values already used, with the number of members.
CATEGORIES = {"blood_group": "Blood group", "education": "Education", "profession": "Profession", "designation": "Designation",
              "company_name": "Company", "kerala_district": "Kerala district", "interests": "Interests", "other_clubs": "Other clubs"}
MANY = {"interests", "other_clubs"}  # several values in one field, separated by commas
BLANK = "-"
LABELS = {"own_number": "Own number", "category": "Member or associate", "groups": "Categories", "main_member": "Main member", "member_number": "Member number", "old_member_number": "Old number", "cpr": "CPR", "whatsapp": "WhatsApp", "date_joined": "Date joined",
          "company_name": "Company", "status": "Status", "subscriptions": "Subscriptions", "paid_up_to": "Paid up to", "months_due": "Months due",
          "amount_due": "Amount due (BD)", "age": "Age", "spouse": "Spouse", "children": "Children", "vehicles": "Vehicles", "address_bahrain": "Bahrain address", "address_india": "India address",
          "emergency_bahrain": "Emergency contact Bahrain", "emergency_india": "Emergency contact India"}
ORDER = ["category", "groups", "own_number", "member_number", "main_member", "old_member_number", "title", "name", "status", "mobile", "whatsapp", "phone", "email", "subscriptions", "paid_up_to",
         "months_due", "amount_due", "date_joined", "cpr", "date_of_birth", "date_of_wedding", "age", "blood_group", "education", "profession", "designation", "company_name",
         "address_bahrain", "address_india", "kerala_district", "spouse", "children", "associate_member", "vehicles", "interests", "other_clubs",
         "emergency_bahrain", "emergency_india", "proposed_by", "seconded_by"]
assert set(ORDER) >= set(COLUMNS) | set(EXTRA)


class Find(BaseModel):
    who: Literal["member", "associate", "spouse", "child", "all"] = "member"
    q: str = Field("", max_length=200)
    status: Literal["", "active", "pending", "on_hold", "left", "refused"] = ""
    group: int | None = None
    dues: Literal["", "clear", "due", "three"] = ""
    subscription: str = ""  # code, or "no:code" for members without it
    pick: dict[str, str] = {}  # one value for each category
    joined_from: date | None = None
    joined_to: date | None = None
    paid_from: date | None = None
    paid_to: date | None = None
    age_from: int | None = Field(None, ge=0, le=120)
    age_to: int | None = Field(None, ge=0, le=120)
    has: Literal["", "spouse", "children", "family", "associate", "vehicle", "photo"] = ""
    missing: Literal["", "email", "mobile", "whatsapp", "cpr", "date_of_birth", "photo", "card", "membership", "printed"] = ""
    sort: Literal["name", "member_number", "company_name", "paid_up_to", "amount_due", "date_joined", "status"] = "name"
    desc: bool | None = None  # empty: the highest amount first, everything else from A or the oldest
    page: int = Field(0, ge=0)


def _many(text) -> list[str]:
    return [x.strip() for x in str(text or "").split(",") if x.strip()]


def _age(dob: date | None, on: date) -> int | None:
    return dob and (on.year - dob.year) - ((on.month, on.day) < (dob.month, dob.day))


CATEGORY = {"member": "Member", "spouse": "Associate member (spouse)", "child": "Associate member (child)"}


def _load(s: Session, who: str = "member") -> list[dict]:
    """All members with what the filters and the export need, using a few queries."""
    day = today()
    if apply_expired_holds(s, day):
        s.commit()
    owed: dict = {}  # a member's dues include the family's, because the member pays them; an associate shows only their own
    for x, key in ((x, k) for x in dues(s, day, day, only_active=False) for k in {x["member_number"], x["family_id"]} if k is not None):
        o = owed.setdefault(key, [0, 0])
        o[0], o[1] = max(o[0], x["months"]), o[1] + x["due"]
    paid = paid_dates(s)
    subs: dict = {}
    for member_id, family_id, code, name, next_start in s.execute(select(
            m.MemberSubscription.member_id, m.MemberSubscription.family_id, m.SubscriptionType.code, m.SubscriptionType.name, m.MemberSubscription.next_start)
            .join(m.SubscriptionType, m.SubscriptionType.id == m.MemberSubscription.type_id).where(m.MemberSubscription.ended_on.is_(None))):
        subs.setdefault(("F", family_id) if family_id else ("M", member_id), {})[code] = name
    pictures = set(s.execute(select(m.Photo.member_id, m.Photo.slot)).all())
    cards = dict(s.execute(select(m.MemberCard.member_id, m.MemberCard.printed_on)).all())
    names, v = {g.id: g.name for g in all_groups(s)}, vip_id(s)
    family: dict[int, dict] = {}
    persons = s.scalars(select(m.FamilyMember).where(m.FamilyMember.active).order_by(m.FamilyMember.id)).all()
    for f in persons:
        family.setdefault(f.member_id, {"spouse": [], "child": []})[f.relation].append(f.name)
    fields = [c for c in COLUMNS if c in m.Member.__table__.columns]
    out, main = [], {}
    for r in s.execute(select(m.Member.id, m.Member.member_number, m.Member.status, m.Member.vip, m.Member.groups, m.Member.extra, *(getattr(m.Member, c) for c in fields))):
        extra, fam, o = r.extra or {}, family.get(r.id, {"spouse": [], "child": []}), owed.get(r.member_number, [0, 0])
        x = {c: getattr(r, c) for c in fields}
        x.update({k: extra.get(k) for k in EXTRA})
        x.update(id=r.id, member_number=r.member_number, status=r.status, months_due=o[0], amount_due=o[1], paid_up_to=paid.get(r.id),
                 subs=subs.get(("M", r.id), {}), age=_age(r.date_of_birth, day), photo=(r.id, "member") in pictures, card=r.id in cards, printed=cards.get(r.id), group_ids=(ids := of(r.vip, r.groups, v)), groups=", ".join(names[g] for g in ids if g in names), plates=plates_of(extra),
                 spouse=", ".join(fam["spouse"]) or extra.get("spouse"), children=", ".join(fam["child"]) or extra.get("children"),
                 key=f"M{r.id}", family_id=None, relation="member", category=CATEGORY["member"], main_member=None, own_number=r.member_number)
        main[r.id] = x
        if who in ("member", "all"):
            out.append(x)
    for f in persons if who != "member" else []:
        if who not in ("all", "associate") and f.relation != who:
            continue
        top, o = main[f.member_id], owed.get(f.id, [0, 0])
        x = dict.fromkeys(top)
        x.update({k: getattr(f, k) for k in ("name", "date_of_birth", "cpr", "mobile", "whatsapp", "email", "blood_group", "education", "profession", "designation", "company_name")})
        x.update(id=f.id, member_number=top["member_number"], old_member_number=top["old_member_number"], status=top["status"], address_bahrain=top["address_bahrain"],
                 address_india=top["address_india"], kerala_district=top["kerala_district"], months_due=o[0], amount_due=o[1], paid_up_to=None, subs=subs.get(("F", f.id), {}),
                 age=_age(f.date_of_birth, day), photo=(f.member_id, f"f{f.id}") in pictures, card=True, printed=f.printed_on, group_ids=top["group_ids"], groups=top["groups"], plates=[], key=f"F{f.id}", family_id=f.id, relation=f.relation,
                 category=CATEGORY[f.relation], main_member=top["name"], own_number=number_of(top["member_number"], f.digit))
        out.append(x)
    return out


def _match(x: dict, f: Find, words: list[str], cpr: bool) -> bool:
    if f.status and x["status"] != f.status or f.group and f.group not in x["group_ids"]:
        return False
    if f.dues == "clear" and (x["months_due"] or not x["subs"]) or f.dues == "due" and not x["months_due"] or f.dues == "three" and x["months_due"] < 3:
        return False
    if f.subscription and (f.subscription[3:] in x["subs"] if f.subscription.startswith("no:") else f.subscription not in x["subs"]):
        return False
    for k, want in f.pick.items():
        values = [v.lower() for v in (_many(x[k]) if k in MANY else [str(x[k] or "").strip()]) if v]
        if want == BLANK and values or want != BLANK and want.strip().lower() not in values:
            return False
    for low, high, v in ((f.joined_from, f.joined_to, x["date_joined"]), (f.paid_from, f.paid_to, x["paid_up_to"]), (f.age_from, f.age_to, x["age"])):
        if (low is not None or high is not None) and (v is None or low is not None and v < low or high is not None and v > high):
            return False
    own = {"spouse": x["spouse"], "children": x["children"], "family": x["spouse"] or x["children"], "associate": x["associate_member"], "vehicle": x["plates"],
           "photo": x["photo"], "card": x["card"], "membership": "membership" in x["subs"]}
    if f.has and not own[f.has] or f.missing and (own[f.missing] if f.missing in own else x[f.missing]):
        return False
    if words:
        text = " ".join(str(x[k] or "") for k in ("member_number", "own_number", "old_member_number", "name", "mobile", "whatsapp", "phone", "email", "company_name", "main_member",
                                                  "spouse", "children", *(["cpr"] if cpr else []))).lower()
        plates = " ".join(x["plates"]).lower()
        return all(w in text or clean_plate(w).lower() and clean_plate(w).lower() in plates for w in words)
    return True


@router.get("/members/categories")
def categories(user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    """The choices for each filter, taken from the members, with counts."""
    rows = [(dict(zip(CATEGORIES, r[:-1])), r[-1] or {}) for r in s.execute(select(
        *(getattr(m.Member, k) if k in m.Member.__table__.columns else m.Member.id for k in CATEGORIES), m.Member.extra))]
    out = []
    for k, label in CATEGORIES.items():
        count, shown = Counter(), {}
        for row, extra in rows:
            value = extra.get(k) if k in EXTRA else row[k]
            for v in (_many(value) if k in MANY else [str(value or "").strip()]) or [""]:
                count[v.lower()] += 1
                shown.setdefault(v.lower(), v)
        blank = count.pop("", 0)
        out.append({"key": k, "label": label, "blank": blank, "values": [{"value": shown[v], "count": n} for v, n in sorted(count.items())]})
    return out


@router.post("/members/find")
def find(body: Find, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    if not set(body.pick) <= set(CATEGORIES):
        raise HTTPException(422, "Unknown filter")
    cpr, size = allowed(user, "members.edit"), 50
    words = body.q.lower().split()[:8]
    rows = [x for x in _load(s, body.who) if _match(x, body, words, cpr)]
    rows.sort(key=lambda x: x["name"].lower())
    value = {"member_number": lambda x: (len(x["member_number"]), x["member_number"]), "amount_due": lambda x: x["amount_due"]}.get(
        body.sort, lambda x: v.lower() if isinstance(v := x[body.sort], str) else v)
    known = [x for x in rows if x[body.sort] not in (None, "")]  # empty ones stay at the end, in both directions
    blank = [x for x in rows if x[body.sort] in (None, "")]
    rows = sorted(known, key=value, reverse=body.sort == "amount_due" if body.desc is None else body.desc) + blank
    exact = body.q.strip().lower()
    if exact:  # a full member number comes first
        rows.sort(key=lambda x: exact not in ((x["own_number"] or "").lower(), x["member_number"].lower(), (x["old_member_number"] or "").lower()))
    return {"total": len(rows), "amount_due": f"{sum(x['amount_due'] for x in rows):.3f}", "keys": [x["key"] for x in rows], "size": size,
            "rows": [{k: x[k] for k in ("key", "family_id", "category", "main_member", "member_number", "own_number", "old_member_number", "name", "mobile", "company_name", "status", "group_ids", "paid_up_to", "months_due")}
                     | {"amount_due": f"{x['amount_due']:.3f}", "subscriptions": list(x["subs"].values())} for x in rows[body.page * size:(body.page + 1) * size]]}


def _label(k: str) -> str:
    return LABELS.get(k) or (k[0].upper() + k[1:]).replace("_", " ")


@router.get("/members/export-columns")
def columns(user: m.User = Depends(require("members.export")), s: Session = Depends(get_db)):
    return [{"key": k, "label": _label(k)} for k in ORDER if k != "cpr" or allowed(user, "members.edit")]


class Export(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=50000)  # M12 for a member, F3 for an associate
    columns: list[str] = Field(min_length=1, max_length=60)


@router.post("/members/export")
def export(body: Export, user: m.User = Depends(require("members.export")), s: Session = Depends(get_db)):
    keep = [k for k in ORDER if k in body.columns and (k != "cpr" or allowed(user, "members.edit"))]
    if not keep:
        raise HTTPException(422, "Choose at least one column")
    place = {n: i for i, n in enumerate(body.keys)}  # the order on the screen
    rows = sorted((x for x in _load(s, "all") if x["key"] in place), key=lambda x: place[x["key"]])

    def cell(x, k):
        if k == "subscriptions":
            return ", ".join(x["subs"].values())
        if k == "status":
            return x[k].replace("_", " ").capitalize()
        return float(x[k]) if k == "amount_due" else x[k]

    audit(s, user.username, "system", 0, "export_members", after={"rows": len(rows), "columns": keep})
    s.commit()
    return excel([_label(k) for k in keep], [[cell(x, k) for k in keep] for x in rows])
