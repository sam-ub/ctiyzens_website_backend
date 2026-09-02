"""Add projects and link project activations to runs

Revision ID: f6a1b2c3d4e5
Revises: e5f6a1b2c3d4
Create Date: 2026-08-31
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f6a1b2c3d4e5"
down_revision: str | None = "e5f6a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default="draft", nullable=False
        ),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'upcoming', 'live', 'completed', 'cancelled')",
            name="ck_projects_status",
        ),
        sa.CheckConstraint("end_date >= start_date", name="ck_projects_period"),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["user_profiles.id"],
            name="fk_projects_created_by_id_user_profiles",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
    )
    op.create_index("ix_projects_status", "projects", ["status"])
    op.create_index("ix_projects_created_by_id", "projects", ["created_by_id"])

    op.create_table(
        "project_hubs",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("hub_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_project_hubs_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["hub_id"],
            ["hubs._id"],
            name="fk_project_hubs_hub_id_hubs",
        ),
        sa.PrimaryKeyConstraint("project_id", "hub_id", name="pk_project_hubs"),
    )
    op.create_index("ix_project_hubs_hub_id", "project_hubs", ["hub_id"])

    op.create_table(
        "project_stages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default="upcoming", nullable=False
        ),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.CheckConstraint(
            "status IN ('upcoming', 'live', 'completed')",
            name="ck_project_stages_status",
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="ck_project_stages_period",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_project_stages_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_project_stages"),
        sa.UniqueConstraint(
            "project_id",
            "position",
            name="uq_project_stages_project_position",
        ),
    )
    op.create_index("ix_project_stages_project_id", "project_stages", ["project_id"])

    op.create_table(
        "project_stage_pictures",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("stage_id", sa.Integer(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("alt_text", sa.String(length=255), nullable=True),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["stage_id"],
            ["project_stages.id"],
            name="fk_project_stage_pictures_stage_id_project_stages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_project_stage_pictures"),
        sa.UniqueConstraint(
            "stage_id",
            "position",
            name="uq_project_stage_pictures_stage_position",
        ),
    )
    op.create_index(
        "ix_project_stage_pictures_stage_id",
        "project_stage_pictures",
        ["stage_id"],
    )

    op.create_table(
        "project_partners",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=255), nullable=True),
        sa.Column("website_url", sa.Text(), nullable=True),
        sa.Column("logo_url", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_project_partners_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_project_partners"),
    )
    op.create_index(
        "ix_project_partners_project_id", "project_partners", ["project_id"]
    )

    op.add_column("runs", sa.Column("project_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_runs_project_id_projects",
        "runs",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_runs_project_id", "runs", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_runs_project_id", table_name="runs")
    op.drop_constraint("fk_runs_project_id_projects", "runs", type_="foreignkey")
    op.drop_column("runs", "project_id")
    op.drop_index("ix_project_partners_project_id", table_name="project_partners")
    op.drop_table("project_partners")
    op.drop_index(
        "ix_project_stage_pictures_stage_id",
        table_name="project_stage_pictures",
    )
    op.drop_table("project_stage_pictures")
    op.drop_index("ix_project_stages_project_id", table_name="project_stages")
    op.drop_table("project_stages")
    op.drop_index("ix_project_hubs_hub_id", table_name="project_hubs")
    op.drop_table("project_hubs")
    op.drop_index("ix_projects_created_by_id", table_name="projects")
    op.drop_index("ix_projects_status", table_name="projects")
    op.drop_table("projects")
