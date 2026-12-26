"""Database tables. Money is Numeric(12, 3) in BD. Nothing is ever deleted."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import LargeBinary, JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Money = Numeric(12, 3)


class Member(Base):
    __tablename__ = "members"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_number: Mapped[str] = mapped_column(String(20), unique=True)
    old_member_number: Mapped[str | None] = mapped_column(String(20), index=True)
    title: Mapped[str | None] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    cpr: Mapped[str | None] = mapped_column(String(20))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    blood_group: Mapped[str | None] = mapped_column(String(5))
    education: Mapped[str | None] = mapped_column(String(50))
    mobile: Mapped[str | None] = mapped_column(String(30))
    whatsapp: Mapped[str | None] = mapped_column(String(30))
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(200))
    address_bahrain: Mapped[str | None] = mapped_column(String(300))
    address_india: Mapped[str | None] = mapped_column(String(300))
    kerala_district: Mapped[str | None] = mapped_column(String(50))
    profession: Mapped[str | None] = mapped_column(String(100))
    designation: Mapped[str | None] = mapped_column(String(100))
    company_name: Mapped[str | None] = mapped_column(String(200))
    proposed_by: Mapped[str | None] = mapped_column(String(200))
    seconded_by: Mapped[str | None] = mapped_column(String(200))
    date_joined: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active, on_hold, left, pending (new, waiting for approval), refused
    access_manual_until: Mapped[date | None] = mapped_column(Date)
    vip: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # may enter in the VIP mode
    date_of_wedding: Mapped[date | None] = mapped_column(Date)
    celebrate: Mapped[str | None] = mapped_column(String(5))  # MM-DD, when the birthday is celebrated on another day
    no_wishes: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # no birthday or wedding wishes, on screens or by message
    groups: Mapped[list | None] = mapped_column(JSON)  # ids of MemberGroup. VIP is kept in the field vip
    extra: Mapped[dict | None] = mapped_column(JSON)  # family, emergency contacts, vehicles etc.
    subscriptions: Mapped[list["MemberSubscription"]] = relationship(back_populates="member")


class MemberStatusEvent(Base):
    __tablename__ = "member_status_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    status: Mapped[str] = mapped_column(String(10))
    from_date: Mapped[date] = mapped_column(Date)
    until_date: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(100))


class SubscriptionType(Base):
    __tablename__ = "subscription_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    requires_membership: Mapped[bool] = mapped_column(Boolean, default=False)
    for_family: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")  # associate members may take it (never Membership)
    charges: Mapped[list["ChargeType"]] = relationship(back_populates="type", order_by="ChargeType.sort")


class ChargeType(Base):
    __tablename__ = "charge_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    type_id: Mapped[int] = mapped_column(ForeignKey("subscription_types.id"))
    name: Mapped[str] = mapped_column(String(100))
    tally_ledger: Mapped[str | None] = mapped_column(String(200))
    sort: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[SubscriptionType] = relationship(back_populates="charges")
    rates: Mapped[list["ChargeRate"]] = relationship(order_by="ChargeRate.valid_from")


class ChargeRate(Base):
    """Monthly rate before VAT, valid from a date. Old periods keep the rate they were made with."""
    __tablename__ = "charge_rates"
    id: Mapped[int] = mapped_column(primary_key=True)
    charge_id: Mapped[int] = mapped_column(ForeignKey("charge_types.id"))
    monthly_rate: Mapped[Decimal] = mapped_column(Money)
    valid_from: Mapped[date] = mapped_column(Date)


class MemberSubscription(Base):
    __tablename__ = "member_subscriptions"
    __table_args__ = (UniqueConstraint("member_id", "type_id", "person", name="uq_subscription_person"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    type_id: Mapped[int] = mapped_column(ForeignKey("subscription_types.id"))
    person: Mapped[str] = mapped_column(String(200), default="", server_default="")  # "" means the member
    family_id: Mapped[int | None] = mapped_column(Integer)  # the spouse or child it is for
    ended_on: Mapped[date | None] = mapped_column(Date)  # no new period starts after this day
    anchor_day: Mapped[int] = mapped_column(Integer)
    next_start: Mapped[date] = mapped_column(Date)  # start of the next period to be created
    member: Mapped[Member] = relationship(back_populates="subscriptions")
    type: Mapped[SubscriptionType] = relationship()
    periods: Mapped[list["Period"]] = relationship(back_populates="subscription", order_by="Period.start_date")

    @property
    def key(self) -> str:
        return f"{self.type.code}.{self.id}" if self.person else self.type.code

    @property
    def label(self) -> str:
        return f"{self.type.name} - {self.person}" if self.person else self.type.name


class Period(Base):
    __tablename__ = "periods"
    __table_args__ = (UniqueConstraint("subscription_id", "start_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("member_subscriptions.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)  # also the due date
    vat: Mapped[Decimal] = mapped_column(Money)
    waived: Mapped[bool] = mapped_column(Boolean, default=False)
    subscription: Mapped[MemberSubscription] = relationship(back_populates="periods")
    lines: Mapped[list["PeriodLine"]] = relationship(cascade="all")
    allocations: Mapped[list["Allocation"]] = relationship()


class PeriodLine(Base):
    __tablename__ = "period_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"))
    charge_name: Mapped[str] = mapped_column(String(100))
    amount: Mapped[Decimal] = mapped_column(Money)
    waived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # only this charge is waived


class Payment(Base):
    """A saved payment is never edited or deleted. A mistake is a reversal row."""
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id"))
    payer_name: Mapped[str | None] = mapped_column(String(200))
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(20))  # cash, card, benefitpay, bank, cheque, split
    paid_on: Mapped[date] = mapped_column(Date)
    receipt_no: Mapped[str] = mapped_column(String(30), unique=True)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    reason: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(15), default="subscription", server_default="subscription")  # subscription, general or desk
    party_id: Mapped[int | None] = mapped_column(Integer)
    about: Mapped[str | None] = mapped_column(String(300))  # on account of
    vat: Mapped[Decimal | None] = mapped_column(Money)  # general receipts: the VAT inside the amount
    reference: Mapped[str | None] = mapped_column(String(100))  # cheque or transfer number
    desk_id: Mapped[int | None] = mapped_column(Integer)
    settlement_id: Mapped[int | None] = mapped_column(Integer)
    split: Mapped[list | None] = mapped_column(JSON)  # method "split": [{method, amount, account_id}]
    account_id: Mapped[int | None] = mapped_column(Integer)  # the bank account (a ledger), when there is no split
    ledger_id: Mapped[int | None] = mapped_column(Integer)  # general receipts without an invoice
    details: Mapped[dict | None] = mapped_column(JSON)  # desk receipts: items, member, discount, month
    allocations: Mapped[list["Allocation"]] = relationship()


class Allocation(Base):
    __tablename__ = "allocations"
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"))
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"))
    amount: Mapped[Decimal] = mapped_column(Money)  # negative on a reversal


class Waiver(Base):
    __tablename__ = "waivers"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    reason: Mapped[str] = mapped_column(String(300))
    committee_ref: Mapped[str] = mapped_column(String(200))
    requested_by: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending, approved, rejected
    large: Mapped[bool] = mapped_column(Boolean, default=False)
    period_ids: Mapped[list] = mapped_column(JSON)
    kind: Mapped[str] = mapped_column(String(10), default="months", server_default="months")  # months, charges or restart
    charges: Mapped[list | None] = mapped_column(JSON)  # charges only: the names of the charges
    subscription_id: Mapped[int | None] = mapped_column(Integer)  # restart only
    restart_date: Mapped[date | None] = mapped_column(Date)  # restart only
    decided_note: Mapped[str | None] = mapped_column(String(300))  # why it was refused
    approvers: Mapped[list | None] = mapped_column(JSON)  # usernames chosen to approve
    approvals: Mapped[list["WaiverApproval"]] = relationship()


class WaiverApproval(Base):
    __tablename__ = "waiver_approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    waiver_id: Mapped[int] = mapped_column(ForeignKey("waivers.id"))
    approver: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(30))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    who: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(50))
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)


class User(Base):
    """Staff login. Members get their own login later, for the BKS Elite app."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)  # UTC, no timezone
    title: Mapped[str | None] = mapped_column(String(100))  # the position, such as General Secretary; only words
    perms: Mapped[list | None] = mapped_column(JSON)  # what the admin ticked; empty: as the role
    shortcuts: Mapped[list | None] = mapped_column(JSON)  # own dashboard buttons: [{code, color}]
    cards_off: Mapped[list | None] = mapped_column(JSON)  # dashboard cards this person does not see
    desks: Mapped[dict | None] = mapped_column(JSON)  # {desk id: null for all its items, or the list of items}; empty: every desk


