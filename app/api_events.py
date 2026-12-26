"""Events: book the hall, set up the registration form, issue passes, and see who came."""
import hashlib
import hmac
from datetime import date, timedelta
from io import BytesIO
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import MODES
from .api_access import _qr, excel
from .api_billing import bills_for
from .api_family import new_code
from .api_library import _setting
from .api_members import get_member, today
from .api_offers import Upload, save_picture
from .auth import require, require_any
from .deps import get_db
from .importer import _txt
from .permissions import allowed
from .security import _secret
from .services import audit

router = APIRouter()
VIEW = require_any("events.manage", "events.view")
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


class FormField(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    label: str = Field(min_length=2, max_length=100)
    type: Literal["text", "number", "date", "yesno", "choice"] = "text"
    choices: list[str] = Field([], max_length=50)
    required: bool = False


class Form(BaseModel):
    """The registration form of one event. The name and mobile are always asked."""
    open: bool = False  # people can register by themselves with the link
    ask_member: bool = True  # "Are you a member?"
    ask_persons: bool = True
    max_persons: int = Field(10, ge=1, le=20)
    fields: list[FormField] = Field([], max_length=20)


class EventIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    day: date
    end_day: date | None = None  # empty: the same day
    venue: str = Field(min_length=2, max_length=100)
    starts: str = Field(pattern=TIME)
    ends: str = Field(pattern=TIME)
    entry: Literal["members", "guests_members", "guests", "reg_members", "vip", "open"] = "guests_members"
    crowd: int | None = Field(None, ge=1, le=100000)
    facilities: list[str] = Field([], max_length=50)
    public: bool = False
    note: str | None = Field(None, max_length=500)
    pass_limit: int = Field(500, ge=1, le=10000)
    approve_all: bool = False
    reentry: bool = False
    form: Form | None = None


class Registration(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    mobile: str = Field(min_length=6, max_length=20)
    persons: int = Field(1, ge=1, le=20)
    member_number: str | None = Field(None, max_length=20)
    vip: bool = False  # only staff can set this
    answers: dict[str, str] = Field({}, max_length=20)


def clock(t: str | None) -> str:
    """19:00 as 7:00 PM."""
    if not t:
        return ""
    h, mm = t.split(":")
    return f"{int(h) % 12 or 12}:{mm} {'PM' if int(h) >= 12 else 'AM'}"


def _get(s: Session, event_id: int) -> m.Event:
    e = s.get(m.Event, event_id)
    if e is None:
        raise HTTPException(404, "Event not found")
    return e


def _check(s: Session, body: EventIn, own: int = 0):
    """The calendar rule: no two bookings at the same time. The admin chooses whether that counts all venues together."""
    last = body.end_day or body.day
    begin, end = f"{body.day} {body.starts}", f"{last} {body.ends}"
    if end <= begin or (last - body.day).days > 60:
        raise HTTPException(422, "The end must be after the start")
    for f in body.form.fields if body.form else []:
        if f.type == "choice" and len([c for c in f.choices if c.strip()]) < 2:
            raise HTTPException(422, f"{f.label}: write at least two choices")
    if body.form and len({f.label.lower() for f in body.form.fields}) != len(body.form.fields):
        raise HTTPException(422, "Two questions of the form have the same name")
    if s.get_bind().dialect.name == "postgresql":
        s.execute(select(func.pg_advisory_xact_lock(740002)))  # two people booking together wait for each other
    same_venue = _setting(s, "event_all_venues", "1") != "1"
    for e in s.scalars(select(m.Event).where(m.Event.day <= last, m.Event.end_day >= body.day, m.Event.cancelled.is_(False), m.Event.id != own, m.Event.starts.is_not(None))):
        if f"{e.day} {e.starts}" < end and begin < f"{e.end_day} {e.ends}" and (not same_venue or (e.venue or "").lower() == body.venue.lower()):
            raise HTTPException(409, f"This overlaps with {e.name} ({e.venue or 'no venue'}, {e.day:%d/%m} {clock(e.starts)} to {e.end_day:%d/%m} {clock(e.ends)}). Choose another time{' or venue' if same_venue else ''}.")


def _values(body: EventIn) -> dict:
    v = body.model_dump(exclude={"form"})
    return {**v, "end_day": body.end_day or body.day, "needs_pass": body.entry in ("guests_members", "guests", "reg_members", "vip"), "form": (body.form or Form()).model_dump()}


def form_of(e: m.Event) -> Form:
    return Form(**e.form) if e.form else Form()


def form_link(e: m.Event) -> str:
    return f"/static/register.html#e={e.id}&t={_form_token(e.id)}"


def _form_token(event_id: int) -> str:
    return hmac.new(_secret().encode(), f"register:{event_id}".encode(), hashlib.sha256).hexdigest()[:24]


def _event(e: m.Event, count: dict, picture: bool) -> dict:
    n = count.get(e.id, {})
    return {**{k: getattr(e, k) for k in EventIn.model_fields}, "facilities": e.facilities or [], "id": e.id, "cancelled": e.cancelled, "past": e.end_day < today(), "needs_pass": e.needs_pass,
            "entry_name": MODES.get(e.entry, "Open to everyone"), "form": form_of(e).model_dump(), "form_link": form_link(e), "brochure": picture,
            "counts": {"pending": n.get("pending", 0), "issued": n.get("issued", 0), "entered": n.get("entered", 0), "persons": n.get("persons", 0)}}


def _counts(s: Session, *where) -> dict[int, dict]:
    out: dict = {}
    for event_id, status, used, n, persons in s.execute(select(m.EventPass.event_id, m.EventPass.status, m.EventPass.used, func.count(), func.sum(m.EventPass.persons))
                                                        .where(*where).group_by(m.EventPass.event_id, m.EventPass.status, m.EventPass.used)):
        x = out.setdefault(event_id, {})
        x[status] = x.get(status, 0) + n
        if status == "issued":
            x["persons"] = x.get("persons", 0) + persons
            if used:
                x["entered"] = n
    return out


@router.get("/events")
def events(past: bool = False, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    day = today()
    q = select(m.Event).where(m.Event.end_day < day).order_by(m.Event.day.desc()).limit(100) if past else select(m.Event).where(m.Event.end_day >= day).order_by(m.Event.day, m.Event.starts)
    count, pictures = _counts(s), set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == "event")))
    return [_event(e, count, e.id in pictures) for e in s.scalars(q)]


