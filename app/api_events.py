"""Events: book the hall, collect registrations, issue passes, and see who came."""
from datetime import date, timedelta
from io import BytesIO

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .api_access import _qr, excel
from .api_billing import bills_for
from .api_family import new_code
from .api_library import _setting
from .api_members import today
from .api_offers import Upload, save_picture
from .auth import require, require_any
from .deps import get_db
from .importer import _txt
from .permissions import allowed
from .services import audit

router = APIRouter()
VIEW = require_any("events.manage", "events.view")
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


class EventIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    day: date
    venue: str | None = Field(None, max_length=100)
    starts: str | None = Field(None, pattern=TIME)
    ends: str | None = Field(None, pattern=TIME)
    crowd: int | None = Field(None, ge=1, le=100000)
    facilities: list[str] = Field([], max_length=50)
    public: bool = False
    note: str | None = Field(None, max_length=500)
    needs_pass: bool = True
    pass_limit: int = Field(500, ge=1, le=10000)
    approve_all: bool = False
    reentry: bool = False


class Registration(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    mobile: str = Field(min_length=6, max_length=20)
    persons: int = Field(ge=1, le=20)


def _get(s: Session, event_id: int) -> m.Event:
    e = s.get(m.Event, event_id)
    if e is None:
        raise HTTPException(404, "Event not found")
    return e


def _check(s: Session, body: EventIn, own: int = 0):
    """The calendar rule: no two bookings at the same time. The admin chooses whether that counts all venues together."""
    if bool(body.starts) != bool(body.ends) or body.starts and body.ends <= body.starts:
        raise HTTPException(422, "Give a start time and a later end time")
    if s.get_bind().dialect.name == "postgresql":
        s.execute(select(func.pg_advisory_xact_lock(740002)))  # two people booking together wait for each other
    if not body.starts:
        return
    same_venue = _setting(s, "event_all_venues", "1") != "1"
    for e in s.scalars(select(m.Event).where(m.Event.day == body.day, m.Event.cancelled.is_(False), m.Event.id != own, m.Event.starts.is_not(None))):
        if e.starts < body.ends and body.starts < e.ends and (not same_venue or (e.venue or "").lower() == (body.venue or "").lower()):
            raise HTTPException(409, f"This overlaps with {e.name} ({e.venue or 'no venue'}, {e.starts} to {e.ends}). Choose another time{' or venue' if same_venue else ''}.")


def _event(e: m.Event, count: dict, picture: bool) -> dict:
    n = count.get(e.id, {})
    return {**{k: getattr(e, k) for k in EventIn.model_fields}, "facilities": e.facilities or [], "id": e.id, "cancelled": e.cancelled, "past": e.day < today(), "brochure": picture,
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
    q = select(m.Event).where(m.Event.day < day).order_by(m.Event.day.desc()).limit(100) if past else select(m.Event).where(m.Event.day >= day).order_by(m.Event.day, m.Event.starts)
    count, pictures = _counts(s), set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == "event")))
    return [_event(e, count, e.id in pictures) for e in s.scalars(q)]


@router.get("/events/{event_id}")
def event(event_id: int, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    e = _get(s, event_id)
    passes = [{"id": p.id, "name": p.name, "mobile": p.mobile, "persons": p.persons, "status": p.status, "code": p.code, "used": p.used}
              for p in s.scalars(select(m.EventPass).where(m.EventPass.event_id == e.id).order_by(m.EventPass.name))]
    return {**_event(e, _counts(s, m.EventPass.event_id == e.id), s.get(m.Picture, ("event", e.id)) is not None), "passes": passes,
            "bills": bills_for(s, m.Bill.event_id == e.id) if allowed(user.role, "billing.view") else []}


@router.post("/events", status_code=201)
def add_event(body: EventIn, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    if body.day < today():
        raise HTTPException(422, "The date has already passed")
    _check(s, body)
    e = m.Event(**body.model_dump())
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
    before = {k: str(getattr(e, k)) for k in ("name", "day", "venue", "starts", "ends", "pass_limit")}
    for k, v in body.model_dump().items():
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
    return excel(["Name", "Mobile", "Persons", "Status", "Entered"], [[p.name, p.mobile, p.persons, p.status.capitalize(), "Yes" if p.used else ""] for p in rows])


@router.post("/events/{event_id}/registrations", status_code=201)
def register(event_id: int, body: Registration, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    if _get(s, event_id).cancelled:
        raise HTTPException(409, "This event is cancelled")
    if s.scalar(select(m.EventPass.id).where(m.EventPass.event_id == event_id, m.EventPass.mobile == body.mobile,
                                              m.EventPass.status != "cancelled")):
        raise HTTPException(409, "This mobile number is already registered")
    s.add(m.EventPass(event_id=event_id, **body.model_dump()))
    s.commit()
    return {"ok": True}


@router.post("/events/{event_id}/import")
def import_registrations(event_id: int, file: UploadFile = File(...), user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    """Registrations from the Jotform Excel download. A mobile already registered is skipped, so the file can be uploaded again."""
    if s.get(m.Event, event_id) is None:
        raise HTTPException(404, "Event not found")
    try:
        rows = load_workbook(BytesIO(file.file.read(10 * 1024 * 1024)), read_only=True, data_only=True).active.iter_rows(values_only=True)
        head = [str(c or "").strip().lower() for c in next(rows)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    find = lambda words: [i for i, h in enumerate(head) if any(w in h for w in words)]
    names = find(["first name", "last name"]) or find(["name"])[:1]
    mobile = find(["mobile", "phone", "whatsapp", "contact"])[:1]
    count = [i for i in find(["person", "guest", "how many", "number of", "seats", "attending"]) if i not in names + mobile][:1]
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
        else:
            seen.add(number)
            s.add(m.EventPass(event_id=event_id, name=name[:200], mobile=number, persons=persons))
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
    if p is None or action not in ("issue", "cancel"):
        raise HTTPException(404, "Not found")
    if action == "issue":
        _issue(s, p)
    else:
        p.status = "cancelled"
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
    return {"event": e.name, "day": e.day, "venue": e.venue, "starts": e.starts, "ends": e.ends, "name": p.name, "persons": p.persons, "cancelled": e.cancelled}


def calendar_file(e: m.Event) -> str:
    """An .ics file, for the calendar on a phone. Bahrain is always 3 hours ahead of UTC."""
    def utc(hhmm: str) -> str:
        h, mm = map(int, hhmm.split(":"))
        d = e.day if h >= 3 else e.day - timedelta(days=1)
        return f"{d:%Y%m%d}T{(h - 3) % 24:02d}{mm:02d}00Z"
    text = lambda v: (v or "").replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
    when = [f"DTSTART:{utc(e.starts)}", f"DTEND:{utc(e.ends)}"] if e.starts else [f"DTSTART;VALUE=DATE:{e.day:%Y%m%d}"]
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//BKS//Events//EN", "BEGIN:VEVENT", f"UID:bks-event-{e.id}@bks", f"DTSTAMP:{e.day:%Y%m%d}T000000Z", *when,
                        f"SUMMARY:{text(e.name)}", f"LOCATION:{text(e.venue)}", f"DESCRIPTION:{text(e.note)}", "END:VEVENT", "END:VCALENDAR", ""])


@router.get("/public/events/{event_id}/calendar.ics")
def calendar(event_id: int, s: Session = Depends(get_db)):
    e = _get(s, event_id)
    if not e.public or e.cancelled:
        raise HTTPException(404, "Event not found")
    return Response(calendar_file(e), media_type="text/calendar", headers={"Content-Disposition": f'attachment; filename="bks-event-{e.id}.ics"'})
