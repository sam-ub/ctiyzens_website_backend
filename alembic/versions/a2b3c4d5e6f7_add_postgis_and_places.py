"""PostGIS, a spatial index on AirBeam readings, and the places cache.

The extension and the readings index were first created by hand on RDS;
both use IF NOT EXISTS, so this is a no-op there and creates them anywhere
else.

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-11-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a2b3c4d5e6f7"
down_revision: str | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Needs the RDS master user (rds_superuser).
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    # The app's startup create_all may already have made the table.
    if not sa.inspect(op.get_bind()).has_table("places"):
        op.create_table(
            "places",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("display_name", sa.Text(), nullable=False),
            sa.Column(
                "search_names",
                postgresql.ARRAY(sa.Text()),
                server_default=sa.text("'{}'"),
                nullable=False,
            ),
            sa.Column("osm_type", sa.String(length=16), nullable=True),
            sa.Column("osm_id", sa.BigInteger(), nullable=True),
            sa.Column("kind", sa.String(length=100), nullable=True),
            sa.Column("admin_level", sa.SmallInteger(), nullable=True),
            sa.Column("importance", sa.Float(), nullable=True),
            sa.Column("country_code", sa.String(length=2), nullable=True),
            sa.Column("hub_id", sa.Integer(), nullable=True),
            sa.Column(
                "geometry",
                Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
                nullable=False,
            ),
            sa.Column(
                "search_area",
                Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
                nullable=False,
            ),
            sa.Column("radius_m", sa.Integer(), nullable=True),
            sa.Column(
                "source",
                sa.Enum(
                    "osm",
                    "manual",
                    name="place_source",
                    native_enum=False,
                    length=20,
                ),
                server_default="osm",
                nullable=False,
            ),
            sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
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
                "ST_GeometryType(search_area) IN ('ST_Polygon', 'ST_MultiPolygon')",
                name="ck_places_search_area_is_area",
            ),
            sa.ForeignKeyConstraint(
                ["hub_id"],
                ["hubs._id"],
                name="fk_places_hub_id_hubs",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_places"),
            sa.UniqueConstraint("osm_type", "osm_id", name="uq_places_osm"),
        )
        op.create_index("ix_places_hub_id", "places", ["hub_id"])
        op.create_index(
            "ix_places_search_names",
            "places",
            ["search_names"],
            postgresql_using="gin",
        )
        op.create_index(
            "ix_places_search_area",
            "places",
            ["search_area"],
            postgresql_using="gist",
        )

    # CONCURRENTLY keeps the AirCast sync's inserts flowing while the index
    # builds, and cannot run inside the migration's transaction.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "ix_aircast_session_measurements_point "
            "ON aircast_session_measurements "
            "USING GIST ((ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)))"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "DROP INDEX CONCURRENTLY IF EXISTS ix_aircast_session_measurements_point"
        )
    op.drop_table("places")
    # The postgis extension is left installed: dropping it would take any
    # spatial objects created outside this migration with it.
