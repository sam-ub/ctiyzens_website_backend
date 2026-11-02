"""
Place ORM model — a cache of place shapes the data agent has looked up.

The table starts empty. When a user names a place ("Ikeja", "near Unilag"),
the lookup checks `search_names` first and only asks OpenStreetMap
(Nominatim) on a miss, then saves the result here. Failed lookups are not
stored, so an unknown name is asked about again next time.

`geometry` is the shape exactly as OSM returned it (an outline or a point).
`search_area` is always an outline: the OSM outline itself, or a circle of
`radius_m` around a point. Readings are always searched with `search_area`,
so every place goes through the same spatial index.

Lookups by name use `search_names @> ARRAY[:name]` — the GIN index serves
`@>`, not `= ANY(...)`.
"""
from __future__ import annotations

import datetime
from enum import StrEnum
from typing import Optional

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin


class PlaceSource(StrEnum):
    OSM = "osm"
    # Drawn or corrected by staff. No OSM ids.
    MANUAL = "manual"


class Place(TimestampMixin, Base):
    __tablename__ = "places"
    __table_args__ = (
        # Nominatim's own place_id changes when they reload data; the OSM
        # type + id pair is the stable identity. Manual places leave both
        # null, which a unique constraint allows any number of times.
        UniqueConstraint("osm_type", "osm_id", name="uq_places_osm"),
        CheckConstraint(
            "ST_GeometryType(search_area) IN ('ST_Polygon', 'ST_MultiPolygon')",
            name="search_area_is_area",
        ),
        Index("ix_places_search_names", "search_names", postgresql_using="gin"),
        Index("ix_places_search_area", "search_area", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    # Every cleaned-up search (lowercase, no accents) that found this place.
    search_names: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        nullable=False,
        server_default=text("'{}'"),
    )

    osm_type: Mapped[Optional[str]] = mapped_column(String(16))
    # Node ids are past the 32-bit range.
    osm_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    # Nominatim's class:type, e.g. "boundary:administrative", "place:suburb".
    kind: Mapped[Optional[str]] = mapped_column(String(100))
    admin_level: Mapped[Optional[int]] = mapped_column(SmallInteger)
    # Nominatim's ranking, to list the likeliest place first when one name
    # matches several.
    importance: Mapped[Optional[float]] = mapped_column(Float)

    country_code: Mapped[Optional[str]] = mapped_column(String(2))
    hub_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("hubs._id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # spatial_index=False: the one index that matters is declared above with
    # a fixed name; geoalchemy2 would otherwise add its own on every column.
    # Deferred: an outline can be thousands of points, and listing places
    # never needs it.
    geometry: Mapped[WKBElement] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
        nullable=False,
        deferred=True,
    )
    search_area: Mapped[WKBElement] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
        nullable=False,
        deferred=True,
    )
    # Only for point places: the circle used for search_area.
    radius_m: Mapped[Optional[int]] = mapped_column(Integer)

    source: Mapped[PlaceSource] = mapped_column(
        Enum(
            PlaceSource,
            values_callable=lambda cls: [member.value for member in cls],
            native_enum=False,
            length=20,
            name="place_source",
        ),
        nullable=False,
        server_default=PlaceSource.OSM.value,
    )
    # When the shape came from OSM. Null for manual places.
    fetched_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True)
    )
