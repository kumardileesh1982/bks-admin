"""Baseline: the 13 tables that were created before migrations existed.

Safe on a database that already has them (checks first), and on an empty one.
"""
from alembic import op

from app.db import Base
import app.models  # noqa: F401

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

BASELINE = {"members", "member_status_events", "subscription_types", "charge_types", "charge_rates",
            "member_subscriptions", "periods", "period_lines", "payments", "allocations", "waivers",
            "waiver_approvals", "audit_log"}


def upgrade():
    tables = [t for t in Base.metadata.sorted_tables if t.name in BASELINE]
    Base.metadata.create_all(op.get_bind(), tables=tables, checkfirst=True)


def downgrade():
    pass  # never drop member data