class Setting(Base):
    __tablename__ = "settings_kv"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class AccessOverride(Base):
    __tablename__ = "access_overrides"
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), primary_key=True)
    allow: Mapped[bool] = mapped_column(Boolean)
    until: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(300))


class MemberCard(Base):
    __tablename__ = "member_cards"
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    printed_on: Mapped[date | None] = mapped_column(Date)  # the plastic card with this code
    chip: Mapped[str | None] = mapped_column(String(20))  # the number inside a contactless card, when the plastic card has a chip


class MemberGroup(Base):
    """VIP, Sponsor, ExCom, Contributor and others the admin adds. Used for entry and for messages."""
    __tablename__ = "member_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str | None] = mapped_column(String(10), unique=True)  # "vip" for the one that is built in
    name: Mapped[str] = mapped_column(String(50), unique=True)
    color: Mapped[str] = mapped_column(String(10), default="grey")
    no_email: Mapped[bool] = mapped_column(Boolean, default=False)  # no automatic or bulk messages
    no_whatsapp: Mapped[bool] = mapped_column(Boolean, default=False)


class AccessPerson(Base):
    """People who are not members but may enter: staff, guests who stay at BKS, and others. Added by hand."""
    __tablename__ = "access_people"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # staff, resident, other
    name: Mapped[str] = mapped_column(String(200))
    mobile: Mapped[str | None] = mapped_column(String(30))
    detail: Mapped[str | None] = mapped_column(String(200))  # the work, or the room and the host
    plates: Mapped[str | None] = mapped_column(String(200))
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date | None] = mapped_column(Date)  # empty: until it is stopped
    always: Mapped[bool] = mapped_column(Boolean, default=True)  # enters in every entry mode, also VIP only
    groups: Mapped[list | None] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    printed_on: Mapped[date | None] = mapped_column(Date)
    chip: Mapped[str | None] = mapped_column(String(20))
    photo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    created_by: Mapped[str] = mapped_column(String(100))