@router.get("/events/{event_id}")
def event(event_id: int, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    e = _get(s, event_id)
    numbers = dict(s.execute(select(m.Member.id, m.Member.member_number).where(m.Member.id.in_(select(m.EventPass.member_id).where(m.EventPass.event_id == e.id)))).all())
    passes = [{"id": p.id, "member_number": numbers.get(p.member_id), "answers": p.answers or {}, "name": p.name, "mobile": p.mobile, "persons": p.persons, "status": p.status, "code": p.code, "used": p.used, "vip": p.vip}
              for p in s.scalars(select(m.EventPass).where(m.EventPass.event_id == e.id).order_by(m.EventPass.name))]
    return {**_event(e, _counts(s, m.EventPass.event_id == e.id), s.get(m.Picture, ("event", e.id)) is not None), "passes": passes,
            "bills": bills_for(s, m.Bill.event_id == e.id) if allowed(user, "billing.view") else []}


@router.post("/events", status_code=201)
def add_event(body: EventIn, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    if body.day < today():
        raise HTTPException(422, "The date has already passed")
    _check(s, body)
    e = m.Event(**_values(body))
    s.add(e)
    s.flush()
    audit(s, user.username, "event", e.id, "add", after={"name": e.name, "day": str(e.day)})
    s.commit()
    return {"id": e.id}


@router.put("/events/{event_id}")
def edit_event(event_id: int, body: EventIn, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    e = _get(s, event_id)
    if e.cancelled:
        raise HTTPException(409, "This event is cancelled")
    _check(s, body, e.id)
    before = {k: str(getattr(e, k)) for k in ("name", "day", "end_day", "entry", "venue", "starts", "ends", "pass_limit")}
    for k, v in _values(body).items():
        setattr(e, k, v)
    audit(s, user.username, "event", e.id, "edit", before=before, after={k: str(getattr(e, k)) for k in before})
    s.commit()
    return {"ok": True}


@router.post("/events/{event_id}/cancel")
def cancel_event(event_id: int, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    """The hall is free again, and every pass stops working."""
    _get(s, event_id).cancelled = True
    audit(s, user.username, "event", event_id, "cancel")
    s.commit()
    return {"ok": True}


@router.put("/events/{event_id}/brochure")
def brochure(event_id: int, body: Upload, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    save_picture(s, "event", _get(s, event_id).id, body)
    s.commit()
    return {"ok": True}


@router.get("/events/{event_id}/list.xlsx")
def event_file(event_id: int, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    e = _get(s, event_id)
    rows = s.scalars(select(m.EventPass).where(m.EventPass.event_id == e.id).order_by(m.EventPass.name)).all()
    audit(s, user.username, "event", e.id, "export", after={"rows": len(rows)})
    s.commit()
    labels = list(dict.fromkeys([f.label for f in form_of(e).fields] + [k for p in rows for k in (p.answers or {})]))
    numbers = dict(s.execute(select(m.Member.id, m.Member.member_number)).all())
    return excel(["Name", "Mobile", "Member number", "Persons", "VIP", "Status", "Entered", *labels],
                 [[p.name, p.mobile, numbers.get(p.member_id), p.persons, "Yes" if p.vip else "", p.status.capitalize(), "Yes" if p.used else "", *((p.answers or {}).get(k) for k in labels)] for p in rows])


def _answers(form: Form, given: dict[str, str]) -> dict[str, str]:
    out = {}
    for f in form.fields:
        v = str(given.get(f.label) or "").strip()[:500]
        if not v:
            if f.required:
                raise HTTPException(422, f"Please fill in: {f.label}")
            continue
        ok = {"number": v.replace(".", "", 1).lstrip("-").isdigit(), "yesno": v in ("Yes", "No"), "choice": v in f.choices}.get(f.type, True)
        if f.type == "date":
            try:
                date.fromisoformat(v)
            except ValueError:
                ok = False
        if not ok:
            raise HTTPException(422, f"{f.label}: this answer is not correct")
        out[f.label] = v
    return out


def _register(s: Session, e: m.Event, body: Registration, member: m.Member | None, vip: bool = False):
    form = form_of(e)
    if e.cancelled or e.end_day < today():
        raise HTTPException(409, "Registration is closed")
    if e.entry in ("members", "open"):
        raise HTTPException(409, "This event needs no registration")
    if e.entry == "reg_members" and member is None:
        raise HTTPException(422, "Only members can register. Write the member number.")
    if body.persons > form.max_persons:
        raise HTTPException(422, f"At most {form.max_persons} persons in one registration")
    if s.scalar(select(m.EventPass.id).where(m.EventPass.event_id == e.id, m.EventPass.mobile == body.mobile, m.EventPass.status != "cancelled")):
        raise HTTPException(409, "This mobile number is already registered")
    s.add(m.EventPass(event_id=e.id, name=member.name if member else body.name, mobile=body.mobile, persons=body.persons, member_id=member.id if member else None, vip=vip, answers=_answers(form, body.answers)))


def _active(member: m.Member) -> m.Member:
    if member.status != "active":
        raise HTTPException(409, "This member is on hold or has left")
    return member


@router.post("/events/{event_id}/registrations", status_code=201)
def register(event_id: int, body: Registration, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    _register(s, _get(s, event_id), body, _active(get_member(s, body.member_number)) if body.member_number else None, body.vip)
    s.commit()
    return {"ok": True}


# ---- the form that people open by themselves -----------------------------
def _open_form(s: Session, event_id: int, t: str) -> m.Event:
    e = s.get(m.Event, event_id)
    if e is None or not hmac.compare_digest(t, _form_token(event_id)):
        raise HTTPException(404, "Event not found")
    return e


@router.get("/public/register/{event_id}")
def public_form(event_id: int, t: str, s: Session = Depends(get_db)):
    e = _open_form(s, event_id, t)
    form = form_of(e)
    return {"name": e.name, "day": e.day, "end_day": e.end_day, "starts": e.starts, "ends": e.ends, "venue": e.venue, "note": e.note, "members_only": e.entry == "reg_members",
            "open": form.open and e.needs_pass and not e.cancelled and e.end_day >= today(), "form": form.model_dump(), "brochure": f"/public/pictures/event/{e.id}" if e.public and s.get(m.Picture, ("event", e.id)) else None}


@router.post("/public/register/{event_id}", status_code=201)
def public_register(event_id: int, body: Registration, t: str, s: Session = Depends(get_db)):
    e = _open_form(s, event_id, t)
    if not form_of(e).open:
        raise HTTPException(409, "Registration is closed")
    body.mobile = "".join(c for c in body.mobile if c.isdigit())
    if len(body.mobile) == 8:
        body.mobile = "973" + body.mobile
    if len(body.mobile) < 9:
        raise HTTPException(422, "Write a correct mobile number")
    waiting = s.scalar(select(func.count()).select_from(m.EventPass).where(m.EventPass.event_id == e.id, m.EventPass.status != "cancelled"))
    if waiting >= e.pass_limit * 2:  # some extra for the waiting list, but never without end
        raise HTTPException(409, "Registration is full")
    member = None
    if body.member_number:
        x = s.scalar(select(m.Member).where(m.Member.member_number == body.member_number))
        ours = {"".join(c for c in (n or "") if c.isdigit())[-8:] for n in (x.mobile, x.whatsapp)} if x else set()
        if x is None or x.status != "active" or body.mobile[-8:] not in ours:  # nobody can register in the name of another member
            raise HTTPException(422, "The member number and the mobile number do not match our records. Use the mobile number registered at BKS, or ask the office.")
        member = x
    _register(s, e, body, member)
    s.commit()
    return {"ok": True}


@router.post("/events/{event_id}/import")
def import_registrations(event_id: int, file: UploadFile = File(...), user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    """Registrations from the Jotform Excel download. A mobile already registered is skipped, so the file can be uploaded again."""
    e = _get(s, event_id)
    try:
        rows = load_workbook(BytesIO(file.file.read(10 * 1024 * 1024)), read_only=True, data_only=True).active.iter_rows(values_only=True)
        titles = [str(c or "").strip() for c in next(rows)]
        head = [c.lower() for c in titles]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    find = lambda words: [i for i, h in enumerate(head) if any(w in h for w in words)]
    names = find(["first name", "last name"]) or find(["name"])[:1]
    mobile = find(["mobile", "phone", "whatsapp", "contact"])[:1]
    count = [i for i in find(["person", "guest", "how many", "number of", "seats", "attending"]) if i not in names + mobile][:1]
    card = [i for i in find(["member"]) if any(w in head[i] for w in ("no", "number", "id", "#")) and i not in names + mobile + count][:1]
    star = [i for i, h in enumerate(head) if h == "vip"]
    extra = {f.label: next((i for i, h in enumerate(head) if h == f.label.lower()), None) for f in form_of(e).fields}
    members = {x.member_number: x for x in s.scalars(select(m.Member).where(m.Member.status == "active"))} if card else {}
    if not names or not mobile:
        raise HTTPException(422, "The file needs a name column and a mobile column")
    seen = set(s.scalars(select(m.EventPass.mobile).where(m.EventPass.event_id == event_id, m.EventPass.status != "cancelled")))
    added, already, problems = 0, 0, []
    for n, row in enumerate(rows, start=2):
        name = " ".join(filter(None, (_txt(row[i]) for i in names)))
        number = "".join(c for c in (_txt(row[mobile[0]]) or "") if c.isdigit())
        if not name and not number:
            continue
        number = "973" + number if len(number) == 8 else number
        text = _txt(row[count[0]]) if count else "1"
        persons = int(text) if text and text.isdigit() else 1 if not text else 0
        if len(name) < 2 or not 6 <= len(number) <= 20 or not 1 <= persons <= 20:
            problems.append(f"Row {n}: check the name, mobile and number of persons (1 to 20)")
        elif number in seen:
            already += 1
        elif e.entry == "reg_members" and not (card and _txt(row[card[0]]) in members):
            problems.append(f"Row {n}: only active members can register. Check the member number.")
        else:
            seen.add(number)
            who = members.get(_txt(row[card[0]])) if card else None
            s.add(m.EventPass(event_id=event_id, name=name[:200], mobile=number, persons=persons, member_id=who.id if who else None, vip=bool(star) and (_txt(row[star[0]]) or "").lower() in ("yes", "y", "1", "vip"),
                              answers={k: str(_txt(row[i]))[:500] for k, i in extra.items() if i is not None and _txt(row[i])}))
            added += 1
    audit(s, user.username, "event", event_id, "import", after={"added": added})
    s.commit()
    return {"added": added, "already": already, "problems": problems}


def _issue(s: Session, p: m.EventPass):
    event = s.get(m.Event, p.event_id, with_for_update=True)
    if event.cancelled:
        raise HTTPException(409, "This event is cancelled")
    issued = s.scalars(select(m.EventPass.id).where(m.EventPass.event_id == event.id, m.EventPass.status == "issued")).all()
    if len(issued) >= event.pass_limit:
        raise HTTPException(409, "The pass limit for this event is reached")
    p.status, p.code = "issued", p.code or new_code("E")
    s.flush()


@router.post("/events/{event_id}/issue-all")
def issue_all(event_id: int, user: m.User = Depends(require("passes.issue")), s: Session = Depends(get_db)):
    event = s.get(m.Event, event_id)
    if event is None or not event.approve_all:
        raise HTTPException(409, "This event needs each registration to be approved")
    rows = s.scalars(select(m.EventPass).where(m.EventPass.event_id == event_id, m.EventPass.status == "pending")).all()
    for p in rows:
        _issue(s, p)
    audit(s, user.username, "event", event_id, "issue_all", after={"count": len(rows)})
    s.commit()
    return {"issued": len(rows)}


@router.post("/passes/{pass_id}/{action}")
def pass_action(pass_id: int, action: str, user: m.User = Depends(require("passes.issue")), s: Session = Depends(get_db)):
    p = s.get(m.EventPass, pass_id)
    if p is None or action not in ("issue", "cancel", "vip", "not-vip"):
        raise HTTPException(404, "Not found")
    if action == "issue":
        _issue(s, p)
    elif action == "cancel":
        p.status = "cancelled"
    else:
        p.vip = action == "vip"
    audit(s, user.username, "event_pass", p.id, action)
    s.commit()
    return {"status": p.status}


def _live_pass(s: Session, code: str) -> m.EventPass:
    p = s.scalar(select(m.EventPass).where(m.EventPass.code == code, m.EventPass.status == "issued"))
    if p is None:
        raise HTTPException(404, "Pass not found")
    return p


@router.get("/public/pass/{code}")
def public_pass(code: str, s: Session = Depends(get_db)):
    _live_pass(s, code)
    return _qr(code)


@router.get("/public/pass/{code}/info")
def pass_info(code: str, s: Session = Depends(get_db)):
    p = _live_pass(s, code)
    e = s.get(m.Event, p.event_id)
    return {"event": e.name, "day": e.day, "venue": e.venue, "end_day": e.end_day, "starts": e.starts, "ends": e.ends, "name": p.name, "persons": p.persons, "cancelled": e.cancelled}


def calendar_file(e: m.Event) -> str:
    """An .ics file, for the calendar on a phone. Bahrain is always 3 hours ahead of UTC."""
    def utc(on: date, hhmm: str) -> str:
        h, mm = map(int, hhmm.split(":"))
        d = on if h >= 3 else on - timedelta(days=1)
        return f"{d:%Y%m%d}T{(h - 3) % 24:02d}{mm:02d}00Z"
    text = lambda v: (v or "").replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
    when = [f"DTSTART:{utc(e.day, e.starts)}", f"DTEND:{utc(e.end_day, e.ends)}"] if e.starts else [f"DTSTART;VALUE=DATE:{e.day:%Y%m%d}"]
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//BKS//Events//EN", "BEGIN:VEVENT", f"UID:bks-event-{e.id}@bks", f"DTSTAMP:{e.day:%Y%m%d}T000000Z", *when,
                        f"SUMMARY:{text(e.name)}", f"LOCATION:{text(e.venue)}", f"DESCRIPTION:{text(e.note)}", "END:VEVENT", "END:VCALENDAR", ""])


@router.get("/public/events/{event_id}/calendar.ics")
def calendar(event_id: int, s: Session = Depends(get_db)):
    e = _get(s, event_id)
    if not e.public or e.cancelled:
        raise HTTPException(404, "Event not found")
    return Response(calendar_file(e), media_type="text/calendar", headers={"Content-Disposition": f'attachment; filename="bks-event-{e.id}.ics"'})
