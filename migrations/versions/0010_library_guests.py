"""Guest library members, guest loans and label tracking."""
import sqlalchemy as sa
from alembic import op

from app import models as m

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    m.LibraryGuest.__table__.create(op.get_bind(), checkfirst=True)
    insp = sa.inspect(op.get_bind())
    if "labelled" not in [c["name"] for c in insp.get_columns("books")]:
        op.add_column("books", sa.Column("labelled", sa.Boolean, nullable=False, server_default=sa.true()))
    if "guest_id" not in [c["name"] for c in insp.get_columns("loans")]:
        with op.batch_alter_table("loans") as t:
            t.add_column(sa.Column("guest_id", sa.Integer))
            t.create_foreign_key("fk_loans_guest", "library_guests", ["guest_id"], ["id"])
            t.alter_column("member_id", existing_type=sa.Integer, nullable=True)


def downgrade():
    pass