class Approval(Base):
    """Something one person entered that another person must approve: a payment voucher or a new member.
    Records without a row here never needed approval."""
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # voucher, member
    ref_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending, approved, refused
    asked_by: Mapped[str] = mapped_column(String(100))
    asked_on: Mapped[date] = mapped_column(Date)
    approver: Mapped[str | None] = mapped_column(String(100))  # username; empty: anyone who may approve
    decided_by: Mapped[str | None] = mapped_column(String(100))
    decided_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(300))
    data: Mapped[dict | None] = mapped_column(JSON)  # what is done when it is approved, such as the joining fee


class PaymentClaim(Base):
    """A member paid with BenefitPay and sent the screenshot. It becomes a payment only when a person approves it (approvals, kind "payment")."""
    __tablename__ = "payment_claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    months: Mapped[int] = mapped_column(Integer)  # 0: all that was outstanding on this day
    codes: Mapped[list] = mapped_column(JSON)
    covers: Mapped[list] = mapped_column(JSON)  # what the member saw: name, from, to, months
    amount: Mapped[Decimal] = mapped_column(Money)
    reference: Mapped[str | None] = mapped_column(String(60))
    picture: Mapped[bytes | None] = mapped_column(LargeBinary)  # removed after some time
    picture_hash: Mapped[str] = mapped_column(String(64), index=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))


