"""Summaries of stored heat points. Coordinate matching stays in the browser."""

from __future__ import annotations

from collections import defaultdict
from typing import Protocol

from app.modules.runs.schemas import HeatFacts, HeatSensorFacts


class HeatSample(Protocol):
    sensor_package_name: str
    temperature: float
    humidity: float


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 1)


def summarise_heat(rows: list[HeatSample]) -> HeatFacts:
    if not rows:
        return HeatFacts()

    grouped: dict[str, list[HeatSample]] = defaultdict(list)
    for row in rows:
        grouped[row.sensor_package_name].append(row)

    sensors = []
    for name in sorted(grouped):
        group = grouped[name]
        temperatures = [row.temperature for row in group]
        humidities = [row.humidity for row in group]
        sensors.append(
            HeatSensorFacts(
                sensor_package_name=name,
                readings_count=len(group),
                mean_temperature=_mean(temperatures),
                min_temperature=round(min(temperatures), 1),
                max_temperature=round(max(temperatures), 1),
                mean_humidity=_mean(humidities),
                min_humidity=round(min(humidities), 1),
                max_humidity=round(max(humidities), 1),
            )
        )

    temperatures = [row.temperature for row in rows]
    humidities = [row.humidity for row in rows]
    return HeatFacts(
        readings_count=len(rows),
        sensor_count=len(sensors),
        sensors=sensors,
        mean_temperature=_mean(temperatures),
        min_temperature=round(min(temperatures), 1),
        max_temperature=round(max(temperatures), 1),
        mean_humidity=_mean(humidities),
        min_humidity=round(min(humidities), 1),
        max_humidity=round(max(humidities), 1),
        has_data=True,
    )
