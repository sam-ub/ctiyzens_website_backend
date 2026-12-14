"""Spell the Hotsteppers brand with a lower-case "s" in stored project text.

Projects are written through the staff dashboard, and the live project was
saved as "HotSteppers". This rewrites that spelling in every text field the
public project pages show: the project's name, description and objectives,
its stages, and its stage photo captions. Nothing else changes.

There is no downgrade: the old spelling was a typo.

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b4c5d6e7f8a9"
down_revision: str | None = "a3b4c5d6e7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WRONG = "HotSteppers"
RIGHT = "Hotsteppers"

TEXT_COLUMNS = (
    ("projects", "name"),
    ("projects", "description"),
    ("project_stages", "name"),
    ("project_stages", "description"),
    ("project_stage_pictures", "alt_text"),
    ("project_stage_pictures", "caption"),
)


def upgrade() -> None:
    for table, column in TEXT_COLUMNS:
        op.execute(
            f"UPDATE {table} SET {column} = replace({column}, '{WRONG}', '{RIGHT}') "
            f"WHERE {column} LIKE '%{WRONG}%'"
        )
    # objectives is a JSON list of strings.
    op.execute(
        f"UPDATE projects SET objectives = replace(objectives::text, '{WRONG}', '{RIGHT}')::jsonb "
        f"WHERE objectives::text LIKE '%{WRONG}%'"
    )


def downgrade() -> None:
    pass
