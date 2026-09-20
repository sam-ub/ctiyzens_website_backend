"""Add Airbeam device condition and fault reports.

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f4a5b6c7d8e9"
down_revision: str | None = "e3f4a5b6c7d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "aircast_devices",
        sa.Column(
            "device_condition",
            sa.String(length=20),
            nullable=False,
            server_default="working",
        ),
    )
    op.create_check_constraint(
        "ck_aircast_devices_condition",
        "aircast_devices",
        "device_condition IN ('working', 'faulty', 'retired')",
    )
    op.create_table(
        "aircast_device_reports",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_sensor_package_name", sa.String(length=255), nullable=False),
        sa.Column("reporter_id", sa.Integer(), nullable=False),
        sa.Column("issue_details", sa.Text(), nullable=False),
        sa.Column("picture_url", sa.String(length=2048), nullable=True),
        sa.Column(
            "status", sa.String(length=20), server_default="open", nullable=False
        ),
        sa.Column(
            "resolution_notes",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "reported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved')",
            name="ck_aircast_device_reports_status",
        ),
        sa.ForeignKeyConstraint(
            ["device_sensor_package_name"],
            ["aircast_devices.sensor_package_name"],
            name="aircast_device_reports_device_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_id"],
            ["user_profiles.id"],
            name="aircast_device_reports_reporter_fkey",
        ),
        sa.PrimaryKeyConstraint("id", name="aircast_device_reports_pkey"),
    )
    op.create_index(
        "ix_aircast_device_reports_device",
        "aircast_device_reports",
        ["device_sensor_package_name"],
    )
    op.create_index(
        "ix_aircast_device_reports_reporter",
        "aircast_device_reports",
        ["reporter_id"],
    )
    op.create_index(
        "ix_aircast_device_reports_status",
        "aircast_device_reports",
        ["status"],
    )


def downgrade() -> None:
    op.drop_table("aircast_device_reports")
    op.drop_constraint(
        "ck_aircast_devices_condition",
        "aircast_devices",
        type_="check",
    )
    op.drop_column("aircast_devices", "device_condition")
