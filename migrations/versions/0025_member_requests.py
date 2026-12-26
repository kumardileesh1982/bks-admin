"""Requests from the BKS Elite app that need approval (new child or spouse, new photo): one new table."""
from alembic import op

from app.models import MemberRequest

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade():
    MemberRequest.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass  # never drop data
