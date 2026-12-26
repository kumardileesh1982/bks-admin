"""Member groups, staff and resident guests, approvals, and the date a card was printed."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None
NEW = {"members": ["groups"], "member_cards": ["printed_on"], "family_members": ["printed_on"], "access_devices": ["groups"]}


def upgrade():
    bind = op.get_bind()
    for t in (m.MemberGroup, m.AccessPerson, m.Approval):
        t.__table__.create(bind, checkfirst=True)
    for table, names in NEW.items():
        have = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for name in names:
            if name not in have:
                c = m.Base.metadata.tables[table].c[name]
                op.add_column(table, sa.Column(name, c.type, nullable=True))


def downgrade():
    pass  # never drop data
