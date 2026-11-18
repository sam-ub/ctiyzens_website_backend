"""Raster pieces of the insight brief: cover, charts, route maps, and photos.

The PowerPoint cannot reuse the React layout, so these images are the parts
a slide has to embed: the hero photograph, each sensor chart, and a static
copy of the route map drawn on screen.
"""
from __future__ import annotations

import asyncio
import io
import ipaddress
import logging
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

import httpx
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from app.modules.runs.schemas import (
    BriefFactsOut,
    BriefReportExtras,
    SensorReadingPoint,
)

logger = logging.getLogger(__name__)

USER_AGENT = "CityzensBrief/1.0 (+https://urbanbetter.science)"
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
TILE = 256
MAX_IMAGE_BYTES = 8_000_000
SPOTTERON_HOST = "dl.spotteron.com"
# Run photos uploaded through the old WordPress site (run cover images).
WORDPRESS_PHOTO_HOSTS = frozenset({"cityzens.urbanbetter.science", "urbanbetter.science"})
PHOTO_CONCURRENCY = 3
PHOTO_ATTEMPTS = 3
_IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a")
MAP_WIDTH = 1800
MAP_HEIGHT = 375
HOTSPOT_MAP_WIDTH = 1800
HOTSPOT_MAP_HEIGHT = 640
CHART_WIDTH = 1800
CHART_HEIGHT = 405
# Like the report chart: the axis stops here and a marker shows higher values.
CHART_CAP = 100.0
HOTSPOT_MAP_KEY = "hotspots"

# Same PM2.5 bands the on-screen route map uses.
_BANDS = (
    (12.0, (33, 186, 202)),
    (35.4, (244, 177, 32)),
    (55.4, (244, 123, 32)),
    (150.4, (232, 89, 60)),
)
_HAZARD = (139, 26, 58)
# The report's PM25_BANDS, used on the hotspot map as on screen.
_REPORT_BANDS = (
    (12.0, (46, 163, 91)),
    (35.4, (227, 196, 42)),
    (55.4, (230, 138, 42)),
    (150.4, (220, 59, 42)),
    (250.4, (148, 72, 180)),
)
_REPORT_HAZARD = (126, 31, 45)
_TILE_CACHE: dict[tuple[int, int, int], bytes] = {}
_TILE_CACHE_MAX = 240


Coord = tuple[float, float, float]


def band_colour(pm: float) -> tuple[int, int, int]:
    for ceiling, colour in _BANDS:
        if pm <= ceiling:
            return colour
    return _HAZARD


def report_band_colour(pm: float) -> tuple[int, int, int]:
    for ceiling, colour in _REPORT_BANDS:
        if pm <= ceiling:
            return colour
    return _REPORT_HAZARD


def sensor_map_key(index: int) -> str:
    return f"sensor-{index}"


def image_urls(facts: BriefFactsOut, report: BriefReportExtras | None = None) -> list[str]:
    """Run photo, evidence-card photos, leftover gallery shots, then hotspot photos.

    Gallery entries already shown on a card are skipped, matching the report.
    """
    ordered: list[str] = []
    seen: set[str] = set()

    def add(url: str | None) -> None:
        if not url or url in seen:
            return
        seen.add(url)
        ordered.append(url)

    add(facts.run_image)
    used: set[str] = set()
    highlights = (
        *facts.observations.positive_highlights,
        *facts.observations.negative_highlights,
    )
    for highlight in highlights:
        if highlight.image_url:
            used.add(highlight.image_url)
            add(highlight.image_url)
    extras = 0
    for url in facts.observations.photo_urls:
        if url in used:
            continue
        add(url)
        extras += 1
        if extras >= 4:
            break
    if report is not None and report.hotspots is not None:
        for item in report.hotspots.items:
            for url in item.photos:
                add(url)
    if report is not None and report.heat is not None:
        for item in report.heat.hotspot_items:
            for url in item.photos:
                add(url)
    return ordered


def gallery_urls(facts: BriefFactsOut) -> list[str]:
    used = {
        highlight.image_url
        for highlight in (
            *facts.observations.positive_highlights,
            *facts.observations.negative_highlights,
        )
        if highlight.image_url
    }
    extras: list[str] = []
    for url in facts.observations.photo_urls:
        if url in used:
            continue
        extras.append(url)
        if len(extras) == 4:
            break
    return extras