class MemberRequest(Base):
    """Something the member asked for in the app that changes a card: a new child or spouse, or a new photo. See approvals, kind "request"."""
    __tablename__ = "member_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    family_id: Mapped[int | None] = mapped_column(ForeignKey("family_members.id"))  # the person of the photo, or the new person after the approval
    what: Mapped[str] = mapped_column(String(10))  # family, photo
    name: Mapped[str] = mapped_column(String(200))
    data: Mapped[dict | None] = mapped_column(JSON)
    picture: Mapped[bytes | None] = mapped_column(LargeBinary)  # only until it is decided


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    day: Mapped[date] = mapped_column(Date)
    pass_limit: Mapped[int] = mapped_column(Integer)
    approve_all: Mapped[bool] = mapped_column(Boolean)
    reentry: Mapped[bool] = mapped_column(Boolean)
    venue: Mapped[str | None] = mapped_column(String(100))
    starts: Mapped[str | None] = mapped_column(String(5))  # 18:00
    ends: Mapped[str | None] = mapped_column(String(5))
    end_day: Mapped[date | None] = mapped_column(Date)  # always filled; the same as day for a one-day event
    entry: Mapped[str] = mapped_column(String(20), default="guests_members", server_default="guests_members")  # see access_rules.MODES, or open
    form: Mapped[dict | None] = mapped_column(JSON)  # the registration form: open, ask_member, ask_persons, fields
    crowd: Mapped[int | None] = mapped_column(Integer)
    facilities: Mapped[list | None] = mapped_column(JSON)
    public: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    needs_pass: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    note: Mapped[str | None] = mapped_column(String(500))


class EventPass(Base):
    __tablename__ = "event_passes"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"))
    name: Mapped[str] = mapped_column(String(200))
    mobile: Mapped[str] = mapped_column(String(20))
    persons: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending, issued, cancelled
    code: Mapped[str | None] = mapped_column(String(40), unique=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    member_id: Mapped[int | None] = mapped_column(Integer)  # when a member registered
    vip: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    answers: Mapped[dict | None] = mapped_column(JSON)


class AccessLog(Base):
    """Every entry or refusal. No foreign keys, so the log stays whatever happens to a device or member."""
    __tablename__ = "access_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    who: Mapped[str] = mapped_column(String(200))
    allowed: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(10), default="screen", server_default="screen")  # screen, device, test, manual
    device_id: Mapped[int | None] = mapped_column(Integer)
    member_id: Mapped[int | None] = mapped_column(Integer)
    plate: Mapped[str | None] = mapped_column(String(20))
    uid: Mapped[str | None] = mapped_column(String(80), index=True)  # stops a device event being saved twice


class AccessDevice(Base):
    """A door reader or number plate camera. Its password is never stored here, only on the BKS gateway PC."""
    __tablename__ = "access_devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(10))  # door or anpr
    host: Mapped[str] = mapped_column(String(100), default="")  # address on the BKS network
    door_no: Mapped[int] = mapped_column(Integer, default=1)  # door number, or channel of a camera
    direction: Mapped[str] = mapped_column(String(5), default="in")  # in or out
    practice: Mapped[bool] = mapped_column(Boolean, default=False)  # no hardware: for trying the page
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen: Mapped[int | None] = mapped_column(Integer)  # unix seconds
    last_error: Mapped[str | None] = mapped_column(String(300))
    mode: Mapped[str] = mapped_column(String(20), default="members", server_default="members")  # who may enter here
    event_id: Mapped[int | None] = mapped_column(Integer)  # only registrations of this event count
    groups: Mapped[list | None] = mapped_column(JSON)  # for the mode "groups"
    synced: Mapped[int | None] = mapped_column(Integer)  # people or plates now held by the device


class FamilyOverride(Base):
    __tablename__ = "family_overrides"
    family_id: Mapped[int] = mapped_column(ForeignKey("family_members.id"), primary_key=True)
    allow: Mapped[bool] = mapped_column(Boolean)
    until: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(300))


class GateCommand(Base):
    """An "open now" request, picked up by the gateway PC."""
    __tablename__ = "gate_commands"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("access_devices.id"))
    who: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(String(100))
    created: Mapped[int] = mapped_column(Integer)  # unix seconds
    result: Mapped[str | None] = mapped_column(String(200))  # empty until the gateway answers


class Book(Base):
    __tablename__ = "books"
    id: Mapped[int] = mapped_column(primary_key=True)
    barcode: Mapped[str] = mapped_column(String(40), unique=True)
    book_no: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(300))
    author: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(100))
    publisher: Mapped[str | None] = mapped_column(String(200))
    issued: Mapped[bool] = mapped_column(Boolean, default=False)
    labelled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")


