from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .deps import get_db
from .permissions import ROLES, WORDS, allowed, perms_of
from .security import hash_password, make_token, read_token, verify_password
from .services import audit, outstanding, paid_up_to

router = APIRouter()
bearer = HTTPBearer(auto_error=False)
MAX_FAILS, LOCK_MINUTES = 5, 15


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), s: Session = Depends(get_db)) -> m.User:
    uid = read_token(cred.credentials) if cred else None
    user = s.get(m.User, uid) if uid else None
    if user is None or not user.active:
        raise HTTPException(401, "Please log in")
    return user


def require(perm: str):
    return require_any(perm)


def require_any(*perms: str):
    def check(user: m.User = Depends(current_user)) -> m.User:
        if user.must_change_password:
            raise HTTPException(403, "Change your password first")
        if not any(allowed(user, p) for p in perms):
            raise HTTPException(403, "This is not in your permissions")
        return user
    return check


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: LoginIn, s: Session = Depends(get_db)):
    user = s.scalar(select(m.User).where(m.User.username == body.username.strip().lower()))
    if user is None or not user.active:
        audit(s, "unknown user", "user", "-", "login_failed")  # the typed text is not kept: it can be a password
        s.commit()
        raise HTTPException(401, "Wrong username or password")
    if user.locked_until and user.locked_until > _now():
        raise HTTPException(429, "Too many wrong attempts. Try again in a few minutes.")
    if not verify_password(user.password_hash, body.password):
        user.failed_attempts += 1
        if user.failed_attempts >= MAX_FAILS:
            user.locked_until = _now() + timedelta(minutes=LOCK_MINUTES)
            user.failed_attempts = 0
        audit(s, user.username, "user", user.id, "login_failed")
        s.commit()
        raise HTTPException(401, "Wrong username or password")
    user.failed_attempts, user.locked_until = 0, None
    audit(s, user.username, "user", user.id, "login")
    s.commit()
    return {"access_token": make_token(user.id), "token_type": "bearer", "role": user.role,
            "must_change_password": user.must_change_password}


@router.get("/auth/me")
def me(user: m.User = Depends(current_user)):
    return {"username": user.username, "full_name": user.full_name, "role": user.role,
            "must_change_password": user.must_change_password, "title": user.title, "shortcuts": user.shortcuts or [], "permissions": sorted(perms_of(user))}


class Shortcut(BaseModel):
    code: str = Field(pattern=r"^[a-z]{2,20}$")
    color: str = Field(pattern=r"^[a-z]{2,10}$")


