"""Create aircast devices, sessions, and session measurements tables

Revision ID: d4e5f6a1b2c3
Revises: c3d4e5f6a1b2
Create Date: 2026-08-30

Mirrors the live RDS schema. No canonical FKs to hubs/runs/users yet.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4e5f6a1b2c3"
down_revision: Union[str, None] = "c3d4e5f6a1b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "aircast_devices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sensor_package_name", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.PrimaryKeyConstraint("sensor_package_name", name="aircast_devices_pkey"),
    )
    op.create_table(
        "aircast_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("start_time_local", sa.DateTime(), nullable=True),
        sa.Column("end_time_local", sa.DateTime(), nullable=True),
        sa.Column("contribute", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("last_measurement_at", sa.DateTime(), nullable=True),
        sa.Column("latitude", sa.REAL(), nullable=True),
        sa.Column("longitude", sa.REAL(), nullable=True),
        sa.Column("city", sa.String(length=255), nullable=True),
        sa.Column("type", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("url_token", sa.String(length=255), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("uuid", sa.String(length=255), nullable=True),
        sa.Column("measurements_count", sa.Integer(), nullable=True),
        sa.Column("max_latitude", sa.REAL(), nullable=True),
        sa.Column("max_longitude", sa.REAL(), nullable=True),
        sa.Column("min_latitude", sa.REAL(), nullable=True),
        sa.Column("min_longitude", sa.REAL(), nullable=True),
        sa.Column("sensor_name", sa.String(length=255), nullable=True),
        sa.Column("sensor_package_name", sa.String(length=255), nullable=True),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("start_latitude", sa.REAL(), nullable=True),
        sa.Column("start_longitude", sa.REAL(), nullable=True),
        sa.Column("pm2_5_average_value", sa.REAL(), nullable=True),
        sa.Column("pm10_average_value", sa.REAL(), nullable=True),
        sa.Column("pm1_average_value", sa.REAL(), nullable=True),
        sa.Column("rh_average_value", sa.REAL(), nullable=True),
        sa.Column("f_average_value", sa.REAL(), nullable=True),
        sa.ForeignKeyConstraint(
            ["sensor_package_name"],
            ["aircast_devices.sensor_package_name"],
            name="aircast_sessions_sensor_package_name_fkey",
        ),
        sa.PrimaryKeyConstraint("id", name="aircast_sessions_pkey"),
    )
    op.create_table(
        "aircast_session_measurements",
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("time", sa.DateTime(), nullable=False),
        sa.Column("latitude", sa.REAL(), nullable=True),
        sa.Column("longitude", sa.REAL(), nullable=True),
        sa.Column("pm2_5", sa.REAL(), nullable=True),
        sa.Column("pm10", sa.REAL(), nullable=True),
        sa.Column("pm1", sa.REAL(), nullable=True),
        sa.Column("rh", sa.REAL(), nullable=True),
        sa.Column("f", sa.REAL(), nullable=True),
        sa.Column("pm2_5_airquality", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["aircast_sessions.id"],
            name="aircast_session_measurements_session_id_fkey",
        ),
        sa.PrimaryKeyConstraint("session_id", "time", name="aircast_session_measurements_pkey"),
    )


def downgrade() -> None:
    op.drop_table("aircast_session_measurements")
    op.drop_table("aircast_sessions")
    op.drop_table("aircast_devices")