def image_host_allowed(url: str, *, initial: bool) -> bool:
    """Limit which URLs the export will download.

    The first request has to be Spotteron, our own media CDN, or the Cityzens
    WordPress site (older run photos). Redirects may leave that host (image
    CDNs do) but must stay on public HTTPS names.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host:
        return False
    if initial:
        return host == SPOTTERON_HOST or host in WORDPRESS_PHOTO_HOSTS or host == _cdn_host()
    if host in {"localhost"} or host.endswith((".local", ".internal")):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return False


def prepare_image(data: bytes, *, max_edge: int = 1800) -> bytes | None:
    """Turn a downloaded photo into a JPEG PowerPoint can embed."""
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (OSError, ValueError):
        return None
    image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=88)
    return output.getvalue()


def fit_photo(data: bytes, width: int, height: int, *, radius: int = 0) -> bytes | None:
    """Crop a photo to the exact box it will occupy on the slide."""
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        image = ImageOps.fit(image, (width, height), method=Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return None
    if radius <= 0:
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=88)
        return output.getvalue()
    rgba = image.convert("RGBA")
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius=radius, fill=255
    )
    rgba.putalpha(mask)
    output = io.BytesIO()
    rgba.save(output, format="PNG")
    return output.getvalue()


def render_cover(photo: bytes | None, *, width: int = 1920, height: int = 1080) -> bytes:
    """Navy hero. A run photo sits underneath a left-weighted navy wash."""
    if photo:
        try:
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(photo))).convert("RGB")
            image = ImageOps.fit(image, (width, height), method=Image.Resampling.LANCZOS)
            image = ImageEnhance.Brightness(image).enhance(0.72)
        except (OSError, ValueError):
            image = Image.new("RGB", (width, height), (1, 19, 67))
        navy = Image.new("RGB", (width, height), (1, 19, 67))
        fade = Image.new("L", (width, 1))
        fade.putdata([int(228 - 120 * (x / (width - 1))) for x in range(width)])
        base = Image.composite(navy, image, fade.resize((width, height)))
        floor = Image.new("L", (1, height))
        floor.putdata(
            [
                int(max(0.0, (y - height * 0.62) / (height * 0.38) * 150))
                for y in range(height)
            ]
        )
        base = Image.composite(navy, base, floor.resize((width, height)))
    else:
        base = Image.new("RGB", (width, height), (1, 19, 67))

    orbs = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(orbs)
    draw.ellipse((width - 620, -260, width + 180, 520), fill=(37, 169, 224, 80))
    draw.ellipse((width * 0.28, height - 420, width * 0.72, height + 180), fill=(243, 114, 46, 70))
    orbs = orbs.filter(ImageFilter.GaussianBlur(48))
    flattened = Image.alpha_composite(base.convert("RGBA"), orbs).convert("RGB")
    output = io.BytesIO()
    flattened.save(output, format="JPEG", quality=88)
    return output.getvalue()


def render_chart(
    points: list[SensorReadingPoint],
    *,
    width: int = CHART_WIDTH,
    height: int = CHART_HEIGHT,
    start: float | None = None,
    end: float | None = None,
    windows: Sequence[tuple[float, float, int]] = (),
) -> bytes | None:
    """PM2.5 over time, in the same orange as the on-screen chart.

    `start`/`end` (epoch ms) fix the time axis so every sensor of a run lines
    up; `windows` are (from, to, rank) hotspot periods, shaded and numbered.
    """
    if len(points) < 2:
        return None
    times = [_epoch_ms(point.time) for point in points]
    values = [point.pm2_5 for point in points]
    lo = min(times) if start is None else start
    hi = max(times) if end is None else end
    if hi <= lo:
        hi = lo + 60_000
    peak = max(values)
    capped = peak > CHART_CAP
    ceiling = CHART_CAP if capped else max(peak * 1.15, 1.0)
    left, right, top, bottom = 96, 36, 44 if capped else 28, 64
    plot_w = width - left - right
    plot_h = height - top - bottom
    image = Image.new("RGB", (width, height), (244, 246, 250))
    draw = ImageDraw.Draw(image)
    label = _font(18)
    axis = _font(16)

    def x_at(moment: float) -> float:
        return left + plot_w * (moment - lo) / (hi - lo)

    def window_span(window_start: float, window_end: float) -> tuple[float, float] | None:
        x1 = max(left, x_at(window_start))
        x2 = min(width - right, x_at(window_end))
        if x2 < left or x1 > width - right:
            return None
        return x1, max(x1 + 4, x2)

    for window_start, window_end, rank in windows:
        span = window_span(window_start, window_end)
        if span is not None:
            shade = (252, 225, 209) if rank == 1 else (226, 230, 238)
            draw.rectangle((span[0], top, span[1], top + plot_h), fill=shade)

    for step in range(5):
        fraction = step / 4
        y = top + plot_h * (1 - fraction)
        draw.line((left, y, width - right, y), fill=(225, 230, 238), width=1)
        reading = ceiling * fraction
        draw.text((12, y - 10), f"{reading:.0f}", fill=(105, 115, 134), font=axis)

    coordinates = [
        (x_at(moment), top + plot_h * (1 - min(value, ceiling) / ceiling))
        for moment, value in zip(times, values, strict=True)
    ]
    fill = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fill_draw = ImageDraw.Draw(fill)
    polygon = coordinates + [(coordinates[-1][0], top + plot_h), (coordinates[0][0], top + plot_h)]
    fill_draw.polygon(polygon, fill=(244, 123, 32, 36))
    fill_draw.line(coordinates, fill=(244, 123, 32, 255), width=4)
    image = Image.alpha_composite(image.convert("RGBA"), fill).convert("RGB")
    draw = ImageDraw.Draw(image)

    for window_start, window_end, rank in windows:
        span = window_span(window_start, window_end)
        if span is None:
            continue
        cx = (span[0] + span[1]) / 2
        cy = top + plot_h - 16
        badge = (243, 114, 46) if rank == 1 else (1, 19, 67)
        draw.ellipse((cx - 13, cy - 13, cx + 13, cy + 13), fill=badge)
        draw.text((cx, cy), str(rank), fill=(255, 255, 255), font=axis, anchor="mm")

    if capped:
        # One marker per cluster of high readings, labelled with its highest value.
        marks: list[tuple[float, float]] = []
        for moment, value in zip(times, values, strict=True):
            if value <= CHART_CAP:
                continue
            px = x_at(moment)
            if marks and px - marks[-1][0] < 60:
                if value > marks[-1][1]:
                    marks[-1] = (px, value)
            else:
                marks.append((px, value))
        for px, value in marks:
            draw.polygon([(px, top - 18), (px - 7, top - 6), (px + 7, top - 6)], fill=(126, 31, 45))
            draw.text((px + 10, top - 22), f"{value:.0f}", fill=(126, 31, 45), font=axis)

    for fraction in (0, 0.25, 0.5, 0.75, 1):
        moment = lo + (hi - lo) * fraction
        draw.text(
            (left + plot_w * fraction, height - bottom + 26),
            _clock_ms(moment),
            fill=(105, 115, 134),
            font=label,
            anchor="mm",
        )
    draw.text((left, 4), "PM2.5 (µg/m³)", fill=(105, 115, 134), font=axis)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def chart_points(chart: Sequence[tuple[float, float]]) -> list[SensorReadingPoint]:
    """Report chart points ([epoch ms, PM2.5]) as readings render_chart takes."""
    return [
        SensorReadingPoint(time=datetime.fromtimestamp(moment / 1000, UTC), pm2_5=value)
        for moment, value in chart
    ]


@dataclass(frozen=True)
class MapPlan:
    zoom: int
    origin_x: float
    origin_y: float
    width: int
    height: int
    tiles: tuple[tuple[int, int], ...]


def plan_map(
    points: list[SensorReadingPoint],
    *,
    width: int = MAP_WIDTH,
    height: int = MAP_HEIGHT,
) -> MapPlan | None:
    return plan_coords(_coordinates(points), width=width, height=height)


def plan_coords(
    coords: Sequence[Coord],
    *,
    width: int = MAP_WIDTH,
    height: int = MAP_HEIGHT,
) -> MapPlan | None:
    if not coords:
        return None
    pad = 28
    zoom = 3
    projected: list[tuple[float, float]] = []
    for candidate in range(17, 2, -1):
        projected = [_project(lat, lon, candidate) for lat, lon, _pm in coords]
        xs = [point[0] for point in projected]
        ys = [point[1] for point in projected]
        span_x = (max(xs) - min(xs)) * TILE
        span_y = (max(ys) - min(ys)) * TILE
        zoom = candidate
        if span_x <= width - 2 * pad and span_y <= height - 2 * pad:
            break
    else:
        projected = [_project(lat, lon, zoom) for lat, lon, _pm in coords]
    xs = [point[0] for point in projected]
    ys = [point[1] for point in projected]
    origin_x = (min(xs) + max(xs)) / 2 - (width / TILE) / 2
    origin_y = (min(ys) + max(ys)) / 2 - (height / TILE) / 2
    x0 = math.floor(origin_x)
    y0 = math.floor(origin_y)
    x1 = math.floor(origin_x + width / TILE - 1e-9)
    y1 = math.floor(origin_y + height / TILE - 1e-9)
    limit = 2**zoom
    tiles = tuple(
        (tx, ty)
        for ty in range(y0, y1 + 1)
        if 0 <= ty < limit
        for tx in range(x0, x1 + 1)
    )
    return MapPlan(zoom, origin_x, origin_y, width, height, tiles)


@dataclass(frozen=True)
class MapHotspot:
    rank: int
    colour: tuple[int, int, int]
    confirmed: bool
    line: tuple[tuple[float, float], ...]
    pin: tuple[float, float]


def compose_map(
    points: list[SensorReadingPoint],
    tiles: dict[tuple[int, int, int], bytes] | None = None,
    *,
    width: int = MAP_WIDTH,
    height: int = MAP_HEIGHT,
) -> bytes | None:
    """Draw the route on OpenStreetMap tiles, or on a plain ground if tiles are missing."""
    return compose_coords(_coordinates(points), tiles, width=width, height=height)


def compose_coords(
    coords: Sequence[Coord],
    tiles: dict[tuple[int, int, int], bytes] | None = None,
    *,
    width: int = MAP_WIDTH,
    height: int = MAP_HEIGHT,
    hotspots: Sequence[MapHotspot] = (),
) -> bytes | None:
    """Readings coloured by PM2.5 on a map.

    With `hotspots` it is the report's hotspot map: smaller route dots in the
    report's colours, the hotspot sections on top (dashed when only one sensor
    saw them) and numbered pins for the worst ten.
    """
    plan = plan_coords(coords, width=width, height=height)
    if plan is None:
        return None
    canvas = Image.new("RGB", (plan.width, plan.height), (228, 233, 240))
    tiles = tiles or {}
    for tx, ty in plan.tiles:
        payload = tiles.get((plan.zoom, tx % (2**plan.zoom), ty))
        if not payload:
            continue
        try:
            tile = Image.open(io.BytesIO(payload)).convert("RGB")
        except (OSError, ValueError):
            continue
        if tile.size != (TILE, TILE):
            tile = tile.resize((TILE, TILE), Image.Resampling.LANCZOS)
        left = round((tx - plan.origin_x) * TILE)
        top = round((ty - plan.origin_y) * TILE)
        canvas.paste(tile, (left, top))

    def pixel(lat: float, lon: float) -> tuple[float, float]:
        x, y = _project(lat, lon, plan.zoom)
        return (x - plan.origin_x) * TILE, (y - plan.origin_y) * TILE

    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    pixels = [pixel(lat, lon) for lat, lon, _pm in coords]
    colour_of = report_band_colour if hotspots else band_colour
    # Dense readings drawn as dots turn into white rings, so the route is a
    # line coloured reading by reading, on a white casing so it reads on the tiles.
    width = 6 if hotspots else 8
    if len(pixels) >= 2:
        draw.line(pixels, fill=(255, 255, 255, 230), width=width + 4, joint="curve")
        for (start, end), (_lat, _lon, pm) in zip(zip(pixels, pixels[1:], strict=False), coords, strict=False):
            draw.line((start, end), fill=(*colour_of(pm), 255), width=width)
    else:
        x, y = pixels[0]
        draw.ellipse(
            (x - width, y - width, x + width, y + width),
            fill=(*colour_of(coords[0][2]), 255),
            outline=(255, 255, 255, 255),
            width=2,
        )
    # Worst drawn last, so it sits on top.
    ordered = sorted(hotspots, key=lambda hotspot: -hotspot.rank)
    for hotspot in ordered:
        line = [pixel(lat, lon) for lat, lon in hotspot.line]
        if len(line) < 2:
            continue
        draw.line(line, fill=(255, 255, 255, 255), width=18, joint="curve")
        if hotspot.confirmed:
            draw.line(line, fill=(*hotspot.colour, 255), width=12, joint="curve")
        else:
            _dashed(draw, line, (*hotspot.colour, 255), 12)
    pin_font = _font(22)
    for hotspot in ordered:
        if hotspot.rank > 10:
            continue
        x, y = pixel(*hotspot.pin)
        draw.ellipse(
            (x - 17, y - 17, x + 17, y + 17),
            fill=(1, 19, 67, 255),
            outline=(255, 255, 255, 255),
            width=3,
        )
        draw.text((x, y), str(hotspot.rank), fill=(255, 255, 255, 255), font=pin_font, anchor="mm")
    flattened = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    credit = ImageDraw.Draw(flattened)
    credit.text((14, plan.height - 26), "© OpenStreetMap", fill=(1, 19, 67), font=_font(16))
    output = io.BytesIO()
    flattened.save(output, format="PNG")
    return output.getvalue()


def _dashed(
    draw: ImageDraw.ImageDraw,
    line: list[tuple[float, float]],
    fill: tuple[int, int, int, int],
    width: int,
    *,
    dash: float = 22,
    gap: float = 14,
) -> None:
    drawing = True
    remaining = dash
    for (x1, y1), (x2, y2) in zip(line, line[1:], strict=False):
        length = math.hypot(x2 - x1, y2 - y1)
        at = 0.0
        while at < length:
            step = min(remaining, length - at)
            if drawing:
                a = at / length
                b = (at + step) / length
                draw.line(
                    (x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b),
                    fill=fill,
                    width=width,
                )
            at += step
            remaining -= step
            if remaining <= 0:
                drawing = not drawing
                remaining = dash if drawing else gap


def report_hotspots(report: BriefReportExtras) -> list[MapHotspot]:
    if report.hotspots is None:
        return []
    return [
        MapHotspot(
            rank=shape.rank,
            colour=_hex_colour(shape.colour),
            confirmed=shape.confirmed,
            line=tuple(shape.line),
            pin=shape.pin,
        )
        for shape in report.hotspots.shapes
    ]


async def load_assets(
    facts: BriefFactsOut,
    report: BriefReportExtras | None = None,
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Download photos and render the maps. Failures are skipped.

    Maps are keyed by `sensor_map_key(index)` for each sensor slide (the
    report's sensors when it was sent, else the facts' sessions), plus
    HOTSPOT_MAP_KEY for the hotspot map.
    """
    from app.modules.media import s3

    jobs: list[tuple[str, list[Coord], int, int, list[MapHotspot]]] = []
    if report is not None and report.sensors:
        for index, sensor in enumerate(report.sensors):
            jobs.append((sensor_map_key(index), _valid(sensor.track), MAP_WIDTH, MAP_HEIGHT, []))
    else:
        for index, sensor in enumerate(facts.air_quality.sensors):
            jobs.append(
                (sensor_map_key(index), _coordinates(sensor.readings), MAP_WIDTH, MAP_HEIGHT, [])
            )
    if report is not None and report.hotspots is not None:
        jobs.append(
            (
                HOTSPOT_MAP_KEY,
                _valid(report.hotspots.route),
                HOTSPOT_MAP_WIDTH,
                HOTSPOT_MAP_HEIGHT,
                report_hotspots(report),
            )
        )

    timeout = httpx.Timeout(20.0, connect=12.0)
    # Opening many TLS connections to Spotteron at once makes them all time
    # out mid-handshake, so photos are fetched a few at a time.
    photo_slots = asyncio.Semaphore(PHOTO_CONCURRENCY)
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    ) as client:
        loaded = await asyncio.gather(
            *(_load_image(client, s3, url, photo_slots) for url in image_urls(facts, report))
        )
        rendered = await asyncio.gather(*(_load_map(client, *job) for job in jobs))
    images = {url: data for url, data in loaded if data is not None}
    maps = {key: png for key, png in rendered if png is not None}
    return images, maps


