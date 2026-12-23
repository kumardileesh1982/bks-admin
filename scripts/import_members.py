"""Usage: python scripts/import_members.py members.xlsx   (set DATABASE_URL to import into PostgreSQL)"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from app.db import Base, make_engine, make_session_factory
from app.importer import headings, import_members
from app.services import seed_defaults

ws = load_workbook(sys.argv[1], read_only=True).active
rows = ws.iter_rows(values_only=True)
header = headings(next(rows))
data = [dict(zip(header, r)) for r in rows if any(c is not None for c in r)]
engine = make_engine()
Base.metadata.create_all(engine)
with make_session_factory(engine)() as s:
    seed_defaults(s)
    report = import_members(s, data)
    s.commit()
print(json.dumps({k: (v if k != "review" else len(v)) for k, v in report.items()}))
