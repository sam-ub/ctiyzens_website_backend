"""Add canonical FK columns and backfill from leftover WordPress fields

Revision ID: b2c3d4e5f6a1
Revises: a1b2c3d4e5f6
Create Date: 2026-08-29

Adds nullable integer FKs, backfills them, then constrains.
user_profiles.hub_id is filled from user_location_city -> hubs.hub_city,
with unmatched rows falling back to the hub whose hub_city is 'None'.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.db.fk_backfill import STATEMENTS

revision: str = "b2c3d4e5f6a1"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("hubs", sa.Column("coordinator_id", sa.Integer(), nullable=True))
    op.add_column("user_profiles", sa.Column("hub_id", sa.Integer(), nullable=True))
    op.add_column("runs", sa.Column("hub_ref_id", sa.Integer(), nullable=True))
    op.add_column("run_bookings", sa.Column("run_id", sa.Integer(), nullable=True))
    op.add_column("run_bookings", sa.Column("runner_id", sa.Integer(), nullable=True))

    for stmt in STATEMENTS:
        op.execute(stmt)

    op.create_foreign_key(
        "fk_hubs_coordinator_id_user_profiles",
        "hubs",
        "user_profiles",
        ["coordinator_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_user_profiles_hub_id_hubs",
        "user_profiles",
        "hubs",
        ["hub_id"],
        ["_id"],
    )
    op.create_foreign_key(
        "fk_runs_hub_ref_id_hubs",
        "runs",
        "hubs",
        ["hub_ref_id"],
        ["_id"],
    )
    op.create_foreign_key(
        "fk_run_bookings_run_id_runs",
        "run_bookings",
        "runs",
        ["run_id"],
        ["_id"],
    )
    op.create_foreign_key(
        "fk_run_bookings_runner_id_user_profiles",
        "run_bookings",
        "user_profiles",
        ["runner_id"],
        ["id"],
    )

    op.create_index("ix_hubs_coordinator_id", "hubs", ["coordinator_id"])
    op.create_index("ix_user_profiles_hub_id", "user_profiles", ["hub_id"])
    op.create_index("ix_runs_hub_ref_id", "runs", ["hub_ref_id"])
    op.create_index("ix_run_bookings_run_id", "run_bookings", ["run_id"])
    op.create_index("ix_run_bookings_runner_id", "run_bookings", ["runner_id"])


def downgrade() -> None:
    op.drop_index("ix_run_bookings_runner_id", table_name="run_bookings")
    op.drop_index("ix_run_bookings_run_id", table_name="run_bookings")
    op.drop_index("ix_runs_hub_ref_id", table_name="runs")
    op.drop_index("ix_user_profiles_hub_id", table_name="user_profiles")
    op.drop_index("ix_hubs_coordinator_id", table_name="hubs")

    op.drop_constraint("fk_run_bookings_runner_id_user_profiles", "run_bookings", type_="foreignkey")
    op.drop_constraint("fk_run_bookings_run_id_runs", "run_bookings", type_="foreignkey")
    op.drop_constraint("fk_runs_hub_ref_id_hubs", "runs", type_="foreignkey")
    op.drop_constraint("fk_user_profiles_hub_id_hubs", "user_profiles", type_="foreignkey")
    op.drop_constraint("fk_hubs_coordinator_id_user_profiles", "hubs", type_="foreignkey")

    op.drop_column("run_bookings", "runner_id")
    op.drop_column("run_bookings", "run_id")
    op.drop_column("runs", "hub_ref_id")
    op.drop_column("user_profiles", "hub_id")
    op.drop_column("hubs", "coordinator_id")
