"""Export to Tally: every receipt and voucher as a Tally voucher (XML), and the same rows in Excel.

A receipt: the cash or bank ledger is debited, the income ledgers and VAT are credited. In Tally's XML a debit is a
negative amount with ISDEEMEDPOSITIVE Yes. A reversal is the same entry turned around. Desk money is exported on the day it is settled.
"""
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import models as m
from .api_access import excel
from .api_lists import values as list_values
from .api_members import today
from .auth import require
from .billing import ZERO, money
from .deps import get_db
from .services import audit

router = APIRouter(prefix="/tally")
USE = require("tally.export")
METHOD = {"cash": "Cash", "benefitpay": "BenefitPay", "card": "Card", "bank": "Bank transfer"}
START = {"vat": "Output VAT", "method:cash": "Cash-in-hand", "type:Joining fee": "Admission Fees"}  # from the BKS trial balance


def split(total: Decimal, parts: list[tuple[str, Decimal]]) -> dict[str, Decimal]:
    """Share an amount over its parts. The last part takes the rounding, so the sum is always exact."""
    whole, left, out = sum((v for _, v in parts), ZERO), total, {}
    for i, (key, v) in enumerate(parts):
        share = left if i == len(parts) - 1 else money(total * v / whole)
        left -= share
        out[key] = out.get(key, ZERO) + share
    return out


def _merge(a: dict, b: dict):
    for k, v in b.items():
        a[k] = a.get(k, ZERO) + v


def entries(s: Session, day_from: date, day_to: date) -> list[dict]:
    """Each entry: date, number, type, name, narration, method key, and the ledger keys with their amounts."""
    out = []
    pays = s.scalars(select(m.Payment).where(m.Payment.paid_on.between(day_from, day_to), m.Payment.kind != "desk").order_by(m.Payment.id)
                     .options(selectinload(m.Payment.allocations))).all()
    ids = {a.period_id for p in pays for a in p.allocations}
    periods = {x.id: x for x in s.scalars(select(m.Period).where(m.Period.id.in_(ids)).options(selectinload(m.Period.lines)))} if ids else {}
    bills: dict[int, list] = {}
    for a, b in s.execute(select(m.BillAllocation, m.Bill).join(m.Bill, m.Bill.id == m.BillAllocation.bill_id).join(m.Payment, m.Payment.id == m.BillAllocation.payment_id)
                          .where(m.Payment.paid_on.between(day_from, day_to))):
        bills.setdefault(a.payment_id, []).append((a.amount, b))
    names = dict(s.execute(select(m.Member.id, m.Member.name)).all()) if pays else {}
    for p in pays:
        parts: dict[str, Decimal] = {}
        for a in p.allocations:
            x = periods[a.period_id]
            lines = [(f"charge:{l.charge_name}", l.amount) for l in x.lines if not l.waived]
            _merge(parts, split(a.amount, lines + ([("vat", x.vat)] if x.vat else [])))
        for amount, b in bills.get(p.id, []):
            _merge(parts, split(amount, [(f"type:{b.invoice_type}", b.untaxed)] + ([("vat", b.vat)] if b.vat else [])))
        if not parts:
            parts = {"general": p.amount - (p.vat or ZERO)} | ({"vat": p.vat} if p.vat else {})
        name = p.payer_name or names.get(p.member_id, "")
        out.append({"day": p.paid_on, "number": p.receipt_no, "type": "Receipt", "name": name, "method": f"method:{p.method}", "parts": parts,
                    "text": f"{name}: {p.about or 'Subscription'}" + (f" ({p.reference})" if p.reference else "") + (". Reversal: " + p.reason if p.reverses_id and p.reason else "")})
    desks = dict(s.execute(select(m.Desk.id, m.Desk.name)).all())
    for x in s.scalars(select(m.Settlement).where(m.Settlement.day.between(day_from, day_to)).order_by(m.Settlement.id)):
        by: dict[str, dict] = {}
        for p in s.scalars(select(m.Payment).where(m.Payment.settlement_id == x.id)):
            _merge(by.setdefault(p.method, {}), {f"desk:{p.about}": p.amount})
        for method, parts in by.items():
            out.append({"day": x.day, "number": f"SET-{x.id}-{method}", "type": "Receipt", "name": desks[x.desk_id], "method": f"method:{method}", "parts": parts,
                        "text": f"{desks[x.desk_id]} collection settled"})
    for v in s.scalars(select(m.Voucher).where(m.Voucher.paid_on.between(day_from, day_to), m.Voucher.cancelled.is_(False)).order_by(m.Voucher.id)):
        key = f"voucher:{v.about}" if v.about in set(list_values(s, "voucher_about")) else "voucher"
        out.append({"day": v.paid_on, "number": v.number, "type": "Payment", "name": v.pay_to, "method": f"method:{v.method}", "parts": {key: v.amount}, "text": f"{v.pay_to}: {v.about}"})
    return out