async def _load_image(
    client: httpx.AsyncClient, s3, url: str, slots: asyncio.Semaphore
) -> tuple[str, bytes | None]:
    try:
        async with slots:
            raw = await _read_image(client, s3, url)
        if raw is None:
            return url, None
        prepared = await run_in_threadpool(prepare_image, raw)
        return url, prepared
    except Exception:
        logger.warning(
            "Could not prepare a brief image from %s", urlparse(url).netloc, exc_info=True
        )
        return url, None


async def _read_image(client: httpx.AsyncClient, s3, url: str) -> bytes | None:
    object_key = s3.run_image_key_from_url(url)
    if object_key is not None:
        try:
            return await run_in_threadpool(s3.fetch_run_image, object_key)
        except (ValueError, s3.S3ConfigurationError, s3.S3DownloadError):
            logger.warning("Brief image was not readable from storage", exc_info=True)
    return await _fetch_remote_image(client, url)


async def _fetch_remote_image(client: httpx.AsyncClient, url: str) -> bytes | None:
    current = url
    redirects = 0
    attempts = 0
    while redirects < 4:
        if not image_host_allowed(current, initial=current == url):
            return None
        try:
            response = await client.get(current)
        except httpx.TransportError:
            attempts += 1
            if attempts >= PHOTO_ATTEMPTS:
                logger.warning(
                    "Brief photo download failed from %s", urlparse(current).netloc
                )
                return None
            await asyncio.sleep(0.5 * attempts)
            continue
        except httpx.HTTPError:
            return None
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if not location:
                return None
            current = urljoin(current, location)
            redirects += 1
            continue
        content = response.content
        if (
            not response.is_success
            or not content
            or len(content) > MAX_IMAGE_BYTES
            or not looks_like_image(response.headers.get("content-type", ""), content)
        ):
            return None
        return content
    return None


