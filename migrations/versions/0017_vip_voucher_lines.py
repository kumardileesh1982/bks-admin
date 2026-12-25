"""VIP members and guests, vouchers with several lines, and Members only as the normal entry mode."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None
NEW = {"members": ["vip"], "event_passes": ["vip"], "vouchers": ["lines", "distribute"]}


def upgrade():
    bind = op.get_bind()
    for table, names in NEW.items():
        have = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        for name in names:
            if name not in have:
                c = m.Base.metadata.tables[table].c[name]
                op.add_column(table, sa.Column(name, c.type, nullable=c.nullable, server_default=c.server_default.arg if c.server_default is not None else None))
    # The owner's rule: the normal mode is Members only. A place that is set for one event keeps its mode.
    op.execute("update access_devices set mode = 'members' where mode = 'guests_members' and event_id is null")
    op.execute("delete from settings_kv where key = 'gate_mode' and value = 'guests_members'")


def downgrade():
    pass  # never drop data
