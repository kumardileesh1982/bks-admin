"""Extra member details (family, emergency contacts, vehicles and so on)."""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    if "extra" not in [c["name"] for c in sa.inspect(op.get_bind()).get_columns("members")]:
        op.add_column("members", sa.Column("extra", sa.JSON))


def downgrade():
    pass  # never drop member data
