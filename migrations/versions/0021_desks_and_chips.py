"""Desks for each staff login, and the chip number of a contactless card."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None
NEW = {"users": ["desks"], "member_cards": ["chip"], "family_members": ["chip"], "access_people": ["chip"]}


def upgrade():
    bind = op.get_bind()
    for table, names in NEW.items():
        have = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for name in names:
            if name not in have:
                c = m.Base.metadata.tables[table].c[name]
                op.add_column(table, sa.Column(name, c.type, nullable=True))


def downgrade():
    pass  # never drop data
