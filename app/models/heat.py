"""Heat-sensor points paired with an AirBeam on a run.

Coordinates are filled in the browser from that AirBeam's readings, then
stored here. A new upload replaces the rows for the same run and AirBeam.
"""

from __future__ import annotations

import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class HeatReading(Base):
    __tablename__ = "heat_data"
    __table_args__ = (
        Index("ix_heat_data_run_sensor", "run_id", "sensor_package_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs._id", ondelete="CASCADE"),
        nullable=False,
    )
    sensor_package_name: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    temperature: Mapped[float] = mapped_column(Float, nullable=False)
    humidity: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