def ledgers(s: Session) -> dict[str, str]:
    out = dict(START)
    out.update({f"charge:{c.name}": c.tally_ledger for c in s.scalars(select(m.ChargeType)) if c.tally_ledger})
    out.update(dict(s.execute(select(m.TallyLedger.key, m.TallyLedger.ledger)).all()))
    return {k: v for k, v in out.items() if v}


def _label(key: str) -> tuple[str, str]:
    kind, _, name = key.partition(":")
    return {"charge": ("Subscription charges", name), "type": ("Invoice types", name), "desk": ("Desk services", name), "method": ("Received or paid by", METHOD.get(name, name)),
            "voucher": ("Payment vouchers", name or "All other vouchers"), "general": ("General receipts", "Without an invoice"), "vat": ("VAT", "VAT 10%")}[kind]


@router.get("/ledgers")
def show(user: m.User = Depends(USE), s: Session = Depends(get_db)):
    keys = [f"charge:{n}" for n in s.scalars(select(m.ChargeType.name).order_by(m.ChargeType.id))] + ["vat"] + [f"type:{v}" for v in list_values(s, "invoice_type")] + ["general"]
    for d in s.scalars(select(m.Desk).order_by(m.Desk.id)):
        keys += [f"desk:{v}" for v in list_values(s, f"desk:{d.id}")]
    keys += ["voucher"] + [f"voucher:{v}" for v in list_values(s, "voucher_about")] + [f"method:{k}" for k in METHOD]
    have = ledgers(s)
    last = s.scalars(select(m.AuditLog).where(m.AuditLog.entity == "tally", m.AuditLog.action == "export").order_by(m.AuditLog.id.desc()).limit(10))
    return {"ledgers": [{"key": k, "group": _label(k)[0], "label": _label(k)[1], "ledger": have.get(k, "")} for k in dict.fromkeys(keys)],
            "exports": [{"by": x.who, "at": x.at, **(x.after or {})} for x in last]}


@router.put("/ledgers")
def save(body: dict[str, str], user: m.User = Depends(USE), s: Session = Depends(get_db)):
    for k, v in body.items():
        if k.partition(":")[0] not in ("charge", "type", "desk", "method", "voucher", "general", "vat") or len(k) > 250 or len(v) > 200:
            raise HTTPException(422, "Unknown ledger")
        s.merge(m.TallyLedger(key=k, ledger=" ".join(v.split())))
    audit(s, user.username, "tally", 0, "ledgers", after={"changed": len(body)})
    s.commit()
    return {"ok": True}


def _rows(s: Session, day_from: date, day_to: date) -> tuple[list[dict], dict[str, str], list[str]]:
    if day_to < day_from or (day_to - day_from).days > 400 or day_to > today():
        raise HTTPException(422, "Check the dates. At most one year, and not after today.")
    rows, have = entries(s, day_from, day_to), ledgers(s)
    missing = sorted({k for r in rows for k in (*r["parts"], r["method"]) if k not in have})
    return rows, have, missing


