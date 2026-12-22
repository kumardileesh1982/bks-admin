"""Member, associate and family photos."""
from alembic import op

from app import models as m

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    m.Photo.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
