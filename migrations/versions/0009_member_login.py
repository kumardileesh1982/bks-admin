"""Member one-time login codes."""
from alembic import op

from app import models as m

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    m.MemberLogin.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
