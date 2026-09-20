"""Give run_bookings._id a sequence so app inserts can omit it.

WordPress assigned booking ids. The reflected schema therefore created
run_bookings._id as INTEGER NOT NULL with autoincrement=False, which
breaks POST /runs, join, add-participants, and invitation accept in
production.

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-09-03
"""
from collections.abc import Sequence

from alembic import op

revision: str = "e3f4a5b6c7d8"
down_revision: str | None = "d2e3f4a5b6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE SEQUENCE IF NOT EXISTS run_bookings__id_seq "
        "OWNED BY run_bookings._id"
    )
    op.execute(
        "SELECT setval("
        "'run_bookings__id_seq', "
        "COALESCE((SELECT MAX(_id) FROM run_bookings), 0) + 1, "
        "false"
        ")"
    )
    op.execute(
        "ALTER TABLE run_bookings "
        "ALTER COLUMN _id SET DEFAULT nextval('run_bookings__id_seq')"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE run_bookings ALTER COLUMN _id DROP DEFAULT")
    op.execute("DROP SEQUENCE IF EXISTS run_bookings__id_seq")
