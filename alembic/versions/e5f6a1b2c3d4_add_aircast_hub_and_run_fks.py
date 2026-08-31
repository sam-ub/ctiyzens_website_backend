"""Add aircast hub_id and run_id FKs and backfill

Revision ID: e5f6a1b2c3d4
Revises: d4e5f6a1b2c3
Create Date: 2026-08-30

devices.hub_id from city -> hubs.hub_city.
sessions.run_id from start_time_local::date + city -> runs.date + city.
Unmatched rows stay NULL.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.db.fk_backfill import AIRCAST_STATEMENTS

revision: str = "e5f6a1b2c3d4"
down_revision: Union[str, None] = "d4e5f6a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("aircast_devices", sa.Column("hub_id", sa.Integer(), nullable=True))
    op.add_column("aircast_sessions", sa.Column("run_id", sa.Integer(), nullable=True))

    for stmt in AIRCAST_STATEMENTS:
        op.execute(stmt)

    op.create_foreign_key(
        "fk_aircast_devices_hub_id_hubs",
        "aircast_devices",
        "hubs",
        ["hub_id"],
        ["_id"],
    )
    op.create_foreign_key(
        "fk_aircast_sessions_run_id_runs",
        "aircast_sessions",
        "runs",
        ["run_id"],
        ["_id"],
    )
    op.create_index("ix_aircast_devices_hub_id", "aircast_devices", ["hub_id"])
    op.create_index("ix_aircast_sessions_run_id", "aircast_sessions", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_aircast_sessions_run_id", table_name="aircast_sessions")
    op.drop_index("ix_aircast_devices_hub_id", table_name="aircast_devices")
    op.drop_constraint("fk_aircast_sessions_run_id_runs", "aircast_sessions", type_="foreignkey")
    op.drop_constraint("fk_aircast_devices_hub_id_hubs", "aircast_devices", type_="foreignkey")
    op.drop_column("aircast_sessions", "run_id")
    op.drop_column("aircast_devices", "hub_id")