@router.put("/auth/shortcuts")
def shortcuts(body: list[Shortcut], user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    """The own buttons on the dashboard. They only open pages; the permissions still decide what works there."""
    if len(body) > 10 or len({x.code for x in body}) != len(body):
        raise HTTPException(422, "Choose at most 10 different buttons")
    user.shortcuts = [x.model_dump() for x in body]
    s.commit()
    return {"ok": True}


class PasswordIn(BaseModel):
    old_password: str
    new_password: str = Field(min_length=10)


@router.post("/auth/change-password")
def change_password(body: PasswordIn, user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    if not verify_password(user.password_hash, body.old_password):
        raise HTTPException(401, "Wrong password")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    audit(s, user.username, "user", user.id, "change_password")
    s.commit()
    return {"ok": True}


def _clean_perms(perms: list[str] | None) -> list[str] | None:
    if perms is None:
        return None
    if "*" in perms:
        return ["*"]
    if not set(perms) <= set(WORDS):
        raise HTTPException(422, "Unknown permission")
    return sorted(set(perms))


def _clean_desks(s: Session, desks: dict[int, list[str] | None] | None) -> dict | None:
    if desks is None:
        return None
    known = set(s.scalars(select(m.Desk.id).where(m.Desk.active)))
    return {str(k): None if v is None else sorted({x[:200] for x in v})[:60] for k, v in desks.items() if k in known and v != []}


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    full_name: str = Field(min_length=2, max_length=200)
    role: str = "custom"
    title: str | None = Field(None, max_length=100)
    perms: list[str] | None = None  # the ticked list; empty: as the role
    cards_off: list[str] | None = Field(None, max_length=50)
    desks: dict[int, list[str] | None] | None = None  # empty: every desk
    temp_password: str = Field(min_length=10)


@router.get("/users")
def list_users(_: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    return [{"id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "active": u.active, "title": u.title, "perms": sorted(perms_of(u)), "cards_off": u.cards_off, "desks": u.desks, "own": u.perms is not None}
            for u in s.scalars(select(m.User).order_by(m.User.username))]


@router.post("/users", status_code=201)
def create_user(body: UserIn, admin: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    if body.role not in ROLES:
        raise HTTPException(422, "Unknown role")
    name = body.username.strip().lower()
    if s.scalar(select(m.User).where(m.User.username == name)):
        raise HTTPException(409, "Username already used")
    u = m.User(username=name, full_name=body.full_name, role=body.role, password_hash=hash_password(body.temp_password),
               must_change_password=True, title=body.title or None, perms=_clean_perms(body.perms), cards_off=body.cards_off, desks=_clean_desks(s, body.desks))
    s.add(u)
    s.flush()
    audit(s, admin.username, "user", u.id, "create", after={"username": name, "role": body.role, "title": u.title, "perms": u.perms})
    s.commit()
    return {"id": u.id, "username": u.username}


class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None
    full_name: str | None = Field(None, min_length=2, max_length=200)
    title: str | None = Field(None, max_length=100)
    perms: list[str] | None = None
    cards_off: list[str] | None = Field(None, max_length=50)
    desks: dict[int, list[str] | None] | None = None
    all_desks: bool = False


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserPatch, admin: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    u = s.get(m.User, user_id)
    if u is None:
        raise HTTPException(404, "No such user")
    if u.id == admin.id and body.role not in (None, u.role):
        raise HTTPException(422, "You cannot change your own role")
    if u.id == admin.id and body.perms is not None:
        raise HTTPException(422, "You cannot change your own permissions. Ask another admin.")
    look = lambda: {"role": u.role, "active": u.active, "title": u.title, "perms": u.perms, "desks": u.desks}
    before = look()
    if body.full_name:
        u.full_name = body.full_name.strip()
    if body.title is not None:
        u.title = body.title.strip() or None
    if body.cards_off is not None:
        u.cards_off = body.cards_off
    if body.all_desks or body.desks is not None:
        u.desks = None if body.all_desks else _clean_desks(s, body.desks)
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(422, "Unknown role")
        if body.role != u.role:
            u.role, u.perms = body.role, None
    if body.perms is not None:
        u.perms = _clean_perms(body.perms)
    if body.active is not None:
        if u.id == admin.id and not body.active:
            raise HTTPException(422, "You cannot switch yourself off")
        u.active = body.active
    audit(s, admin.username, "user", u.id, "update", before=before, after=look())
    s.commit()
    return {"ok": True}


class ResetIn(BaseModel):
    temp_password: str = Field(min_length=10)


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, body: ResetIn, admin: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    """For a forgotten password. The person must choose a new one at the next login."""
    u = s.get(m.User, user_id)
    if u is None:
        raise HTTPException(404, "No such user")
    if u.id == admin.id:
        raise HTTPException(422, "Use Change password for your own login")
    u.password_hash, u.must_change_password = hash_password(body.temp_password), True
    u.failed_attempts, u.locked_until = 0, None
    audit(s, admin.username, "user", u.id, "reset_password")
    s.commit()
    return {"ok": True}


@router.get("/members/{member_number}/dues")
def member_dues(member_number: str, as_of: date | None = None, _: m.User = Depends(require("members.view")),
                s: Session = Depends(get_db)):
    member = s.scalar(select(m.Member).where(m.Member.member_number == member_number))
    if member is None:
        raise HTTPException(404, "No such member")
    day = as_of or datetime.now(ZoneInfo("Asia/Bahrain")).date()
    result = outstanding(s, member, day)
    s.commit()  # periods that have ended are saved
    return {"member_number": member.member_number, "name": member.name, "status": member.status, "as_of": day,
            "total": str(result["total"]), "by_subscription": {k: str(v) for k, v in result["by_subscription"].items()},
            "paid_up_to": {x.key: paid_up_to(x) for x in member.subscriptions}}
