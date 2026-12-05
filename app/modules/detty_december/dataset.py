"""
The Detty December dataset, loaded once and kept in memory.

The files in ./data were written by scripts/detty_december/prepare.py from the
programme's source files and are never changed at run time:

- lst.npz        land surface temperature (LST), 2000-2025, on its original
                 30 m grid (EPSG:26331), int16 hundredths of a degree.
- avgtemp.npz    average air temperature, 2000-2025, original 0.005° grid.
- air_quality.json, lgas.geojson, places.json.

Areas are compared with the grids the other way round from a map: a shape is
moved onto the grid's own coordinates and the cells whose centres fall inside
it are read. The temperature values themselves are never resampled.
"""

from __future__ import annotations

import json
import logging
import math
import statistics
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent / "data"
YEARS: tuple[int, ...] = (2000, 2005, 2010, 2015, 2020, 2025)
#: Metric CRS for areas and distances (the LST grid's own).
METRIC_CRS = "EPSG:26331"
#: A site whose mean PM2.5 is this many times the median site's is flagged as
#: unusually high. The readings are still shown exactly as delivered.
UNUSUAL_FACTOR = 3.0


def reproject_geometry(transformer: Transformer, geometry: BaseGeometry) -> BaseGeometry:
    """`geometry` moved through a pyproj transformer (always_xy)."""

    def move(coords: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geometry, move)


@dataclass(frozen=True)
class Grid:
    """One layer: a stack of yearly rasters on one grid."""

    key: str
    years: tuple[int, ...]
    data: np.ndarray  # (years, rows, cols)
    transform: tuple[float, float, float, float, float, float]  # a, b, c, d, e, f
    crs: str
    scale: float  # stored value / scale = °C
    nodata: float | None  # in stored units; None means NaN

    @property
    def shape(self) -> tuple[int, int]:
        return self.data.shape[1], self.data.shape[2]

    @property
    def cell_size(self) -> float:
        return abs(self.transform[0])

    def valid(self, values: np.ndarray) -> np.ndarray:
        if self.nodata is None:
            return np.isfinite(values)
        return values != self.nodata

    def celsius(self, values: np.ndarray) -> np.ndarray:
        return values.astype(np.float64) / self.scale

    def cell_of(self, x: float, y: float) -> tuple[int, int]:
        a, _, c, _, e, f = self.transform
        return int(np.floor((y - f) / e)), int(np.floor((x - c) / a))

    def centre_of(self, row: int, col: int) -> tuple[float, float]:
        a, _, c, _, e, f = self.transform
        return c + a * (col + 0.5), f + e * (row + 0.5)

    @cached_property
    def to_grid(self) -> Transformer:
        return Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    @cached_property
    def from_grid(self) -> Transformer:
        return Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)

    @cached_property
    def lagos(self) -> list[dict[str, Any]]:
        """Per year, across the whole layer: mean / min / max and the sorted
        values used to say what share of Lagos is cooler than an area."""
        out = []
        for index in range(len(self.years)):
            band = self.data[index]
            raw = band[self.valid(band)]
            values = self.celsius(raw)
            out.append(
                {
                    "mean": float(values.mean()),
                    "min": float(values.min()),
                    "max": float(values.max()),
                    # Kept in the stored units (int16 for LST): the same order
                    # as °C at a quarter of the memory of float64.
                    "sorted": np.sort(raw),
                }
            )
        return out

    def values_at(self, lon: float, lat: float) -> list[float | None]:
        """Per year, the °C of the one cell under a WGS84 point (None off the
        grid or where the cell has no value). Nothing is interpolated."""
        x, y = self.to_grid.transform(lon, lat)
        row, col = self.cell_of(x, y)
        rows, cols = self.shape
        if not (0 <= row < rows and 0 <= col < cols):
            return [None] * len(self.years)
        cell = self.data[:, row, col]
        valid = self.valid(cell)
        return [float(self.celsius(v)) if ok else None for v, ok in zip(cell, valid, strict=True)]

    def share_below(self, year_index: int, value: float) -> float:
        """Share (0-1) of the layer's cells with a lower value than `value`."""
        ordered = self.lagos[year_index]["sorted"]
        stored = value * self.scale
        # Whole stored numbers below `stored` are exactly those below its ceiling.
        key = math.ceil(stored) if np.issubdtype(ordered.dtype, np.integer) else ordered.dtype.type(stored)
        return float(np.searchsorted(ordered, key, side="left") / len(ordered))


