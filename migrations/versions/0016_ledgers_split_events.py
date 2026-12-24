"""Ledgers and bank accounts, split payments, desk windows, event forms and entry modes, family questions, old payments."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None
NEW = {
    "payments": ["split", "account_id", "ledger_id", "details"], "vouchers": ["split", "account_id", "ledger_id"], "bills": ["ledger_id"], "contracts": ["ledger_id"],
    "desks": ["config"], "events": ["end_day", "entry", "form"], "event_passes": ["member_id", "answers"], "access_devices": ["mode", "event_id"],
    "family_members": ["in_bahrain", "working", "interests", "school"],
}


def upgrade():
    bind = op.get_bind()
    for table, names in NEW.items():
        have = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for name in names:
            if name not in have:
                c = m.Base.metadata.tables[table].c[name]
                op.add_column(table, sa.Column(name, c.type, nullable=c.nullable, server_default=c.server_default.arg if c.server_default is not None else None))
    for t in (m.Ledger, m.OldPayment):
        t.__table__.create(bind, checkfirst=True)
    op.execute("update events set end_day = day where end_day is null")
    e = m.Event.__table__
    op.execute(e.update().where(e.c.needs_pass.is_(False)).values(entry="open"))
    r = m.ListItem.__table__  # the owner's new rule: these are not asked as required when a member joins
    op.execute(r.delete().where(r.c.kind == "required", r.c.value.in_(["address_bahrain", "address_india", "profession", "designation", "company_name", "interests", "blood_group"])))


def downgrade():
    pass  # never drop data