class Loan(Base):
    __tablename__ = "loans"
    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"))
    member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id"))
    guest_id: Mapped[int | None] = mapped_column(ForeignKey("library_guests.id"))
    issued_on: Mapped[date] = mapped_column(Date)
    returned_on: Mapped[date | None] = mapped_column(Date)
    due_on: Mapped[date | None] = mapped_column(Date)  # fixed when issued, so a new rule does not move old due dates


class LibraryReceipt(Base):
    """One issue or return at the library desk. The lines are kept as they were printed."""
    __tablename__ = "library_receipts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # issue or return
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    day: Mapped[date] = mapped_column(Date)
    member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id"))
    guest_id: Mapped[int | None] = mapped_column(ForeignKey("library_guests.id"))
    created_by: Mapped[str] = mapped_column(String(100))
    lines: Mapped[list] = mapped_column(JSON)
    left: Mapped[list] = mapped_column(JSON)  # books in hand after it

    @property
    def number(self) -> str:
        return f"{'LI' if self.kind == 'issue' else 'LR'}-{self.id:06d}"


class FamilyMember(Base):
    __tablename__ = "family_members"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    relation: Mapped[str] = mapped_column(String(10))  # spouse or child
    name: Mapped[str] = mapped_column(String(200))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    digit: Mapped[int | None] = mapped_column(Integer)  # the last digit of the membership number: 1 spouse, 2 to 9 children. See numbers.py
    exception_reason: Mapped[str | None] = mapped_column(String(300))  # child aged 18 or over
    code: Mapped[str] = mapped_column(String(40), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    printed_on: Mapped[date | None] = mapped_column(Date)  # the plastic card with this code
    chip: Mapped[str | None] = mapped_column(String(20))  # the number inside a contactless card, when the plastic card has a chip
    cpr: Mapped[str | None] = mapped_column(String(20))
    mobile: Mapped[str | None] = mapped_column(String(20))
    whatsapp: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(200))
    blood_group: Mapped[str | None] = mapped_column(String(5))
    education: Mapped[str | None] = mapped_column(String(50))
    profession: Mapped[str | None] = mapped_column(String(100))
    designation: Mapped[str | None] = mapped_column(String(100))
    company_name: Mapped[str | None] = mapped_column(String(200))
    in_bahrain: Mapped[bool | None] = mapped_column(Boolean)  # empty: not asked yet
    working: Mapped[bool | None] = mapped_column(Boolean)  # spouse only
    interests: Mapped[str | None] = mapped_column(String(500))
    school: Mapped[str | None] = mapped_column(String(200))  # child only


class FamilyLogin(Base):
    """One-time login code for a spouse or child, in the BKS Elite app."""
    __tablename__ = "family_logins"
    family_id: Mapped[int] = mapped_column(ForeignKey("family_members.id"), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires: Mapped[int] = mapped_column(Integer)  # unix seconds
    sent_at: Mapped[int] = mapped_column(Integer)
    tries: Mapped[int] = mapped_column(Integer, default=0)


class MemberLogin(Base):
    """One-time login code for a member."""
    __tablename__ = "member_logins"
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires: Mapped[int] = mapped_column(Integer)  # unix seconds
    sent_at: Mapped[int] = mapped_column(Integer)
    tries: Mapped[int] = mapped_column(Integer, default=0)


class LibraryGuest(Base):
    __tablename__ = "library_guests"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    mobile: Mapped[str] = mapped_column(String(20))
    id_number: Mapped[str] = mapped_column(String(30))
    deposit: Mapped[Decimal] = mapped_column(Money)
    joined_on: Mapped[date] = mapped_column(Date)
    refunded_on: Mapped[date | None] = mapped_column(Date)


class Photo(Base):
    __tablename__ = "photos"
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), primary_key=True)
    slot: Mapped[str] = mapped_column(String(20), primary_key=True)  # member, family (one picture of all) or f<family id>. "associate" is from an older version
    data: Mapped[bytes] = mapped_column(LargeBinary)