def looks_like_image(content_type: str, content: bytes) -> bool:
    """Accept an image by its header, or by its bytes when the header is missing.

    Spotteron's CDN serves photos with no Content-Type, only a .jpg filename.
    """
    kind = content_type.split(";", 1)[0].strip().lower()
    if kind.startswith("image/"):
        return True
    if kind not in {"", "application/octet-stream", "binary/octet-stream"}:
        return False
    return content.startswith(_IMAGE_SIGNATURES) or (
        content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    )


async def _load_map(
    client: httpx.AsyncClient,
    key: str,
    coords: list[Coord],
    width: int,
    height: int,
    hotspots: list[MapHotspot],
) -> tuple[str, bytes | None]:
    plan = plan_coords(coords, width=width, height=height)
    if plan is None:
        return key, None
    tiles = await _fetch_tiles(client, plan)
    png = await run_in_threadpool(
        compose_coords, coords, tiles, width=width, height=height, hotspots=hotspots
    )
    return key, png


async def _fetch_tiles(
    client: httpx.AsyncClient, plan: MapPlan
) -> dict[tuple[int, int, int], bytes]:
    semaphore = asyncio.Semaphore(4)

    async def one(tx: int, ty: int) -> tuple[tuple[int, int, int], bytes | None]:
        key = (plan.zoom, tx % (2**plan.zoom), ty)
        cached = _TILE_CACHE.get(key)
        if cached is not None:
            return key, cached
        async with semaphore:
            cached = _TILE_CACHE.get(key)
            if cached is not None:
                return key, cached
            try:
                response = await client.get(
                    TILE_URL.format(z=plan.zoom, x=key[1], y=ty)
                )
            except httpx.HTTPError:
                return key, None
            content_type = response.headers.get("content-type", "")
            if not response.is_success or not content_type.startswith("image/"):
                return key, None
            if len(_TILE_CACHE) < _TILE_CACHE_MAX:
                _TILE_CACHE[key] = response.content
            return key, response.content

    pairs = await asyncio.gather(*(one(tx, ty) for tx, ty in plan.tiles))
    return {key: payload for key, payload in pairs if payload is not None}


