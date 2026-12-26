"""Payments sent from the BKS Elite app with a screenshot: one new table. Nothing in the old tables changes."""
from alembic import op

from app.models import PaymentClaim

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade():
    PaymentClaim.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass  # never drop data
