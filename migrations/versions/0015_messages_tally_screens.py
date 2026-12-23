"""Messages, Tally ledgers, notices, hall screens, reported problems, and waiving only some charges."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    for table, column in (("period_lines", sa.Column("waived", sa.Boolean, nullable=False, server_default=sa.false())), ("waivers", sa.Column("charges", sa.JSON))):
        if column.name not in {c["name"] for c in sa.inspect(bind).get_columns(table)}:
            op.add_column(table, column)
    for t in (m.MessageText, m.Message, m.TallyLedger, m.Notice, m.Display, m.Problem):
        t.__table__.create(bind, checkfirst=True)


def downgrade():
    pass  # never drop data
