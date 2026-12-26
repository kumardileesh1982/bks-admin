"""Privilege offers, the member's privilege card, and the check page for providers (sponsors)."""
import base64
import binascii
import secrets
import time
from datetime import date, timedelta
from typing import Literal

import segno
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import grace_days
from .api_family import card_allowed
from .api_members import today
from .api_photos import data_url
from .auth import require, require_any
from .deps import get_db
from .numbers import number_of
from .reports import paid_dates
from .services import audit

router = APIRouter()
KINDS = {"discount": "Discount", "privilege": "Privilege", "free": "Free offer"}
CODE_SECONDS, AFTER_CHECK_SECONDS = 75, 300
MAX_WRONG, WRONG_SECONDS = 15, 600
_wrong: dict[int, list[float]] = {}  # wrong numbers typed by each provider


# ---- pictures ------------------------------------------------------------
class Upload(BaseModel):
    image: str = Field(max_length=900_000)  # base64 of a JPEG


def save_picture(s: Session, kind: str, owner_id: int, body: Upload):
    try:
        data = base64.b64decode(body.image, validate=True)
    except binascii.Error:
        data = b""
    if not data.startswith(b"\xff\xd8\xff"):
        raise HTTPException(422, "The picture must be a JPEG image")
    s.merge(m.Picture(kind=kind, owner_id=owner_id, data=data))


@router.get("/public/pictures/{kind}/{owner_id}")
def picture(kind: Literal["offer", "event", "notice", "party", "screen"], owner_id: int, s: Session = Depends(get_db)):
    row = s.get(m.Picture, (kind, owner_id))
    if row is None:
        raise HTTPException(404, "No picture")
    if kind == "event" and not s.get(m.Event, owner_id).public:
        raise HTTPException(404, "No picture")
    return Response(row.data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=300"})


# ---- set up --------------------------------------------------------------
class OfferIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    party_id: int
    kind: Literal["discount", "privilege", "free"]
    title: str = Field(min_length=2, max_length=200)
    terms: str | None = Field(None, max_length=500)
    start_date: date
    end_date: date
    claim: Literal["scan", "show"]
    open_to: str = Field(max_length=40)
    limit_count: int = Field(0, ge=0, le=1000)
    limit_every: Literal["day", "week", "month", "year", "total"] = "month"
    total_limit: int = Field(0, ge=0, le=1_000_000)


EVERY = {"day": "a day", "week": "a week", "month": "a month", "year": "a year", "total": "in total"}


def limits(o: m.Offer) -> str:
    one = "" if not o.limit_count else f"{'Once' if o.limit_count == 1 else str(o.limit_count) + ' times'} {EVERY[o.limit_every]} for each person"
    return ", ".join(x for x in (one, f"{o.total_limit} for everyone together" if o.total_limit else "") if x) or "No limit"


def _since(every: str, day: date) -> date:
    return {"day": day, "week": day - timedelta(days=6), "month": day.replace(day=1), "year": day.replace(month=1, day=1), "total": date.min}[every]


def _state(o: m.Offer, day: date) -> str:
    return "ended" if not o.active or o.end_date < day else "coming" if o.start_date > day else "running"


def _check(s: Session, body: OfferIn):
    if s.get(m.Party, body.party_id) is None:
        raise HTTPException(404, "No such sponsor")
    if body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start date")
    if body.open_to not in ("members", "family") and s.scalar(select(m.SubscriptionType.id).where(m.SubscriptionType.code == body.open_to)) is None:
        raise HTTPException(422, "Choose who the offer is for")
    if body.claim == "show" and (body.limit_count or body.total_limit):
        raise HTTPException(422, "Limits need the provider to check the member. Choose Provider checks, or remove the limits.")


@router.get("/offers")
def offers(user: m.User = Depends(require("offers.view")), s: Session = Depends(get_db)):
    day = today()
    uses = dict(s.execute(select(m.OfferUse.offer_id, func.count()).group_by(m.OfferUse.offer_id)).all())
    month = dict(s.execute(select(m.OfferUse.offer_id, func.count()).where(m.OfferUse.day >= day.replace(day=1)).group_by(m.OfferUse.offer_id)).all())
    posters = set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == "offer")))
    rows = s.execute(select(m.Offer, m.Party).join(m.Party, m.Party.id == m.Offer.party_id).order_by(m.Offer.end_date.desc(), m.Offer.id.desc())).all()
    return [{**{k: getattr(o, k) for k in OfferIn.model_fields}, "id": o.id, "sponsor": p.name, "state": _state(o, day), "limits": limits(o), "used": uses.get(o.id, 0),
             "used_month": month.get(o.id, 0), "poster": o.id in posters} for o, p in rows]


