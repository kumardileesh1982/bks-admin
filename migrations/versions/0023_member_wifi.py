"""Member Wi-Fi: six new tables. Nothing in the old tables changes."""
from alembic import op

from app.wifi.models import TABLES

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade():
    for t in TABLES:
        t.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass  # never drop data