@dataclass(frozen=True)
class CellSet:
    """The cells of one grid whose centres fall inside an area."""

    row0: int
    col0: int
    mask: np.ndarray  # bool (rows, cols) window starting at (row0, col0)
    fallback: bool  # True: no centre fell inside; the area's centre cell is used

    @property
    def count(self) -> int:
        return int(self.mask.sum())


def cells_inside(grid: Grid, area_wgs84: BaseGeometry) -> CellSet | None:
    """Cells of `grid` inside the area (WGS84). None when it misses the grid."""
    area = reproject_geometry(grid.to_grid, area_wgs84)
    rows, cols = grid.shape
    minx, miny, maxx, maxy = area.bounds
    a, _, c, _, e, f = grid.transform
    col0 = max(0, int(np.floor((minx - c) / a)))
    col1 = min(cols, int(np.ceil((maxx - c) / a)) + 1)
    row0 = max(0, int(np.floor((maxy - f) / e)))
    row1 = min(rows, int(np.ceil((miny - f) / e)) + 1)
    if col0 < col1 and row0 < row1:
        xs = c + a * (np.arange(col0, col1) + 0.5)
        ys = f + e * (np.arange(row0, row1) + 0.5)
        shapely.prepare(area)
        mask = shapely.contains_xy(area, *np.meshgrid(xs, ys))
        if mask.any():
            return CellSet(row0, col0, mask, fallback=False)
    # A shape smaller than one cell (or between centres): the cell under it.
    point = area.representative_point()
    row, col = grid.cell_of(point.x, point.y)
    if 0 <= row < rows and 0 <= col < cols:
        return CellSet(row, col, np.ones((1, 1), dtype=bool), fallback=True)
    return None


def area_stats(grid: Grid, cells: CellSet) -> list[dict[str, Any] | None]:
    """Per year: the area's statistics, or None when it has no valid cell."""
    h, w = cells.mask.shape
    out: list[dict[str, Any] | None] = []
    for index in range(len(grid.years)):
        window = grid.data[index, cells.row0 : cells.row0 + h, cells.col0 : cells.col0 + w]
        valid = cells.mask & grid.valid(window)
        if not valid.any():
            out.append(None)
            continue
        values = grid.celsius(window[valid])
        mean = float(values.mean())
        lagos = grid.lagos[index]
        hot_row, hot_col = np.unravel_index(np.argmax(np.where(valid, window, -np.inf)), window.shape)
        hx, hy = grid.centre_of(cells.row0 + int(hot_row), cells.col0 + int(hot_col))
        lon, lat = grid.from_grid.transform(hx, hy)
        out.append(
            {
                "year": grid.years[index],
                "mean": mean,
                "min": float(values.min()),
                "max": float(values.max()),
                "p90": float(np.percentile(values, 90)),
                "lagos_mean": lagos["mean"],
                "vs_lagos": mean - lagos["mean"],
                "share_of_lagos_cooler": grid.share_below(index, mean),
                "coverage": float(valid.sum() / cells.count),
                "cells": int(valid.sum()),
                "hottest": (float(lat), float(lon)),
            }
        )
    return out


def _load_grid(key: str, path: Path) -> Grid:
    with np.load(path) as npz:
        data = npz["data"]
        scale = float(npz["scale"]) if "scale" in npz else 1.0
        nodata = float(npz["nodata"]) if "nodata" in npz else None
        return Grid(
            key=key,
            years=tuple(int(y) for y in npz["years"]),
            data=data,
            transform=tuple(float(v) for v in npz["transform"]),
            crs=str(npz["crs"]),
            scale=scale,
            nodata=nodata,
        )


@dataclass(frozen=True)
class Lga:
    id: str
    name: str
    geometry: BaseGeometry  # WGS84
    area_km2: float


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    kind: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    lat: float | None
    lon: float | None
    #: (date, pm1, pm25, pm10), oldest first, exactly as delivered.
    daily: tuple[tuple[str, float | None, float | None, float | None], ...]
    #: ("YYYY-MM", pm1, pm25, pm10) from the delivered monthly table.
    monthly: tuple[tuple[str, float | None, float | None, float | None], ...]
    unusual: bool = False

    @property
    def located(self) -> bool:
        return self.lat is not None and self.lon is not None

    def pm25_values(self) -> list[float]:
        return [row[2] for row in self.daily if row[2] is not None]


