"""Associate member profiles, invoices, recurring charges, vouchers, desks, sponsor offers and event bookings."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

T, F = sa.true(), sa.false()
COLUMNS = {
    "member_subscriptions": [sa.Column("family_id", sa.Integer), sa.Column("ended_on", sa.Date)],
    "subscription_types": [sa.Column("for_family", sa.Boolean, nullable=False, server_default=T)],
    "payments": [sa.Column("kind", sa.String(15), nullable=False, server_default="subscription"), sa.Column("party_id", sa.Integer),
                 sa.Column("about", sa.String(300)), sa.Column("vat", sa.Numeric(12, 3)), sa.Column("reference", sa.String(100)),
                 sa.Column("desk_id", sa.Integer), sa.Column("settlement_id", sa.Integer)],
    "events": [sa.Column("venue", sa.String(100)), sa.Column("starts", sa.String(5)), sa.Column("ends", sa.String(5)), sa.Column("crowd", sa.Integer),
               sa.Column("facilities", sa.JSON), sa.Column("public", sa.Boolean, nullable=False, server_default=F),
               sa.Column("needs_pass", sa.Boolean, nullable=False, server_default=T), sa.Column("cancelled", sa.Boolean, nullable=False, server_default=F),
               sa.Column("note", sa.String(500))],
    "family_members": [sa.Column("cpr", sa.String(20)), sa.Column("mobile", sa.String(20)), sa.Column("whatsapp", sa.String(20)), sa.Column("email", sa.String(200)),
                       sa.Column("blood_group", sa.String(5)), sa.Column("education", sa.String(50)), sa.Column("profession", sa.String(100)),
                       sa.Column("designation", sa.String(100)), sa.Column("company_name", sa.String(200))],
}


def upgrade():
    bind = op.get_bind()
    for table, columns in COLUMNS.items():
        have = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for c in columns:
            if c.name not in have:
                op.add_column(table, c)
    for t in (m.ListItem, m.Party, m.Contract, m.Bill, m.BillAllocation, m.Voucher, m.Desk, m.Settlement, m.Offer, m.OfferUse, m.PrivilegeCode, m.Picture):
        t.__table__.create(bind, checkfirst=True)
    # subscriptions of a spouse or child were kept by name: link them to the person
    subs = sa.table("member_subscriptions", sa.column("id", sa.Integer), sa.column("member_id", sa.Integer), sa.column("person", sa.String), sa.column("family_id", sa.Integer))
    fam = sa.table("family_members", sa.column("id", sa.Integer), sa.column("member_id", sa.Integer), sa.column("name", sa.String), sa.column("active", sa.Boolean))
    people = {(f.member_id, f.name.strip().lower()): f.id for f in bind.execute(sa.select(fam).order_by(fam.c.active, fam.c.id))}
    for r in bind.execute(sa.select(subs).where(subs.c.person != "", subs.c.family_id.is_(None))).all():
        found = people.get((r.member_id, r.person.strip().lower()))
        if found:
            bind.execute(subs.update().where(subs.c.id == r.id).values(family_id=found))


def downgrade():
    pass  # never drop data
