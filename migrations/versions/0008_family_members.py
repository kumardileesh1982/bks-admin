"""Spouse and children with their own QR cards."""
from alembic import op

from app import models as m

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    m.FamilyMember.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
