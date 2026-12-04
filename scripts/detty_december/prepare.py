"""
One-off data preparation for the Detty December explorer.

Reads the unpacked "Detty December" dataset (the zip in the programme's Google
Drive folder) and the geoBoundaries Nigeria ADM2 file, and writes:

  backend  app/modules/detty_december/data/
    lst.npz            land surface temperature, 6 years, on the ORIGINAL 30 m
                       grid (EPSG:26331, Minna / UTM 31N): no reprojection, no
                       resampling. Stored as int16 hundredths of a degree.
    avgtemp.npz        average air temperature, 6 years, original 0.005° grid
                       (EPSG:4326), float32 exactly as delivered.
    air_quality.json   PM1 / PM2.5 / PM10 monitors: daily averages per site and
                       the delivered monthly table, values unchanged.
    lgas.geojson       Lagos State's 20 LGAs (geoBoundaries gbOpen, CC BY 4.0).
    places.json        the 38 named places from Lagos_places.shp.

  frontend public/detty-december/   (pass --frontend)
    lst-<year>.webp, air-<year>.webp   colour images for the map, reprojected to
                                       Web Mercator for display only, on one
                                       colour scale shared by every year
    lst-<year>-own.webp, ...           the same, stretched over each year's own
                                       min-max as in the data team's GIS maps
    layers.json                        image bounds and colour scales

It is not part of the build or deploy: run it once, check the verification
table it prints, and commit the outputs. Needs the extra geo libraries:

    pip install rasterio shapely pillow numpy
    python scripts/detty_december/prepare.py \
        --source "/path/to/Detty December" \
        --lgas /path/to/geoBoundaries-NGA-ADM2.geojson \
        --frontend ../cityzens-website/public/detty-december
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import (
    Resampling,
    calculate_default_transform,
    reproject,
    transform_bounds,
)

YEARS = (2000, 2005, 2010, 2015, 2020, 2025)
OUT = Path(__file__).resolve().parents[2] / "app" / "modules" / "detty_december" / "data"
NODATA_I16 = -32768
SCALE = 100  # int16 hundredths of a degree Celsius

# The 20 LGAs of Lagos State, as geoBoundaries names them -> display name.
LAGOS_LGAS = {
    "Agege": "Agege",
    "Ajeromi/Ifelodun": "Ajeromi-Ifelodun",
    "Alimosho": "Alimosho",
    "Amuwo Odofin": "Amuwo-Odofin",
    "Apapa": "Apapa",
    "Badagry": "Badagry",
    "Epe": "Epe",
    "Eti Osa": "Eti-Osa",
    "Ibeju Lekki": "Ibeju-Lekki",
    "Ifako/Ijaye": "Ifako-Ijaiye",
    "Ikeja": "Ikeja",
    "Ikorodu": "Ikorodu",
    "Kosofe": "Kosofe",
    "Lagos Island": "Lagos Island",
    "Lagos Mainland": "Lagos Mainland",
    "Mushin": "Mushin",
    "Ojo": "Ojo",
    "Oshodi/Isolo": "Oshodi-Isolo",
    "Shomolu": "Shomolu",
    "Surulere": "Surulere",
}

# The data team's GIS colour ramp (blue - cream - red, blended in RGB), as read
# from the legends of their LST and average-temperature maps. The website reads
# it back from layers.json.
STOPS = np.array([[69, 117, 181], [255, 255, 191], [214, 47, 39]], dtype=float)
# One scale for every year, so a colour means the same temperature throughout
# the animation. Values outside it take the end colours (LST 2020 has a patch
# near Epe down to 14 °C; LST 2000 peaks at 44.7 °C).
LST_RANGE = (26.0, 44.0)
AIR_RANGE = (26.0, 27.2)

# Daily-file names that differ from the location sheet.
SITE_ALIASES = {
    "dolphinestatelagos": "dolphinestate",
    "fadeyibrtbusstop": "fadeyibrtbusshelter",
}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def norm(text: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", text.lower())
    return SITE_ALIASES.get(key, key)


# ------------------------------------------------------------------ rasters


def read_raster(path: Path) -> tuple[np.ndarray, rasterio.Affine, str]:
    with rasterio.open(path) as src:
        band = src.read(1).astype(np.float64)
        nodata = src.nodata
        valid = np.isfinite(band) & (band > -1e30)
        if nodata is not None:
            valid &= band != nodata
        band[~valid] = np.nan
        return band, src.transform, src.crs.to_string()


def aux_stats(path: Path) -> dict[str, float]:
    """min / mean / max recorded by the data team's GIS in <file>.aux.xml."""
    root = ET.parse(str(path) + ".aux.xml").getroot()
    out = {}
    for item in root.iter("MDI"):
        key = item.get("key", "")
        if key in ("STATISTICS_MINIMUM", "STATISTICS_MEAN", "STATISTICS_MAXIMUM"):
            out[{"STATISTICS_MINIMUM": "min", "STATISTICS_MEAN": "mean", "STATISTICS_MAXIMUM": "max"}[key]] = float(item.text)
    return out


