"""How money is paid: one method, or split over several, such as part cash and part BenefitPay."""
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import models as m
from .billing import ZERO, money

METHODS = {"cash": "Cash", "benefitpay": "BenefitPay", "card": "Card", "bank": "Bank transfer", "cheque": "Cheque"}


class Part(BaseModel):
    method: str
    amount: Decimal | None = Field(None, gt=0, le=1_000_000, decimal_places=3)  # empty: the whole amount
    account_id: int | None = None
    ref: str | None = Field(None, max_length=60)  # the cheque number


def account(s: Session, id: int | None) -> int | None:
    if id is not None:
        x = s.get(m.Ledger, id)
        if x is None or x.kind != "bank" or not x.active:
            raise HTTPException(422, "Choose a bank account from the list")
    return id


def _part(x: Part, amount: Decimal) -> dict:
    return {"method": x.method, "amount": f"{amount:.3f}", "account_id": x.account_id, **({"ref": x.ref} if x.ref else {})}


def read(s: Session, parts: list[Part] | None, method: str | None, total: Decimal) -> dict:
    """The columns method, split and account_id for a payment or voucher."""
    parts = parts or [Part(method=method or "")]
    if any(x.method not in METHODS for x in parts):
        raise HTTPException(422, "Unknown payment method")
    for x in parts:
        x.account_id = None if x.method == "cash" else account(s, x.account_id)
        x.ref = (x.ref or "").strip() or None if x.method == "cheque" else None
    if len(parts) == 1:
        if parts[0].amount is not None and money(parts[0].amount) != money(total):
            raise HTTPException(409, f"The amount to pay is BD {money(total):.3f}. Please check it again.")
        if parts[0].ref:  # kept with the part, so the cheque number is on the receipt
            return {"method": "cheque", "split": [_part(parts[0], money(total))], "account_id": parts[0].account_id}
        return {"method": parts[0].method, "split": None, "account_id": parts[0].account_id}
    if any(x.amount is None for x in parts) or money(sum((x.amount for x in parts), ZERO)) != money(total):
        raise HTTPException(422, f"The split amounts must add up to BD {money(total):.3f}")
    if len({(x.method, x.account_id) for x in parts}) != len(parts):
        raise HTTPException(422, "Use each payment method once in a split")
    return {"method": "split", "split": [_part(x, x.amount) for x in parts], "account_id": None}


def parts_of(p) -> list[tuple[str, Decimal, int | None]]:
    """(method, amount, bank account) for each part of a payment or voucher."""
    if p.split:
        return [(x["method"], Decimal(x["amount"]), x.get("account_id")) for x in p.split]
    return [(p.method, p.amount, p.account_id)]


def words(p) -> str:
    name = lambda x: METHODS.get(x["method"], x["method"]) + (f" No. {x['ref']}" if x.get("ref") else "")
    if not p.split:
        return METHODS.get(p.method, p.method)
    return name(p.split[0]) if len(p.split) == 1 else " + ".join(f"{name(x)} {Decimal(x['amount']):.3f}" for x in p.split)


def rows(p) -> list[dict]:
    """The same parts for the screen, to change them."""
    return [{"method": x["method"], "amount": x["amount"], "account_id": x.get("account_id"), "ref": x.get("ref")} for x in p.split] if p.split else \
        [{"method": p.method, "amount": f"{p.amount:.3f}", "account_id": p.account_id, "ref": None}]
