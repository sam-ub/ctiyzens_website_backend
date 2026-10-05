"""Move project partners onto a shared partner catalog.

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f7
Create Date: 2026-10-04
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7c8d9e0f1a2"
down_revision: str | None = "a1b2c3d4e5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app's startup create_all can create this empty table before the
    # migration runs. Skip creation when that has already happened.
    if not sa.inspect(op.get_bind()).has_table("partners"):
        op.create_table(
            "partners",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("website_url", sa.Text(), nullable=True),
            sa.Column("logo_url", sa.Text(), nullable=True),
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
        )
    op.add_column("project_partners", sa.Column("partner_id", sa.Integer(), nullable=True))

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, name, website_url, logo_url FROM project_partners ORDER BY id"
        )
    ).fetchall()
    for row in rows:
        partner_id = connection.execute(
            sa.text(
                """
                INSERT INTO partners (name, website_url, logo_url)
                VALUES (:name, :website_url, :logo_url)
                RETURNING id
                """
            ),
            {
                "name": row.name,
                "website_url": row.website_url,
                "logo_url": row.logo_url,
            },
        ).scalar_one()
        connection.execute(
            sa.text(
                "UPDATE project_partners SET partner_id = :partner_id WHERE id = :id"
            ),
            {"partner_id": partner_id, "id": row.id},
        )

    op.alter_column("project_partners", "partner_id", nullable=False)
    op.create_foreign_key(
        "fk_project_partners_partner_id",
        "project_partners",
        "partners",
        ["partner_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_project_partners_project_partner",
        "project_partners",
        ["project_id", "partner_id"],
    )
    op.drop_column("project_partners", "logo_url")
    op.drop_column("project_partners", "website_url")
    op.drop_column("project_partners", "role")
    op.drop_column("project_partners", "name")


def downgrade() -> None:
    op.add_column(
        "project_partners",
        sa.Column("name", sa.String(length=255), nullable=True),
    )
    op.add_column("project_partners", sa.Column("role", sa.String(length=255), nullable=True))
    op.add_column("project_partners", sa.Column("website_url", sa.Text(), nullable=True))
    op.add_column("project_partners", sa.Column("logo_url", sa.Text(), nullable=True))
    op.execute(
        """
        UPDATE project_partners AS link
        SET name = partner.name,
            website_url = partner.website_url,
            logo_url = partner.logo_url
        FROM partners AS partner
        WHERE link.partner_id = partner.id
        """
    )
    op.alter_column("project_partners", "name", nullable=False)
    op.drop_constraint(
        "uq_project_partners_project_partner",
        "project_partners",
        type_="unique",
    )
    op.drop_constraint(
        "fk_project_partners_partner_id",
        "project_partners",
        type_="foreignkey",
    )
    op.drop_column("project_partners", "partner_id")
    op.drop_table("partners")
