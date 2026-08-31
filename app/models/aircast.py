"""
AirCast / AirBeam ORM models — map to the existing `aircast_devices`,
`aircast_sessions`, and `aircast_session_measurements` tables in the `ub`
database.

Columns reflected from the live RDS schema. Canonical FKs sit alongside
the original city strings: devices.hub_id -> hubs, sessions.run_id -> runs.
sessions.user_id is still the AirCast integer, not user_profiles.id.
"""
from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, PrimaryKeyConstraint, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import REAL

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.hub import Hub
    from app.models.run import Run


class AircastDevice(Base):
    __tablename__ = "aircast_devices"
    __table_args__ = (
        PrimaryKeyConstraint("sensor_package_name", name="aircast_devices_pkey"),
    )

    id: Mapped[int] = mapped_column(Integer, nullable=False)
    sensor_package_name: Mapped[str] = mapped_column(String(255), primary_key=True)
    city: Mapped[Optional[str]] = mapped_column(String(255))
    hub_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("hubs._id"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime, server_default=text("CURRENT_TIMESTAMP")
    )

    sessions: Mapped[list[AircastSession]] = relationship(
        back_populates="device",
        foreign_keys="AircastSession.sensor_package_name",
    )
    hub: Mapped[Optional[Hub]] = relationship(
        back_populates="aircast_devices",
        foreign_keys=[hub_id],
    )


class AircastSession(Base):
    __tablename__ = "aircast_sessions"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="aircast_sessions_pkey"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[Optional[str]] = mapped_column(String(255))
    start_time_local: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    end_time_local: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    contribute: Mapped[Optional[bool]] = mapped_column(Boolean)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    last_measurement_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    latitude: Mapped[Optional[float]] = mapped_column(REAL)
    longitude: Mapped[Optional[float]] = mapped_column(REAL)
    city: Mapped[Optional[str]] = mapped_column(String(255))
    type: Mapped[Optional[str]] = mapped_column(String(255))
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    url_token: Mapped[Optional[str]] = mapped_column(String(255))
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    uuid: Mapped[Optional[str]] = mapped_column(String(255))
    measurements_count: Mapped[Optional[int]] = mapped_column(Integer)
    max_latitude: Mapped[Optional[float]] = mapped_column(REAL)
    max_longitude: Mapped[Optional[float]] = mapped_column(REAL)
    min_latitude: Mapped[Optional[float]] = mapped_column(REAL)
    min_longitude: Mapped[Optional[float]] = mapped_column(REAL)
    sensor_name: Mapped[Optional[str]] = mapped_column(String(255))
    sensor_package_name: Mapped[Optional[str]] = mapped_column(
        String(255),
        ForeignKey("aircast_devices.sensor_package_name", name="aircast_sessions_sensor_package_name_fkey"),
    )
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    run_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("runs._id"),
        nullable=True,
        index=True,
    )
    start_latitude: Mapped[Optional[float]] = mapped_column(REAL)
    start_longitude: Mapped[Optional[float]] = mapped_column(REAL)
    pm2_5_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    pm10_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    pm1_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    rh_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    f_average_value: Mapped[Optional[float]] = mapped_column(REAL)

    device: Mapped[Optional[AircastDevice]] = relationship(
        back_populates="sessions",
        foreign_keys=[sensor_package_name],
    )
    run: Mapped[Optional[Run]] = relationship(
        back_populates="aircast_sessions",
        foreign_keys=[run_id],
    )
    measurements: Mapped[list[AircastSessionMeasurement]] = relationship(
        back_populates="session",
    )


class AircastSessionMeasurement(Base):
    __tablename__ = "aircast_session_measurements"
    __table_args__ = (
        PrimaryKeyConstraint("session_id", "time", name="aircast_session_measurements_pkey"),
    )

    session_id: Mapped[int] = mapped_column(
        ForeignKey("aircast_sessions.id", name="aircast_session_measurements_session_id_fkey"),
        primary_key=True,
    )
    time: Mapped[datetime.datetime] = mapped_column(DateTime, primary_key=True)
    latitude: Mapped[Optional[float]] = mapped_column(REAL)
    longitude: Mapped[Optional[float]] = mapped_column(REAL)
    pm2_5: Mapped[Optional[float]] = mapped_column(REAL)
    pm10: Mapped[Optional[float]] = mapped_column(REAL)
    pm1: Mapped[Optional[float]] = mapped_column(REAL)
    rh: Mapped[Optional[float]] = mapped_column(REAL)
    f: Mapped[Optional[float]] = mapped_column(REAL)
    pm2_5_airquality: Mapped[Optional[str]] = mapped_column(String(255))

    session: Mapped[AircastSession] = relationship(back_populates="measurements")
