"""Access control and event pass tables."""
from alembic import op

from app import models as m

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    for t in (m.Setting, m.AccessOverride, m.MemberCard, m.Event, m.EventPass, m.AccessLog):
        t.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
