"""Add run invitations and canonical booking uniqueness.

Revision ID: c1d2e3f4a5b6
Revises: a9b0c1d2e3f4
Create Date: 2026-09-02
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c1d2e3f4a5b6"
down_revision: str | None = "a9b0c1d2e3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Complete canonical IDs where legacy rows contain values that directly
    # identify current records. Rows that cannot be resolved remain nullable.
    op.execute(
        """
        UPDATE run_bookings b
        SET run_id = r._id
        FROM runs r
        WHERE b.run_id IS NULL AND b.run_post_id = r._id
        """
    )
    op.execute(
        """
        UPDATE run_bookings b
        SET runner_id = u.id
        FROM user_profiles u
        WHERE b.runner_id IS NULL
          AND (
            b.runner_user_id = u.id
            OR (
              b.email_address IS NOT NULL
              AND lower(b.email_address) = lower(u.email)
            )
          )
        """
    )

    # Keep the oldest canonical booking where legacy imports contain
    # duplicates, then enforce the invariants for all future writes.
    op.execute(
        """
        DELETE FROM run_bookings duplicate
        USING run_bookings keeper
        WHERE duplicate._id > keeper._id
          AND duplicate.run_id = keeper.run_id
          AND duplicate.runner_id = keeper.runner_id
          AND duplicate.run_id IS NOT NULL
          AND duplicate.runner_id IS NOT NULL
        """
    )
    op.execute(
        """
        DELETE FROM run_bookings duplicate
        USING run_bookings keeper
        WHERE duplicate._id > keeper._id
          AND duplicate.run_id = keeper.run_id
          AND duplicate.runner_id IS NULL
          AND keeper.runner_id IS NULL
          AND duplicate.email_address IS NOT NULL
          AND lower(duplicate.email_address) = lower(keeper.email_address)
        """
    )
    op.create_index(
        "uq_run_bookings_run_runner",
        "run_bookings",
        ["run_id", "runner_id"],
        unique=True,
        postgresql_where=sa.text("run_id IS NOT NULL AND runner_id IS NOT NULL"),
    )
    op.create_index(
        "uq_run_bookings_run_guest_email",
        "run_bookings",
        ["run_id", sa.text("lower(email_address)")],
        unique=True,
        postgresql_where=sa.text(
            "run_id IS NOT NULL AND runner_id IS NULL AND email_address IS NOT NULL"
        ),
    )

    op.create_table(
        "run_invitations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("email_normalized", sa.String(length=255), nullable=False),
        sa.Column("token", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "is_revoked",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["user_profiles.id"],
            name="fk_run_invitations_created_by",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["runs._id"],
            name="fk_run_invitations_run",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token", name="uq_run_invitations_token"),
        sa.UniqueConstraint(
            "run_id",
            "email_normalized",
            name="uq_run_invitations_run_email",
        ),
    )
    op.create_index(
        "ix_run_invitations_created_by_id",
        "run_invitations",
        ["created_by_id"],
    )
    op.create_index("ix_run_invitations_run_id", "run_invitations", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_run_invitations_run_id", table_name="run_invitations")
    op.drop_index("ix_run_invitations_created_by_id", table_name="run_invitations")
    op.drop_table("run_invitations")
    op.drop_index("uq_run_bookings_run_guest_email", table_name="run_bookings")
    op.drop_index("uq_run_bookings_run_runner", table_name="run_bookings")
