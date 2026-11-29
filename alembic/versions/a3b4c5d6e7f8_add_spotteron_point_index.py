"""Spatial index on Spotteron observations.

A GiST expression index built from the existing latitude / longitude
columns, like ix_aircast_session_measurements_point. Postgres keeps it up
to date on every insert and update, so the mobile app and anything else
writing spotteron_api is unchanged. Rows with a NULL coordinate index as
NULL and simply never match a spatial filter.

The numeric columns are cast to double precision implicitly by
ST_MakePoint, both here and in app.models.spotteron.observation_point(),
so queries match the index.

Revision ID: a3b4c5d6e7f8
Revises: f7a8b9c0d1e2
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a3b4c5d6e7f8"
down_revision: str | None = "f7a8b9c0d1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # PostGIS was installed in a2b3c4d5e6f7; repeated here so this migration
    # stands on its own. Needs the RDS master user (rds_superuser) only if
    # the extension is somehow missing.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    # CONCURRENTLY keeps inserts into spotteron_api flowing while the index
    # builds, and cannot run inside the migration's transaction. IF NOT
    # EXISTS covers a database where the app's startup create_all already
    # made the index.
    with op.get_context().autocommit_block():
        # A failed CONCURRENTLY build leaves an INVALID index behind, which
        # IF NOT EXISTS would then skip. Drop it so the rerun rebuilds it.
        invalid = op.get_bind().exec_driver_sql(
            "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
            "WHERE c.relname = 'ix_spotteron_api_point' AND NOT i.indisvalid"
        ).scalar()
        if invalid:
            op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_spotteron_api_point")
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_spotteron_api_point "
            "ON spotteron_api "
            "USING GIST ((ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)))"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_spotteron_api_point")