def _coordinates(
    points: list[SensorReadingPoint],
) -> list[tuple[float, float, float]]:
    coords: list[tuple[float, float, float]] = []
    for point in points:
        if point.latitude is None or point.longitude is None:
            continue
        if not -90 <= point.latitude <= 90 or not -180 <= point.longitude <= 180:
            continue
        coords.append((point.latitude, point.longitude, point.pm2_5))
    return coords


def _valid(coords: Sequence[Coord]) -> list[Coord]:
    return [
        (lat, lon, pm)
        for lat, lon, pm in coords
        if -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)
    ]


def _epoch_ms(moment: datetime) -> float:
    # Naive times are wall-clock readings; read them as UTC like the report does.
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.timestamp() * 1000


def _clock_ms(moment: float) -> str:
    return datetime.fromtimestamp(moment / 1000, UTC).strftime("%H:%M")


def _hex_colour(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _project(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    scale = 2**zoom
    x = (lon + 180.0) / 360.0 * scale
    clamped = min(max(lat, -85.05112878), 85.05112878)
    radians = math.radians(clamped)
    y = (1.0 - math.log(math.tan(radians) + 1 / math.cos(radians)) / math.pi) / 2.0 * scale
    return x, y


def _cdn_host() -> str | None:
    from app.core.config import settings

    host = urlparse(settings.MEDIA_CDN_URL).hostname
    return host.lower().rstrip(".") if host else None


def _font(size: int) -> ImageFont.ImageFont:
    for path in (
        r"C:\Windows\Fonts\calibri.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()