@router.post("/offers", status_code=201)
def add(body: OfferIn, user: m.User = Depends(require("offers.manage")), s: Session = Depends(get_db)):
    _check(s, body)
    o = m.Offer(**body.model_dump())
    s.add(o)
    s.flush()
    audit(s, user.username, "offer", o.id, "add", after=body.model_dump(mode="json"))
    s.commit()
    return {"id": o.id}


def _offer(s: Session, offer_id: int) -> m.Offer:
    o = s.get(m.Offer, offer_id)
    if o is None:
        raise HTTPException(404, "No such offer")
    return o


@router.put("/offers/{offer_id}")
def edit(offer_id: int, body: OfferIn, user: m.User = Depends(require("offers.manage")), s: Session = Depends(get_db)):
    _check(s, body)
    o = _offer(s, offer_id)
    for k, v in body.model_dump().items():
        setattr(o, k, v)
    audit(s, user.username, "offer", o.id, "edit", after=body.model_dump(mode="json"))
    s.commit()
    return {"ok": True}


@router.post("/offers/{offer_id}/end")
def end(offer_id: int, user: m.User = Depends(require("offers.manage")), s: Session = Depends(get_db)):
    _offer(s, offer_id).active = False
    audit(s, user.username, "offer", offer_id, "end")
    s.commit()
    return {"ok": True}


@router.put("/offers/{offer_id}/poster")
def poster(offer_id: int, body: Upload, user: m.User = Depends(require("offers.manage")), s: Session = Depends(get_db)):
    save_picture(s, "offer", _offer(s, offer_id).id, body)
    s.commit()
    return {"ok": True}


@router.post("/parties/{party_id}/provider-link")
def provider_link(party_id: int, new: bool = False, user: m.User = Depends(require("offers.manage")), s: Session = Depends(get_db)):
    p = s.get(m.Party, party_id)
    if p is None:
        raise HTTPException(404, "No such sponsor")
    if not p.provider_key or new:
        p.provider_key = secrets.token_urlsafe(24)
        audit(s, user.username, "party", p.id, "provider_link")
        s.commit()
    url = f"/static/check.html#{p.provider_key}"
    return {"url": url}


# ---- the member's card ---------------------------------------------------
def valid_person(s: Session, member: m.Member | None, family: m.FamilyMember | None) -> bool:
    """Offers need a paid membership. A manual allow at the gate does not count here."""
    if member is None or member.status != "active" or family and (family.member_id != member.id or not card_allowed(s, family)[0]):
        return False
    paid = paid_dates(s, member.id).get(member.id)
    return bool(paid and today() <= paid + timedelta(days=grace_days(s)))


def _open(s: Session, o: m.Offer, member: m.Member, family: m.FamilyMember | None) -> bool:
    if o.open_to == "family":
        return True
    if o.open_to == "members":
        return family is None
    return any(x.type.code == o.open_to and x.family_id == (family.id if family else None) for x in member.subscriptions)


def _left(s: Session, o: m.Offer, member_id: int, family_id: int | None) -> tuple[bool, str]:
    day = today()
    if o.limit_count:
        mine = m.OfferUse.family_id == family_id if family_id else m.OfferUse.family_id.is_(None)
        n = s.scalar(select(func.count()).select_from(m.OfferUse).where(m.OfferUse.offer_id == o.id, m.OfferUse.member_id == member_id, mine,
                                                                       m.OfferUse.day >= _since(o.limit_every, day)))
        if n >= o.limit_count:
            return False, "Already used. " + limits(o)
    if o.total_limit and s.scalar(select(func.count()).select_from(m.OfferUse).where(m.OfferUse.offer_id == o.id)) >= o.total_limit:
        return False, "All of these offers are used"
    return True, limits(o)


def running(s: Session, *where):
    day = today()
    return s.execute(select(m.Offer, m.Party).join(m.Party, m.Party.id == m.Offer.party_id)
                     .where(m.Offer.active, m.Offer.start_date <= day, m.Offer.end_date >= day, *where).order_by(m.Party.name, m.Offer.id)).all()