@dataclass
class Dataset:
    lst: Grid
    air: Grid
    lgas: dict[str, Lga]
    places: dict[str, Place]
    sites: dict[str, Site]
    lagos_outline: BaseGeometry  # union of the LGAs, WGS84
    _metric: Transformer = field(
        default_factory=lambda: Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True)
    )

    def grid(self, layer: str) -> Grid:
        return self.lst if layer == "lst" else self.air

    def to_metric(self, geometry: BaseGeometry) -> BaseGeometry:
        return reproject_geometry(self._metric, geometry)

    def from_metric(self, geometry: BaseGeometry) -> BaseGeometry:
        back = Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True)
        return reproject_geometry(back, geometry)

    def area_km2(self, geometry: BaseGeometry) -> float:
        return self.to_metric(geometry).area / 1e6

    def distance_km(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        """Distance between two (lat, lon) points."""
        x1, y1 = self._metric.transform(a[1], a[0])
        x2, y2 = self._metric.transform(b[1], b[0])
        return float(np.hypot(x2 - x1, y2 - y1) / 1000)

    def circle(self, lat: float, lon: float, radius_m: float) -> BaseGeometry:
        x, y = self._metric.transform(lon, lat)
        return self.from_metric(Point(x, y).buffer(radius_m, quad_segs=16))

    @cached_property
    def lga_stats(self) -> dict[str, dict[str, list[dict[str, Any] | None]]]:
        """Every LGA's yearly statistics for both layers, for rankings."""
        out = {}
        for lga in self.lgas.values():
            out[lga.id] = {}
            for layer in ("lst", "air"):
                cells = cells_inside(self.grid(layer), lga.geometry)
                out[lga.id][layer] = area_stats(self.grid(layer), cells) if cells else []
        return out

    def lga_at(self, lon: float, lat: float) -> Lga | None:
        """The LGA a WGS84 point falls in, if any."""
        for lga in self.lgas.values():
            if shapely.contains_xy(lga.geometry, lon, lat):
                return lga
        return None

    def lga_rank(self, layer: str, year_index: int, mean: float) -> tuple[int, int]:
        """(rank, out of): 1 is the hottest LGA by mean in that year."""
        means = [
            stats[layer][year_index]["mean"]
            for stats in self.lga_stats.values()
            if stats[layer] and stats[layer][year_index]
        ]
        return 1 + sum(1 for value in means if value > mean + 1e-9), len(means)


def _site(raw: dict[str, Any]) -> Site:
    return Site(
        id=raw["id"],
        name=raw["name"],
        lat=raw["lat"],
        lon=raw["lon"],
        daily=tuple(tuple(row) for row in raw["daily"]),
        monthly=tuple(tuple(row) for row in raw["monthly"]),
    )


def _flag_unusual(sites: dict[str, Site]) -> dict[str, Site]:
    means = {
        site_id: statistics.fmean(values)
        for site_id, site in sites.items()
        if (values := site.pm25_values())
    }
    if not means:
        return sites
    limit = statistics.median(means.values()) * UNUSUAL_FACTOR
    return {
        site_id: Site(**{**site.__dict__, "unusual": means.get(site_id, 0) > limit})
        for site_id, site in sites.items()
    }


@lru_cache(maxsize=1)
def get_dataset() -> Dataset:
    lst = _load_grid("lst", DATA_DIR / "lst.npz")
    air = _load_grid("air", DATA_DIR / "avgtemp.npz")
    metric = Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True)

    lgas = {}
    for feature in json.loads((DATA_DIR / "lgas.geojson").read_text())["features"]:
        geometry = shapely.make_valid(shape(feature["geometry"]))
        props = feature["properties"]
        lgas[props["id"]] = Lga(
            id=props["id"],
            name=props["name"],
            geometry=geometry,
            area_km2=reproject_geometry(metric, geometry).area / 1e6,
        )

    places = {
        raw["id"]: Place(raw["id"], raw["name"], raw["kind"], raw["lat"], raw["lon"])
        for raw in json.loads((DATA_DIR / "places.json").read_text())
    }
    sites = _flag_unusual(
        {raw["id"]: _site(raw) for raw in json.loads((DATA_DIR / "air_quality.json").read_text())["sites"]}
    )
    outline = shapely.union_all([lga.geometry for lga in lgas.values()])
    logger.info("Detty December dataset loaded: %s LGAs, %s sites", len(lgas), len(sites))
    return Dataset(lst=lst, air=air, lgas=lgas, places=places, sites=sites, lagos_outline=outline)