def ramp(values: np.ndarray, lo: float, hi: float) -> np.ndarray:
    t = np.clip((values - lo) / (hi - lo), 0, 1) * (len(STOPS) - 1)
    t = np.nan_to_num(t)
    i = np.minimum(np.floor(t).astype(int), len(STOPS) - 2)
    f = (t - i)[..., None]
    return STOPS[i] * (1 - f) + STOPS[i + 1] * f


def to_mercator_image(
    band: np.ndarray,
    transform,
    crs: str,
    ranges: dict[str, tuple[float, float]],
    paths: dict[str, Path],
    *,
    upsample: int = 1,
    smooth: bool = False,
) -> list[list[float]]:
    """Colour images for the web map, one per colour scale in `ranges`.
    Nearest-neighbour keeps every displayed pixel one original cell's value;
    `smooth` blends neighbouring cells instead (bilinear), as the data team's
    GIS display does for the coarse air-temperature grid. Either way, numbers
    never come from these images."""
    height, width = band.shape
    dst_t, dst_w, dst_h = calculate_default_transform(
        crs, "EPSG:3857", width, height, *rasterio.transform.array_bounds(height, width, transform)
    )
    if upsample > 1:
        dst_t = dst_t * rasterio.Affine.scale(1 / upsample)
        dst_w, dst_h = dst_w * upsample, dst_h * upsample
    out = np.full((dst_h, dst_w), np.nan)
    reproject(
        band,
        out,
        src_transform=transform,
        src_crs=crs,
        dst_transform=dst_t,
        dst_crs="EPSG:3857",
        resampling=Resampling.bilinear if smooth else Resampling.nearest,
        src_nodata=np.nan,
        dst_nodata=np.nan,
    )
    alpha = np.where(np.isfinite(out), 255, 0)
    for key, (lo, hi) in ranges.items():
        rgb = ramp(out, lo, hi)
        Image.fromarray(np.dstack([rgb, alpha]).astype("uint8"), "RGBA").save(paths[key], quality=90, method=6)
    west, south, east, north = transform_bounds(
        "EPSG:3857", "EPSG:4326", *rasterio.transform.array_bounds(dst_h, dst_w, dst_t)
    )
    return [[round(south, 6), round(west, 6)], [round(north, 6), round(east, 6)]]


# ------------------------------------------------------------------ vectors


def read_places(shp: Path) -> list[dict]:
    """Point shapefile + dbf, read without extra libraries."""
    raw = shp.read_bytes()
    points = []
    offset = 100
    while offset < len(raw):
        length = struct.unpack(">i", raw[offset + 4 : offset + 8])[0] * 2
        shape_type = struct.unpack("<i", raw[offset + 8 : offset + 12])[0]
        if shape_type == 1:
            x, y = struct.unpack("<2d", raw[offset + 12 : offset + 28])
            points.append((x, y))
        offset += 8 + length
    dbf = shp.with_suffix(".dbf").read_bytes()
    count = struct.unpack("<I", dbf[4:8])[0]
    header_len, record_len = struct.unpack("<HH", dbf[8:12])
    fields, pos = [], 32
    while dbf[pos] != 0x0D:
        fields.append((dbf[pos : pos + 11].split(b"\0")[0].decode(), dbf[pos + 16]))
        pos += 32
    places = []
    for index in range(count):
        record = dbf[header_len + index * record_len + 1 : header_len + (index + 1) * record_len]
        values, cursor = {}, 0
        for name, size in fields:
            values[name] = record[cursor : cursor + size].decode("utf-8", "replace").strip()
            cursor += size
        lon, lat = points[index]
        places.append(
            {
                "id": slug(values["name"]),
                "name": values["name"],
                "kind": values.get("fclass") or "place",
                "lat": round(lat, 6),
                "lon": round(lon, 6),
            }
        )
    return sorted(places, key=lambda p: p["name"])