class ListItem(Base):
    """Choices the admin sets up: venues, facilities, invoice types, professions, required fields and so on."""
    __tablename__ = "list_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[str] = mapped_column(String(200))
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Party(Base):
    """A company, organisation or person that is not a member: pays invoices, sponsors offers, or is paid."""
    __tablename__ = "parties"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(15))  # company, organisation or person
    name: Mapped[str] = mapped_column(String(200))
    cr_number: Mapped[str | None] = mapped_column(String(30))
    vat_number: Mapped[str | None] = mapped_column(String(30))
    contact: Mapped[str | None] = mapped_column(String(200))
    mobile: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    provider_key: Mapped[str | None] = mapped_column(String(64), unique=True)  # opens the privilege check page


class Contract(Base):
    """A recurring charge, such as a signboard. Each period becomes a bill when it starts."""
    __tablename__ = "contracts"
    id: Mapped[int] = mapped_column(primary_key=True)
    party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id"))
    member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id"))
    invoice_type: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    every_months: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Money)  # for one period, before VAT
    vat_percent: Mapped[int] = mapped_column(Integer)
    auto_invoice: Mapped[bool] = mapped_column(Boolean, default=False)
    ledger_id: Mapped[int | None] = mapped_column(Integer)
    made: Mapped[int] = mapped_column(Integer, default=0)  # periods already turned into bills
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Bill(Base):
    """Money owed other than subscriptions. It becomes an invoice when it gets a number."""
    __tablename__ = "bills"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(30), unique=True)
    invoice_type: Mapped[str] = mapped_column(String(100))
    party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id"))
    member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id"))
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id"))
    period_from: Mapped[date | None] = mapped_column(Date)
    period_to: Mapped[date | None] = mapped_column(Date)
    issue_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    lines: Mapped[list] = mapped_column(JSON)  # text, quantity, rate, amount, vat_percent, vat
    untaxed: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money)
    total: Mapped[Decimal] = mapped_column(Money)
    note: Mapped[str | None] = mapped_column(String(500))
    ledger_id: Mapped[int | None] = mapped_column(Integer)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(100))
    paid: Mapped[list["BillAllocation"]] = relationship()


class BillAllocation(Base):
    __tablename__ = "bill_allocations"
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"))
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)  # negative on a reversal


class Voucher(Base):
    """Money paid out."""
    __tablename__ = "vouchers"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(30), unique=True)
    pay_to: Mapped[str] = mapped_column(String(200))
    party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id"))
    about: Mapped[str] = mapped_column(String(300))
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(20))
    reference: Mapped[str | None] = mapped_column(String(100))
    paid_on: Mapped[date] = mapped_column(Date)
    split: Mapped[list | None] = mapped_column(JSON)
    account_id: Mapped[int | None] = mapped_column(Integer)
    ledger_id: Mapped[int | None] = mapped_column(Integer)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(100))
    lines: Mapped[list | None] = mapped_column(JSON)  # several bills, or who received the cash: [{to, about, bill, amount, ledger_id}]
    distribute: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class Desk(Base):
    __tablename__ = "desks"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    config: Mapped[dict | None] = mapped_column(JSON)  # what the payment window asks: see api_desks.CONFIG


class Ledger(Base):
    """A ledger, with its exact name in Tally. Bank accounts are ledgers too."""
    __tablename__ = "ledgers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # income, expense, bank, cash or other
    purpose: Mapped[str | None] = mapped_column(String(200))  # what a bank account is for
    bank_id: Mapped[int | None] = mapped_column(Integer)  # the bank account money of this ledger usually goes to
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class OldPayment(Base):
    """A payment made in the old software. For information only: it is never counted in the money of this system."""
    __tablename__ = "old_payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    number: Mapped[str] = mapped_column(String(50), index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date)
    paid_on: Mapped[date | None] = mapped_column(Date)
    paid_till: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal | None] = mapped_column(Money)
    method: Mapped[str | None] = mapped_column(String(50))
    about: Mapped[str | None] = mapped_column(String(300))


