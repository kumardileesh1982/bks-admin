"""Gates, cameras, family overrides, a fuller entry log, and waive off restarts."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

COLUMNS = {
    "access_log": [sa.Column("source", sa.String(10), nullable=False, server_default="screen"), sa.Column("device_id", sa.Integer),
                   sa.Column("member_id", sa.Integer), sa.Column("plate", sa.String(20)), sa.Column("uid", sa.String(80))],
    "waivers": [sa.Column("kind", sa.String(10), nullable=False, server_default="months"), sa.Column("subscription_id", sa.Integer),
                sa.Column("restart_date", sa.Date), sa.Column("decided_note", sa.String(300))],
}


def upgrade():
    bind = op.get_bind()
    for t in (m.AccessDevice, m.FamilyOverride, m.GateCommand):
        t.__table__.create(bind, checkfirst=True)
    insp = sa.inspect(bind)
    for table, columns in COLUMNS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        for c in columns:
            if c.name not in have:
                op.add_column(table, c)
    if "ix_access_log_uid" not in {i["name"] for i in sa.inspect(bind).get_indexes("access_log")}:
        op.create_index("ix_access_log_uid", "access_log", ["uid"])


def downgrade():
    pass  # never drop data
