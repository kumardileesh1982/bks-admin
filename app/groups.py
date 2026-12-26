"""Member categories such as VIP, Sponsor, ExCom and Contributor: who is in them, and who gets no automatic messages."""
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import models as m

START = [("vip", "VIP", "purple"), (None, "Sponsor", "orange"), (None, "ExCom", "blue"), (None, "Contributor", "green")]
COLORS = ("purple", "orange", "blue", "green", "pink", "red", "sky", "brown", "grey")


def seed_groups(s: Session):
    """First start only. Later the categories are whatever the admin made them. VIP always exists."""
    first = s.get(m.Setting, "groups_seeded") is None
    if s.scalar(select(m.MemberGroup.id).where(m.MemberGroup.code == "vip")) is None:
        first = True if not s.scalar(select(m.MemberGroup.id).limit(1)) else first
        s.add(m.MemberGroup(code="vip", name="VIP", color="purple"))
        s.flush()
    if first:
        have = {n.lower() for n in s.scalars(select(m.MemberGroup.name))}
        s.add_all(m.MemberGroup(code=c, name=n, color=k) for c, n, k in START if n.lower() not in have)
        s.merge(m.Setting(key="groups_seeded", value="1"))
        s.flush()


def all_groups(s: Session) -> list[m.MemberGroup]:
    return s.scalars(select(m.MemberGroup).order_by(m.MemberGroup.id)).all()


def vip_id(s: Session) -> int | None:
    return s.scalar(select(m.MemberGroup.id).where(m.MemberGroup.code == "vip"))


def of(vip: bool, groups: list | None, vip_: int | None) -> list[int]:
    """All categories of one member. VIP is kept apart, because the entry mode VIP only uses it too."""
    return ([vip_] if vip and vip_ else []) + [g for g in groups or [] if g != vip_]


def put(member: m.Member, ids: list[int], vip_: int | None):
    member.vip = vip_ in ids
    member.groups = sorted({g for g in ids if g != vip_}) or None


def quiet(s: Session, channel: str) -> set[int]:
    """Members in a category that gets no automatic or bulk messages by this channel (email or whatsapp)."""
    off = {g.id for g in all_groups(s) if (g.no_email if channel == "email" else g.no_whatsapp)}
    if not off:
        return set()
    v = vip_id(s)
    return {i for i, vip, groups in s.execute(select(m.Member.id, m.Member.vip, m.Member.groups).where(or_(m.Member.vip, m.Member.groups.is_not(None)))) if off & set(of(vip, groups, v))}