class Settlement(Base):
    """A desk hands its collection to the office."""
    __tablename__ = "settlements"
    id: Mapped[int] = mapped_column(primary_key=True)
    desk_id: Mapped[int] = mapped_column(ForeignKey("desks.id"))
    day: Mapped[date] = mapped_column(Date)
    total: Mapped[Decimal] = mapped_column(Money)
    by_method: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(100))
    received: Mapped[Decimal | None] = mapped_column(Money)  # what the office got; empty: all of it
    received_by: Mapped[dict | None] = mapped_column(JSON)  # the same by payment method
    note: Mapped[str | None] = mapped_column(String(300))


class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[int] = mapped_column(primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"))
    kind: Mapped[str] = mapped_column(String(15))  # discount, privilege or free
    title: Mapped[str] = mapped_column(String(200))
    terms: Mapped[str | None] = mapped_column(String(500))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    claim: Mapped[str] = mapped_column(String(10))  # scan (provider checks) or show (card only)
    open_to: Mapped[str] = mapped_column(String(40))  # members, family, or a subscription code
    limit_count: Mapped[int] = mapped_column(Integer, default=0)  # for one person; 0 is no limit
    limit_every: Mapped[str] = mapped_column(String(10), default="month")  # day, week, month, year or total
    total_limit: Mapped[int] = mapped_column(Integer, default=0)  # for everyone together; 0 is no limit
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class OfferUse(Base):
    __tablename__ = "offer_uses"
    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    family_id: Mapped[int | None] = mapped_column(ForeignKey("family_members.id"))
    day: Mapped[date] = mapped_column(Date)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class PrivilegeCode(Base):
    """The number and QR on a member's screen. A new one is made every minute, so a photo of it is of no use."""
    __tablename__ = "privilege_codes"
    code: Mapped[str] = mapped_column(String(6), primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    family_id: Mapped[int | None] = mapped_column(ForeignKey("family_members.id"))
    expires: Mapped[int] = mapped_column(Integer)  # unix seconds
    party_id: Mapped[int | None] = mapped_column(Integer)  # the provider that checked it


class Picture(Base):
    """Offer posters and event brochures (JPEG)."""
    __tablename__ = "pictures"
    kind: Mapped[str] = mapped_column(String(10), primary_key=True)  # offer or event
    owner_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class MessageText(Base):
    """A message text the admin changed. Texts that were never changed come from messaging.TEXTS."""
    __tablename__ = "message_texts"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(3000))


class Message(Base):
    """One message to one person. A due reminder is written only when it is sent, with the amount of that moment."""
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(10))  # email, whatsapp or sms
    kind: Mapped[str] = mapped_column(String(20))  # due, receipt, welcome, code, library, test
    to: Mapped[str] = mapped_column(String(200))
    member_id: Mapped[int | None] = mapped_column(Integer, index=True)
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(String(3000))
    status: Mapped[str] = mapped_column(String(10), index=True)  # queued, sent, failed, skipped or stopped
    note: Mapped[str | None] = mapped_column(String(300))
    created: Mapped[date] = mapped_column(Date)
    sent_day: Mapped[date | None] = mapped_column(Date, index=True)
    created_by: Mapped[str] = mapped_column(String(100))


class TallyLedger(Base):
    """Which Tally ledger each charge, invoice type, desk service and payment method belongs to."""
    __tablename__ = "tally_ledgers"
    key: Mapped[str] = mapped_column(String(250), primary_key=True)
    ledger: Mapped[str] = mapped_column(String(200))


class Notice(Base):
    """An announcement for the member app and the hall screens."""
    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(String(1000))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)


class Display(Base):
    """A hall or room screen that plays the slideshow by itself. The key is part of its private address."""
    __tablename__ = "displays"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    key: Mapped[str] = mapped_column(String(64), unique=True)
    config: Mapped[dict] = mapped_column(JSON)
    seen: Mapped[int | None] = mapped_column(Integer)  # unix seconds


class Problem(Base):
    """A problem a member reported from the app, with the dues shown at that moment."""
    __tablename__ = "problems"
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(Integer, index=True)
    day: Mapped[date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(String(1000))
    shown: Mapped[dict | None] = mapped_column(JSON)
    answer: Mapped[str | None] = mapped_column(String(1000))
    answered_by: Mapped[str | None] = mapped_column(String(100))
