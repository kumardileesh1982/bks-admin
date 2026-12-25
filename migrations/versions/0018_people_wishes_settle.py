"""Permissions for each person, chosen approvers, part settlement of a desk, birthday and wedding wishes."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None
NEW = {"users": ["title", "perms", "cards_off"], "waivers": ["approvers"], "settlements": ["received", "received_by", "note"], "members": ["date_of_wedding", "celebrate", "no_wishes"]}


def upgrade():
    bind = op.get_bind()
    for table, names in NEW.items():
        have = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for name in names:
            if name not in have:
                c = m.Base.metadata.tables[table].c[name]
                op.add_column(table, sa.Column(name, c.type, nullable=c.nullable, server_default=c.server_default.arg if c.server_default is not None else None))


def downgrade():
    pass  # never drop data
