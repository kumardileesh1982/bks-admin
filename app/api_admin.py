"""Admin-only tools. For now: import members from the Odoo Excel export."""
from io import BytesIO

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from . import models as m
from .auth import require
from .deps import get_db
from .importer import import_members

router = APIRouter()
MAX_BYTES = 10 * 1024 * 1024
NEEDED = {"Member Number", "Name"}


@router.post("/admin/import-members")
def import_members_file(file: UploadFile = File(...), user: m.User = Depends(require("users.manage")),
                        s: Session = Depends(get_db)):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is too big (the limit is 10 MB)")
    try:
        ws = load_workbook(BytesIO(data), read_only=True, data_only=True).active
        rows = ws.iter_rows(values_only=True)
        header = [str(c).strip() if c is not None else "" for c in next(rows)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    missing = NEEDED - set(header)
    if missing:
        raise HTTPException(422, "The first row must contain these columns: " + ", ".join(sorted(missing)))
    records = [dict(zip(header, r)) for r in rows if any(c is not None for c in r)]
    report = import_members(s, records, who=user.username)
    s.commit()
    return report