def lagos_lgas(path: Path) -> dict:
    data = json.loads(path.read_text())
    features = []
    for feature in data["features"]:
        name = feature["properties"]["shapeName"]
        if name not in LAGOS_LGAS:
            continue
        geom = feature["geometry"]
        # Lagos LGAs are all south of 7°N; another state could reuse a name.
        first = geom["coordinates"][0][0] if geom["type"] == "Polygon" else geom["coordinates"][0][0][0]
        if not (6.2 < first[1] < 6.9 and 2.6 < first[0] < 4.5):
            continue
        display = LAGOS_LGAS[name]
        features.append(
            {
                "type": "Feature",
                "properties": {"id": slug(display), "name": display, "source_name": name},
                "geometry": geom,
            }
        )
    features.sort(key=lambda f: f["properties"]["name"])
    missing = set(LAGOS_LGAS.values()) - {f["properties"]["name"] for f in features}
    if missing:
        raise SystemExit(f"LGAs missing from the boundary file: {sorted(missing)}")
    return {
        "type": "FeatureCollection",
        "attribution": "geoBoundaries (gbOpen NGA ADM2), CC BY 4.0, www.geoboundaries.org",
        "features": features,
    }


# ------------------------------------------------------------------ air quality


def _num(value: str) -> float | None:
    value = (value or "").strip()
    return float(value) if value else None


def air_quality(folder: Path) -> dict:
    locations = {}
    with open(folder / "AQ location - Sheet1.csv", newline="") as fh:
        for row in csv.DictReader(fh):
            name = row["Address"].strip()
            locations[norm(name)] = (name, float(row["Latitude"]), float(row["Longitude"]))

    sites = {}
    for path in sorted(folder.glob("*daily_average*.csv")):
        with open(path, newline="") as fh:
            rows = list(csv.DictReader(fh))
        name = rows[0]["Location"].strip()
        loc = locations.get(norm(name))
        site_id = slug(name)
        sites[site_id] = {
            "id": site_id,
            "name": name,
            "location_name": loc[0] if loc else None,
            "lat": loc[1] if loc else None,
            "lon": loc[2] if loc else None,
            # [date, PM1, PM2.5, PM10] as delivered.
            "daily": [
                [r["Date"], _num(r["PM1"]), _num(r["PM2.5"]), _num(r["PM10"])]
                for r in sorted(rows, key=lambda r: r["Date"])
            ],
            "monthly": [],
        }

    with open(folder / "combined_monthly_average_.csv", newline="") as fh:
        for row in csv.DictReader(fh):
            site_id = slug(row["Location"].strip())
            _day, month, year = row["Date"].split("/")
            if site_id not in sites:
                raise SystemExit(f"Monthly row for an unknown site: {row['Location']!r}")
            sites[site_id]["monthly"].append(
                [f"{year}-{month}", _num(row["PM1"]), _num(row["PM2.5"]), _num(row["PM10"])]
            )
    for site in sites.values():
        site["monthly"].sort(key=lambda m: m[0])
    unmatched = [s["name"] for s in sites.values() if s["lat"] is None]
    return {
        "units": "µg/m³",
        "source": "Detty December dataset, processed_data_airquaility (values unchanged)",
        "sites": sorted(sites.values(), key=lambda s: s["name"]),
        "sites_without_location": unmatched,
    }