def card_for(s: Session, member: m.Member, family: m.FamilyMember | None) -> dict:
    now, ok = int(time.time()), valid_person(s, member, family)
    out = {"name": family.name if family else member.name, "relation": family.relation if family else "member", "member_number": (number_of(member.member_number, family.digit) if family else None) or member.member_number, "valid": ok,
           "photo": data_url(s, member.id, f"f{family.id}" if family else "member"), "seconds": 60, "code": None, "qr": None, "offers": []}
    s.execute(delete(m.PrivilegeCode).where(m.PrivilegeCode.expires < now))
    if ok:
        for _ in range(20):
            code = f"{secrets.randbelow(900000) + 100000}"
            if s.get(m.PrivilegeCode, code) is None:
                break
        token = secrets.token_urlsafe(18)
        s.add(m.PrivilegeCode(code=code, token=token, member_id=member.id, family_id=family.id if family else None, expires=now + CODE_SECONDS))
        out.update(code=code, qr=segno.make_qr("BKSP:" + token).svg_data_uri(scale=8))
        posters = set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == "offer")))
        out["offers"] = [{"id": o.id, "sponsor": p.name, "kind": KINDS[o.kind], "title": o.title, "terms": o.terms, "until": o.end_date, "claim": o.claim, "limits": limits(o),
                          "can_use": _left(s, o, member.id, family.id if family else None)[0], "poster": f"/public/pictures/offer/{o.id}" if o.id in posters else None}
                         for o, p in running(s) if _open(s, o, member, family)]
    s.commit()
    return out


# ---- the provider's page -------------------------------------------------
def _provider(s: Session, key: str) -> m.Party:
    p = s.scalar(select(m.Party).where(m.Party.provider_key == key, m.Party.active)) if key else None
    if p is None:
        raise HTTPException(404, "This link is not valid. Please ask BKS for a new one.")
    return p


class Key(BaseModel):
    key: str = Field(max_length=64)


class Check(Key):
    code: str = Field(max_length=80)


class Use(Check):
    offer_id: int


@router.post("/public/provider")
def provider(body: Key, s: Session = Depends(get_db)):
    p = _provider(s, body.key)
    month = today().replace(day=1)
    return {"name": p.name, "offers": [{"title": o.title, "kind": KINDS[o.kind], "terms": o.terms, "limits": limits(o), "claim": o.claim, "until": o.end_date,
                                        "used": s.scalar(select(func.count()).select_from(m.OfferUse).where(m.OfferUse.offer_id == o.id, m.OfferUse.day >= month))}
                                       for o, _ in running(s, m.Offer.party_id == p.id)]}


def _find_code(s: Session, p: m.Party, text: str) -> m.PrivilegeCode | None:
    now = time.time()
    tries = _wrong[p.id] = [t for t in _wrong.get(p.id, []) if now - t < WRONG_SECONDS]
    if len(tries) >= MAX_WRONG:
        raise HTTPException(429, "Too many wrong numbers. Please wait 10 minutes.")
    text = text.strip()
    q = select(m.PrivilegeCode).where(m.PrivilegeCode.token == text[5:]) if text.startswith("BKSP:") else select(m.PrivilegeCode).where(
        m.PrivilegeCode.code == "".join(c for c in text if c.isdigit()))
    row = s.scalar(q.with_for_update())
    if row is None or row.expires < now or row.party_id not in (None, p.id):
        tries.append(now)
        return None
    return row


@router.post("/public/provider/check")
def check(body: Check, s: Session = Depends(get_db)):
    """Says only whether it is a valid member and which offers apply. No name, number or photo."""
    p = _provider(s, body.key)
    row = _find_code(s, p, body.code)
    member, family = (s.get(m.Member, row.member_id), s.get(m.FamilyMember, row.family_id) if row.family_id else None) if row else (None, None)
    if not row or not valid_person(s, member, family):
        return {"valid": False, "message": "Not valid. Ask the member to open the card again and read the new number."}
    row.party_id, row.expires = p.id, int(time.time()) + AFTER_CHECK_SECONDS  # time to finish the sale
    s.commit()
    out = []
    for o, _ in running(s, m.Offer.party_id == p.id, m.Offer.claim == "scan"):
        if _open(s, o, member, family):
            ok, text = _left(s, o, row.member_id, row.family_id)
            out.append({"id": o.id, "title": o.title, "kind": KINDS[o.kind], "terms": o.terms, "can_use": ok, "note": text})
    return {"valid": True, "offers": out}


@router.post("/public/provider/use")
def use(body: Use, s: Session = Depends(get_db)):
    p = _provider(s, body.key)
    row = _find_code(s, p, body.code)
    if row is None or row.party_id != p.id:
        raise HTTPException(409, "The number has expired. Check the member again.")
    o = s.get(m.Offer, body.offer_id, with_for_update=True, populate_existing=True)  # one at a time, so a limit cannot be passed
    member, family = s.get(m.Member, row.member_id), s.get(m.FamilyMember, row.family_id) if row.family_id else None
    if o is None or o.party_id != p.id or o.claim != "scan" or _state(o, today()) != "running" or not valid_person(s, member, family) or not _open(s, o, member, family):
        raise HTTPException(409, "This offer cannot be used")
    ok, text = _left(s, o, row.member_id, row.family_id)
    if not ok:
        raise HTTPException(409, text)
    s.add(m.OfferUse(offer_id=o.id, member_id=row.member_id, family_id=row.family_id, day=today()))
    s.commit()
    return {"title": o.title}
