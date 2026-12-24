"""Ledgers and bank accounts. The names are the exact names in Tally."""
from io import BytesIO
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .auth import require, require_any
from .deps import get_db
from .importer import _txt
from .services import audit

router = APIRouter()
MANAGE = require("ledgers.manage")
START = {"vat": "Output VAT", "method:cash": "Cash-in-hand", "type:Joining fee": "Admission Fees"}  # from the BKS trial balance


def kind_of(key: str) -> str:
    return "cash" if key == "method:cash" else "bank" if key.startswith("method:") else "expense" if key.startswith("voucher") else "other" if key == "vat" else "income"


def remember(s: Session, name: str, kind: str):
    """Add a ledger that was typed somewhere else, so every name is in the one list."""
    if name and s.scalar(select(m.Ledger.id).where(func.lower(m.Ledger.name) == name.lower())) is None:
        s.add(m.Ledger(name=name, kind=kind))
        s.flush()


def seed_ledgers(s: Session):
    """First start only: the list begins with the names already used for Tally."""
    if s.get(m.Setting, "ledgers_seeded"):
        return
    names = {**START, **{f"charge:{c.name}": c.tally_ledger for c in s.scalars(select(m.ChargeType)) if c.tally_ledger},
             **dict(s.execute(select(m.TallyLedger.key, m.TallyLedger.ledger)).all())}
    for key, name in names.items():
        remember(s, name, kind_of(key))
    s.add(m.Setting(key="ledgers_seeded", value="1"))


def mapping(s: Session) -> dict[str, str]:
    out = dict(START)
    out.update({f"charge:{c.name}": c.tally_ledger for c in s.scalars(select(m.ChargeType)) if c.tally_ledger})
    out.update(dict(s.execute(select(m.TallyLedger.key, m.TallyLedger.ledger)).all()))
    return {k: v for k, v in out.items() if v}


def check(s: Session, id: int | None, kinds=("income", "other")) -> int | None:
    if id is not None:
        x = s.get(m.Ledger, id)
        if x is None or not x.active or x.kind not in kinds:
            raise HTTPException(422, "Choose a ledger from the list")
    return id


@router.get("/ledgers")
def ledgers(user: m.User = Depends(require_any("payments.receive", "billing.view", "desks.receive", "vouchers.create", "ledgers.manage")), s: Session = Depends(get_db)):
    rows = s.scalars(select(m.Ledger).order_by(m.Ledger.name)).all()
    ids = {x.name.lower(): x.id for x in rows}
    return {"rows": [{k: getattr(x, k) for k in ("id", "name", "kind", "purpose", "bank_id", "active")} for x in rows],
            "by_type": {k[5:]: ids[v.lower()] for k, v in mapping(s).items() if k.startswith("type:") and v.lower() in ids}}


class LedgerIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    kind: Literal["income", "expense", "bank", "cash", "other"]
    purpose: str | None = Field(None, max_length=200)
    bank_id: int | None = None
    active: bool = True


def _save(s: Session, x: m.Ledger, body: LedgerIn, user: m.User) -> dict:
    if s.scalar(select(m.Ledger.id).where(func.lower(m.Ledger.name) == body.name.lower(), m.Ledger.id != (x.id or 0))):
        raise HTTPException(409, "This ledger is already in the list")
    if body.bank_id is not None:
        b = s.get(m.Ledger, body.bank_id)
        if b is None or b.kind != "bank" or b.id == x.id:
            raise HTTPException(422, "Choose a bank account")
    before = {"name": x.name, "kind": x.kind} if x.id else None
    if before and before["name"] != body.name:  # the same ledger under its new name, everywhere
        for t in s.scalars(select(m.TallyLedger).where(m.TallyLedger.ledger == before["name"])):
            t.ledger = body.name
        for c in s.scalars(select(m.ChargeType).where(m.ChargeType.tally_ledger == before["name"])):
            c.tally_ledger = body.name
        for k, v in START.items():
            if v == before["name"] and s.get(m.TallyLedger, k) is None:
                s.add(m.TallyLedger(key=k, ledger=body.name))
    for k, v in body.model_dump().items():
        setattr(x, k, v)
    if x.kind == "bank":
        x.bank_id = None
    s.add(x)
    s.flush()
    audit(s, user.username, "ledger", x.id, "edit" if before else "add", before=before, after=body.model_dump())
    s.commit()
    return {"id": x.id}


@router.post("/ledgers", status_code=201)
def add(body: LedgerIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    return _save(s, m.Ledger(), body, user)


@router.put("/ledgers/{ledger_id}")
def edit(ledger_id: int, body: LedgerIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    x = s.get(m.Ledger, ledger_id)
    if x is None:
        raise HTTPException(404, "No such ledger")
    return _save(s, x, body, user)


@router.post("/ledgers/import")
def upload(file: UploadFile = File(...), user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    """The ledger list from Tally: the first column is the name, and a column "Under" or "Group" tells the kind."""
    try:
        rows = [r for r in load_workbook(BytesIO(file.file.read(5 * 1024 * 1024)), read_only=True, data_only=True).active.iter_rows(values_only=True) if any(r)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    at = next((i for i, r in enumerate(rows[:20]) if any(str(c or "").strip().lower() in ("name", "ledger", "ledger name", "particulars") for c in r)), None)
    if at is None:
        raise HTTPException(422, "The file needs a column with the heading Name, Ledger or Particulars")
    head = [str(c or "").strip().lower() for c in rows[at]]
    name_at = next(i for i, h in enumerate(head) if h in ("name", "ledger", "ledger name", "particulars"))
    group_at = next((i for i, h in enumerate(head) if h in ("under", "group", "parent", "kind", "type")), None)
    have, added = {n.lower() for n in s.scalars(select(m.Ledger.name))}, 0
    for r in rows[at + 1:]:
        name, group = _txt(r[name_at]), (_txt(r[group_at]) or "").lower() if group_at is not None else ""
        if not name or len(name) < 2 or len(name) > 200 or name.lower() in have or "total" in name.lower():
            continue
        kind = "bank" if "bank" in group else "cash" if "cash" in group else "expense" if "expense" in group or "purchase" in group else "income" if not group or "income" in group or "sales" in group else "other"
        s.add(m.Ledger(name=name, kind=kind))
        have.add(name.lower())
        added += 1
    audit(s, user.username, "ledger", 0, "import", after={"added": added})
    s.commit()
    return {"added": added}
