"""Periods start the day after the paid-till date. Moves saved dates on by one day."""
import calendar
from datetime import date, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

subs = sa.table("member_subscriptions", sa.column("id", sa.Integer), sa.column("anchor_day", sa.Integer),
                sa.column("next_start", sa.Date))
periods = sa.table("periods", sa.column("id", sa.Integer), sa.column("subscription_id", sa.Integer),
                   sa.column("start_date", sa.Date), sa.column("end_date", sa.Date))


def _next_month(d, anchor):
    year, month = d.year + d.month // 12, d.month % 12 + 1
    return date(year, month, min(anchor, calendar.monthrange(year, month)[1]))


def upgrade():
    db = op.get_bind()
    for sub in db.execute(sa.select(subs)).all():
        rows = db.execute(sa.select(periods).where(periods.c.subscription_id == sub.id)
                          .order_by(periods.c.start_date)).all()
        cursor = (rows[0].start_date if rows else sub.next_start) + timedelta(days=1)
        anchor = cursor.day
        for p in rows:
            nxt = _next_month(cursor, anchor)
            db.execute(periods.update().where(periods.c.id == p.id)
                       .values(start_date=cursor, end_date=nxt - timedelta(days=1)))
            cursor = nxt
        db.execute(subs.update().where(subs.c.id == sub.id).values(next_start=cursor, anchor_day=anchor))


def downgrade():
    pass
