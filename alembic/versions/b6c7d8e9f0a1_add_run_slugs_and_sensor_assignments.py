"""Add public run slugs and planned sensor assignments.

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
Create Date: 2026-09-20
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b6c7d8e9f0a1"
down_revision: str | None = "a5b6c7d8e9f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column(
            "public_slug",
            sa.String(length=255),
            server_default=sa.text("'run-' || substr(md5(random()::text), 1, 12)"),
            nullable=True,
        ),
    )
    # Existing WordPress imports may share names. Appending the primary key
    # makes the one-time backfill deterministic and unique; newly created runs
    # use the clean name (and only gain a numeric suffix on collision).
    op.execute(
        """
        UPDATE runs
        SET public_slug =
            COALESCE(
                NULLIF(
                    TRIM(BOTH '-' FROM REGEXP_REPLACE(
                        LOWER(COALESCE(run_name, 'run')),
                        '[^a-z0-9]+',
                        '-',
                        'g'
                    )),
                    ''
                ),
                'run'
            ) || '-' || _id::text
        """
    )
    op.alter_column("runs", "public_slug", nullable=False)
    op.create_index(
        "ix_runs_public_slug",
        "runs",
        ["public_slug"],
        unique=True,
    )

    op.create_table(
        "run_sensor_assignments",
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("sensor_package_name", sa.String(length=255), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["runs._id"],
            ondelete="CASCADE",
            name="fk_run_sensor_assignments_run",
        ),
        sa.ForeignKeyConstraint(
            ["sensor_package_name"],
            ["aircast_devices.sensor_package_name"],
            name="fk_run_sensor_assignments_device",
        ),
        sa.PrimaryKeyConstraint(
            "run_id",
            "sensor_package_name",
            name="pk_run_sensor_assignments",
        ),
    )
    op.create_index(
        "ix_run_sensor_assignments_run_id",
        "run_sensor_assignments",
        ["run_id"],
    )
    op.create_index(
        "ix_run_sensor_assignments_sensor",
        "run_sensor_assignments",
        ["sensor_package_name"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_run_sensor_assignments_sensor",
        table_name="run_sensor_assignments",
    )
    op.drop_index(
        "ix_run_sensor_assignments_run_id",
        table_name="run_sensor_assignments",
    )
    op.drop_table("run_sensor_assignments")
    op.drop_index("ix_runs_public_slug", table_name="runs")
    op.drop_column("runs", "public_slug")