# ------------------------------------------------------------------ main


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True, type=Path, help="unpacked 'Detty December' folder")
    parser.add_argument("--lgas", required=True, type=Path, help="geoBoundaries-NGA-ADM2.geojson")
    parser.add_argument("--frontend", type=Path, help="cityzens-website/public/detty-december")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    # Land surface temperature: original grid, int16 hundredths.
    lst_bands, lst_transform, lst_crs = [], None, None
    print("\nVerification against the data team's .aux.xml statistics (°C)")
    print(f"{'layer':<14}{'min file':>10}{'min ours':>10}{'mean file':>11}{'mean ours':>11}{'max file':>10}{'max ours':>10}")
    worst = 0.0
    for year in YEARS:
        path = args.source / f"LST {year}.tif"
        band, transform, crs = read_raster(path)
        if lst_transform is None:
            lst_transform, lst_crs = transform, crs
        elif transform != lst_transform or crs != lst_crs:
            raise SystemExit(f"{path.name}: grid differs from LST {YEARS[0]}")
        stored = np.where(np.isnan(band), NODATA_I16, np.round(band * SCALE)).astype(np.int16)
        lst_bands.append(stored)
        back = stored[stored != NODATA_I16].astype(np.float64) / SCALE
        ref = aux_stats(path)
        ours = {"min": back.min(), "mean": back.mean(), "max": back.max()}
        worst = max(worst, *(abs(ours[k] - ref[k]) for k in ref))
        print(
            f"{'LST ' + str(year):<14}{ref['min']:>10.2f}{ours['min']:>10.2f}{ref['mean']:>11.3f}"
            f"{ours['mean']:>11.3f}{ref['max']:>10.2f}{ours['max']:>10.2f}"
        )
    np.savez_compressed(
        OUT / "lst.npz",
        years=np.array(YEARS, dtype=np.int16),
        data=np.stack(lst_bands),
        transform=np.array(tuple(lst_transform)[:6]),
        crs=np.array(lst_crs),
        scale=np.array(SCALE),
        nodata=np.array(NODATA_I16),
    )

    # Average air temperature: original grid and values.
    air_bands, air_transform = [], None
    for year in YEARS:
        path = args.source / f"AvgTemp{year}.tif"
        band, transform, crs = read_raster(path)
        air_transform = air_transform or transform
        air_bands.append(band.astype(np.float32))
        ref = aux_stats(path)
        valid = band[~np.isnan(band)]
        ours = {"min": valid.min(), "mean": valid.mean(), "max": valid.max()}
        worst = max(worst, *(abs(ours[k] - ref[k]) for k in ref))
        print(
            f"{'Air ' + str(year):<14}{ref['min']:>10.2f}{ours['min']:>10.2f}{ref['mean']:>11.3f}"
            f"{ours['mean']:>11.3f}{ref['max']:>10.2f}{ours['max']:>10.2f}"
        )
    np.savez_compressed(
        OUT / "avgtemp.npz",
        years=np.array(YEARS, dtype=np.int16),
        data=np.stack(air_bands),
        transform=np.array(tuple(air_transform)[:6]),
        crs=np.array("EPSG:4326"),
    )
    print(f"Largest difference from the file statistics: {worst:.4f} °C")
    if worst > 0.01:
        raise SystemExit("Stored grids differ from the source by more than 0.01 °C")

    aq = air_quality(args.source / "processed_data_airquaility")
    (OUT / "air_quality.json").write_text(json.dumps(aq, ensure_ascii=False, separators=(",", ":")))
    print(f"\nAir quality: {len(aq['sites'])} sites; without coordinates: {aq['sites_without_location']}")

    lgas = lagos_lgas(args.lgas)
    (OUT / "lgas.geojson").write_text(json.dumps(lgas, separators=(",", ":")))
    print(f"LGAs: {len(lgas['features'])}")

    places = read_places(args.source / "processed_data_airquaility" / "Lagos_places.shp")
    (OUT / "places.json").write_text(json.dumps(places, ensure_ascii=False, indent=1))
    print(f"Places: {len(places)}")

    if args.frontend:
        args.frontend.mkdir(parents=True, exist_ok=True)
        # Two colour scales: one shared by every year (lst-2025.webp), and each
        # year stretched over its own min-max as in the GIS maps (lst-2025-own.webp).
        layers = {"years": list(YEARS), "lst": {"year_ranges": []}, "air": {"year_ranges": []}}
        grids = [
            ("lst", LST_RANGE, [np.where(b == NODATA_I16, np.nan, b / SCALE) for b in lst_bands], lst_transform, lst_crs, {}),
            ("air", AIR_RANGE, [b.astype(np.float64) for b in air_bands], air_transform, "EPSG:4326",
             {"upsample": 5, "smooth": True}),
        ]
        for key, shared, bands, transform, crs, options in grids:
            for year, values in zip(YEARS, bands):
                own = (round(float(np.nanmin(values)), 2), round(float(np.nanmax(values)), 2))
                layers[key]["year_ranges"].append(list(own))
                layers[key]["bounds"] = to_mercator_image(
                    values, transform, crs,
                    {"shared": shared, "own": own},
                    {"shared": args.frontend / f"{key}-{year}.webp", "own": args.frontend / f"{key}-{year}-own.webp"},
                    **options,
                )
            layers[key]["range"] = list(shared)
        layers["stops"] = STOPS.astype(int).tolist()
        layers["generated"] = datetime.date.today().isoformat()
        (args.frontend / "layers.json").write_text(json.dumps(layers, indent=1))
        print(f"Map images written to {args.frontend}")


if __name__ == "__main__":
    main()