@router.get("/preview")
def preview(day_from: date, day_to: date, user: m.User = Depends(USE), s: Session = Depends(get_db)):
    rows, have, missing = _rows(s, day_from, day_to)
    total: dict[str, list] = {}
    for r in rows:
        sign = 1 if r["type"] == "Receipt" else -1
        amount = sum(r["parts"].values(), ZERO)
        for k, v in [(r["method"], sign * amount), *((k, -sign * v) for k, v in r["parts"].items())]:
            x = total.setdefault(have.get(k) or "Not chosen: " + " / ".join(_label(k)), [ZERO, ZERO])
            x[0 if v > 0 else 1] += abs(v)
    return {"count": len(rows), "missing": [" / ".join(_label(k)) for k in missing],
            "totals": [{"ledger": k, "debit": f"{d:.3f}", "credit": f"{c:.3f}"} for k, (d, c) in sorted(total.items())]}


def _lines(r: dict, have: dict[str, str]) -> tuple[str, list[tuple[str, Decimal]]]:
    """The Tally voucher type and its lines (plus is a debit). Money given back is a Payment in Tally, because cash is credited."""
    amount, sign = sum(r["parts"].values(), ZERO), 1 if r["type"] == "Receipt" else -1
    kind = r["type"] if amount > 0 else "Payment" if r["type"] == "Receipt" else "Receipt"
    return kind, [(n, v) for n, v in [(have[r["method"]], sign * amount), *((have[k], -sign * v) for k, v in r["parts"].items())] if v]


def _voucher(r: dict, have: dict[str, str]) -> str:
    kind, lines = _lines(r, have)
    body = "".join(f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(n)}</LEDGERNAME><ISDEEMEDPOSITIVE>{'Yes' if v > 0 else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{-v:.3f}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                   for n, v in lines)
    q = escape(r["number"], {'"': "&quot;"})
    return (f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><VOUCHER REMOTEID="BKS-{q}" VCHTYPE="{kind}" ACTION="Create" OBJVIEW="Accounting Voucher View"><DATE>{r["day"]:%Y%m%d}</DATE>'
            f'<EFFECTIVEDATE>{r["day"]:%Y%m%d}</EFFECTIVEDATE><VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME><VOUCHERNUMBER>{q}</VOUCHERNUMBER><REFERENCE>{q}</REFERENCE>'
            f'<NARRATION>{escape(r["text"])}</NARRATION>{body}</VOUCHER></TALLYMESSAGE>')


def to_xml(rows: list[dict], have: dict[str, str]) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME></REQUESTDESC>'
            "<REQUESTDATA>\n" + "\n".join(_voucher(r, have) for r in rows if any(r["parts"].values())) + "\n</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>\n")


@router.get("/export")
def export(day_from: date, day_to: date, form: str = "xml", user: m.User = Depends(USE), s: Session = Depends(get_db)):
    rows, have, missing = _rows(s, day_from, day_to)
    if missing:
        raise HTTPException(409, "Choose the Tally ledger for: " + ", ".join(" / ".join(_label(k)) for k in missing))
    if not rows:
        raise HTTPException(409, "There is nothing to export in these dates")
    audit(s, user.username, "tally", 0, "export", after={"from": str(day_from), "to": str(day_to), "form": form, "rows": len(rows)})
    s.commit()
    if form == "xlsx":
        out = []
        for r in rows:
            kind, lines = _lines(r, have)
            for name, v in lines:
                out.append([r["day"], kind, r["number"], name, float(v) if v > 0 else None, float(-v) if v < 0 else None, r["text"]])
        return excel(["Date", "Voucher type", "Number", "Ledger", "Debit", "Credit", "Narration"], out)
    return Response(to_xml(rows, have), media_type="application/xml")
