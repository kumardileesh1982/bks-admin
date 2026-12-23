"""Library receipts, and a due date kept on each loan."""
from datetime import timedelta

import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    m.LibraryReceipt.__table__.create(bind, checkfirst=True)
    if "due_on" not in {c["name"] for c in sa.inspect(bind).get_columns("loans")}:
        op.add_column("loans", sa.Column("due_on", sa.Date))
    loans = sa.table("loans", sa.column("id", sa.Integer), sa.column("issued_on", sa.Date), sa.column("due_on", sa.Date))
    kv = sa.table("settings_kv", sa.column("key", sa.String), sa.column("value", sa.String))
    days = int(bind.scalar(sa.select(kv.c.value).where(kv.c.key == "library_days")) or 14)
    for r in bind.execute(sa.select(loans).where(loans.c.due_on.is_(None))).all():
        bind.execute(loans.update().where(loans.c.id == r.id).values(due_on=r.issued_on + timedelta(days=days)))


def downgrade():
    pass  # never drop data
