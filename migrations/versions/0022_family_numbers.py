"""Membership numbers of spouses and children, and their login to the BKS Elite app."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    m.FamilyLogin.__table__.create(bind, checkfirst=True)
    if "digit" not in {c["name"] for c in sa.inspect(bind).get_columns("family_members")}:
        op.add_column("family_members", sa.Column("digit", sa.Integer(), nullable=True))


def downgrade():
    pass  # never drop data
