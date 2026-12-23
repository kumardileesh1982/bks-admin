"""Library tables."""
from alembic import op

from app import models as m

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    for t in (m.Book, m.LibraryGuest, m.Loan):  # loans point to guests, so guests come first
        t.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
