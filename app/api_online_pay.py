"""BenefitPay from the BKS Elite app. The member pays in the BenefitPay app and sends the screenshot here.
Nothing counts as paid until a person checked the bank account and approved it. Only then the receipt is made."""
import base64
import binascii
import hashlib
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from .api_approvals import NEED, approvers
from .api_library import _setting
from .api_me import main_only, today
from .api_receipts import token as receipt_token
from .auth import require
from .billing import ZERO, money
from .deps import get_db
from .services import BillingError, audit, next_receipt_no, outstanding, preview_payment, receive_payment

router = APIRouter()
KEYS = {"on": "0", "iban": "", "name": "", "account": "", "approver": "", "keep_days": "90"}
WAIT_HOURS = 24


def config(s: Session) -> dict[str, str]:
    return {k: _setting(s, "pay_" + k, default) for k, default in KEYS.items()}


def is_on(s: Session) -> bool:
    return _setting(s, "pay_on", "0") == "1"


def good_iban(text: str) -> bool:
    """A Bahrain IBAN has 22 letters and digits, and two of them are a check of the rest."""
    return bool(re.fullmatch(r"BH\d{2}[A-Z]{4}[A-Z0-9]{14}", text)) and int("".join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


# ---- the admin -----------------------------------------------------------
class Config(BaseModel):
    on: bool
    iban: str = Field("", max_length=40)
    name: str = Field("", max_length=100)
    account: int | None = None  # the bank account in Ledgers and banks
    approver: str | None = Field(None, max_length=100)  # empty: everyone with the permission
    keep_days: int = Field(90, ge=7, le=3650)


@router.get("/settings/online-pay")
def get_config(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    c = config(s)
    return {"on": c["on"] == "1", "iban": c["iban"], "name": c["name"], "account": int(c["account"]) if c["account"] else None, "approver": c["approver"] or None, "keep_days": int(c["keep_days"]),
            "people": [{"username": u.username, "name": u.full_name} for u in approvers(s, "payment", "")],
            "accounts": [{"id": x.id, "name": x.name} for x in s.scalars(select(m.Ledger).where(m.Ledger.kind == "bank", m.Ledger.active).order_by(m.Ledger.name))]}


@router.put("/settings/online-pay")
def put_config(body: Config, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    iban, name = re.sub(r"\s", "", body.iban).upper(), body.name.strip()
    if iban and not good_iban(iban):
        raise HTTPException(422, "This IBAN is not correct. A Bahrain IBAN starts with BH and has 22 letters and digits. Copy it from the bank.")
    if body.on and not (iban and name):
        raise HTTPException(422, "Write the IBAN and the account name first")
    people = {u.username for u in approvers(s, "payment", "")}
    if body.approver and body.approver not in people:
        raise HTTPException(422, "Choose the approver from the list")
    if body.on and not people:
        raise HTTPException(422, "Nobody can approve these payments yet. Give the permission in Staff logins first.")
    if body.account:
        x = s.get(m.Ledger, body.account)
        if x is None or x.kind != "bank" or not x.active:
            raise HTTPException(422, "Choose a bank account from the list")
    before = config(s)
    after = {"on": "1" if body.on else "0", "iban": iban, "name": name, "account": str(body.account or ""), "approver": body.approver or "", "keep_days": str(body.keep_days)}
    for k, v in after.items():
        s.merge(m.Setting(key="pay_" + k, value=v))
    if before != after:
        audit(s, user.username, "system", 0, "online_pay_settings", before=before, after=after)
    if before["approver"] != after["approver"]:  # what is waiting goes to the new person too
        s.execute(update(m.Approval).where(m.Approval.kind == "payment", m.Approval.status == "pending").values(approver=body.approver or None))
    s.commit()
    return {"ok": True}


# ---- the member ----------------------------------------------------------
def _approval(s: Session, claim: m.PaymentClaim) -> m.Approval:
    return s.scalar(select(m.Approval).where(m.Approval.kind == "payment", m.Approval.ref_id == claim.id))


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def claims_of(s: Session, member: m.Member, limit: int = 5) -> list[dict]:
    out = []
    for c, a in s.execute(select(m.PaymentClaim, m.Approval).join(m.Approval, (m.Approval.kind == "payment") & (m.Approval.ref_id == m.PaymentClaim.id))
                          .where(m.PaymentClaim.member_id == member.id, m.Approval.status != "withdrawn").order_by(m.PaymentClaim.id.desc()).limit(limit)):
        p = s.get(m.Payment, c.payment_id) if c.payment_id else None
        out.append({"id": c.id, "day": c.day, "amount": f"{c.amount:.3f}", "covers": c.covers, "status": a.status, "note": a.note if a.status == "refused" else None,
                    "late": a.status == "pending" and datetime.now(timezone.utc) - _utc(c.sent_at) > timedelta(hours=WAIT_HOURS),
                    "receipt": {"no": p.receipt_no, "url": f"/static/receipt.html#no={p.receipt_no}&t={receipt_token(p.receipt_no)}"} if p else None})
    return out


def _covers(member: m.Member, r: dict) -> list[dict]:
    names, out = {x.key: x.label for x in member.subscriptions}, {}
    for p in r["periods"]:
        x = out.setdefault(p["subscription"], {"name": names[p["subscription"]], "from": str(p["start"]), "to": str(p["end"]), "months": 0})
        x["months"] += 1
        x["from"], x["to"] = min(x["from"], str(p["start"])), max(x["to"], str(p["end"]))
    return list(out.values())


def _work_out(s: Session, member: m.Member, months: int, codes: list[str], day) -> dict:
    try:
        r = preview_payment(s, member, months, codes, day)
    except BillingError as e:
        raise HTTPException(422, str(e))
    return {"amount": r["amount_due"], "vat": r["vat"], "covers": _covers(member, r)}


def _need_on(s: Session):
    if not is_on(s):
        raise HTTPException(409, "Payment from the app is not open now. Please pay at the BKS office.")


@router.get("/member-app/pay")
def pay_page(member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    _need_on(s)
    c, dues = config(s), outstanding(s, member, today())["by_subscription"]
    s.commit()
    return {"iban": c["iban"], "name": c["name"], "note": f"{member.member_number} {member.name}"[:60], "claims": claims_of(s, member),
            "subscriptions": [{"code": x.key, "name": x.label, "due": str(dues[x.key])} for x in member.subscriptions if x.ended_on is None or dues[x.key] > ZERO]}


class Choice(BaseModel):
    months: int = Field(ge=0, le=12)  # 0: all that is outstanding
    codes: list[str] = Field(min_length=1, max_length=30)


@router.post("/member-app/pay/amount")
def amount(body: Choice, member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    _need_on(s)
    try:
        return _work_out(s, member, body.months, body.codes, today())
    finally:
        s.rollback()  # nothing is saved by looking


class Claim(Choice):
    amount: str = Field(max_length=20)  # what the member saw and paid
    reference: str = Field("", max_length=60)
    image: str = Field(max_length=1_400_000)


@router.post("/member-app/pay/claims", status_code=201)
def send_claim(body: Claim, member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    _need_on(s)
    try:
        data = base64.b64decode(body.image, validate=True)
    except binascii.Error:
        data = b""
    if not data.startswith(b"\xff\xd8\xff"):
        raise HTTPException(422, "The screenshot must be a picture")
    try:
        r = _work_out(s, member, body.months, body.codes, today())
    finally:
        s.rollback()  # the months worked out here are saved only with the approval
    s.execute(select(m.Member.id).where(m.Member.id == member.id).with_for_update())  # a double press sends it once
    if any(c["status"] == "pending" for c in claims_of(s, member, 50)):
        raise HTTPException(409, "Your last payment still waits for the office. Please wait for the answer first.")
    digest, day = hashlib.sha256(data).hexdigest(), today()
    if s.scalar(select(m.PaymentClaim.id).join(m.Approval, (m.Approval.kind == "payment") & (m.Approval.ref_id == m.PaymentClaim.id))
                .where(m.PaymentClaim.picture_hash == digest, m.Approval.status.in_(("pending", "approved"))).limit(1)):
        raise HTTPException(409, "This screenshot was already sent before")
    if money(r["amount"]) <= ZERO:
        raise HTTPException(409, "Nothing is due for this choice")
    if r["amount"] != body.amount:
        raise HTTPException(409, f"The amount for this choice is now BD {r['amount']}. If you paid another amount, please contact the BKS office.")
    c = m.PaymentClaim(member_id=member.id, day=day, months=body.months, codes=body.codes, covers=r["covers"], amount=money(r["amount"]), reference=body.reference.strip() or None, picture=data, picture_hash=digest)
    s.add(c)
    s.flush()
    chosen = config(s)["approver"]
    s.add(m.Approval(kind="payment", ref_id=c.id, asked_by="member-app", asked_on=day, approver=chosen if chosen in {u.username for u in approvers(s, "payment", "")} else None))
    audit(s, "member-app", "member", member.id, "payment_sent", after={"amount": r["amount"], "reference": c.reference})
    s.commit()
    return {"id": c.id}


@router.post("/member-app/pay/claims/{claim_id}/withdraw")
def withdraw(claim_id: int, member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    """The member sent the wrong picture and takes it back, while nobody decided yet."""
    c = s.get(m.PaymentClaim, claim_id)
    if c is None or c.member_id != member.id:
        raise HTTPException(404, "Not found")
    a = s.scalar(select(m.Approval).where(m.Approval.kind == "payment", m.Approval.ref_id == c.id).with_for_update())
    if a.status != "pending":
        raise HTTPException(409, "The office already answered this one")
    a.status, c.picture = "withdrawn", None
    audit(s, "member-app", "member", member.id, "payment_taken_back", after={"amount": f"{c.amount:.3f}"})
    s.commit()
    return {"ok": True}


# ---- the person who approves ---------------------------------------------
def row_of(s: Session, a: m.Approval) -> dict | None:
    """For the Approvals page."""
    c = s.get(m.PaymentClaim, a.ref_id)
    x = c and s.get(m.Member, c.member_id)
    if x is None:
        return None
    p = s.get(m.Payment, c.payment_id) if c.payment_id else None
    same = s.scalar(select(m.PaymentClaim.id).where(m.PaymentClaim.reference == c.reference, m.PaymentClaim.id != c.id).limit(1)) if c.reference else None
    return {"claim": c.id, "number": x.member_number, "name": x.name, "mobile": x.mobile, "amount": f"{c.amount:.3f}", "covers": c.covers, "reference": c.reference, "sent_at": _utc(c.sent_at), "picture": c.picture is not None,
            "receipt": p.receipt_no if p else None, "same_reference": bool(same)}


@router.get("/online-pay/claims/{claim_id}/picture")
def picture(claim_id: int, user: m.User = Depends(require(NEED["payment"])), s: Session = Depends(get_db)):
    c = s.get(m.PaymentClaim, claim_id)
    if c is None or c.picture is None:
        raise HTTPException(404, "The screenshot is no longer kept")
    return {"image": "data:image/jpeg;base64," + base64.b64encode(c.picture).decode()}


def accept(s: Session, a: m.Approval, user: m.User, force: bool) -> m.Payment:
    """The approver found the money in the bank account: now it is a payment with a receipt. The caller commits."""
    c = s.get(m.PaymentClaim, a.ref_id)
    member = c and s.get(m.Member, c.member_id)
    if member is None or c.payment_id:
        raise HTTPException(409, "This payment is not waiting any more")
    s.execute(select(m.Member.id).where(m.Member.id == member.id).with_for_update())
    if not force:
        back = select(m.Payment.reverses_id).where(m.Payment.reverses_id.is_not(None))
        twin = s.scalar(select(m.Payment).where(m.Payment.member_id == member.id, m.Payment.kind == "subscription", m.Payment.amount == c.amount, m.Payment.paid_on >= c.day,
                                                m.Payment.reverses_id.is_(None), m.Payment.id.not_in(back)).limit(1))
        if twin:
            raise HTTPException(409, f"Receipt {twin.receipt_no} for the same member and amount was already made. Is it the same money? Approve again only if the bank shows a second transfer.")
    try:
        r = preview_payment(s, member, c.months, c.codes, c.day)
        if not force and (_covers(member, r) != c.covers or money(r["amount_due"]) != money(c.amount)):
            now = "; ".join(f"{x['name']} {x['from'][8:]}/{x['from'][5:7]}/{x['from'][:4]} to {x['to'][8:]}/{x['to'][5:7]}/{x['to'][:4]}" for x in _covers(member, r)) or "nothing"
            raise HTTPException(409, f"The dues changed after the member sent this. The payment would now go to: {now}. Approve again if this is right.")
        bank = _setting(s, "pay_account", "")
        ledger = s.get(m.Ledger, int(bank)) if bank else None
        day = today()
        p = receive_payment(s, member, c.amount, "benefitpay", day, next_receipt_no(s, day), user.username, months=c.months, codes=c.codes, force=True,
                            account_id=ledger.id if ledger and ledger.active else None, as_of=c.day)
        p.reference = c.reference
        s.flush()
    except BillingError:
        s.rollback()
        raise HTTPException(409, "The dues of this choice are already paid. Receive the money on the page of the member for the months ahead, then refuse this one with a note.")
    except IntegrityError:  # another desk took this receipt number at the same moment
        s.rollback()
        raise HTTPException(503, "Another payment was saved at the same moment. Nothing was saved here. Please press again.")
    c.payment_id = p.id
    return p


def clean(s: Session):
    """Screenshots are only needed for some time. The payment and the approval stay."""
    old = today() - timedelta(days=int(config(s)["keep_days"]))
    done = select(m.Approval.ref_id).where(m.Approval.kind == "payment", m.Approval.status != "pending", m.Approval.decided_on < old)
    s.execute(update(m.PaymentClaim).where(m.PaymentClaim.picture.is_not(None), m.PaymentClaim.id.in_(done)).values(picture=None).execution_options(synchronize_session=False))
