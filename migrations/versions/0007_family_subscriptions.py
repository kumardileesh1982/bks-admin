"""Subscriptions for spouse and children: one per member, type and person."""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

NAMES = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def upgrade():
    insp = sa.inspect(op.get_bind())
    if "person" in [c["name"] for c in insp.get_columns("member_subscriptions")]:
        return
    old = next((u for u in insp.get_unique_constraints("member_subscriptions")
                if u["column_names"] == ["member_id", "type_id"]), None)
    with op.batch_alter_table("member_subscriptions", naming_convention=NAMES) as t:
        t.add_column(sa.Column("person", sa.String(200), nullable=False, server_default=""))
        if old:
            t.drop_constraint(old["name"] or "uq_member_subscriptions_member_id", type_="unique")
        t.create_unique_constraint("uq_subscription_person", ["member_id", "type_id", "person"])


def downgrade():
    pass
