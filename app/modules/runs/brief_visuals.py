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
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from app.modules.runs.schemas import BriefFactsOut, SensorFacts, SensorReadingPoint

logger = logging.getLogger(__name__)

USER_AGENT = "CityzensBrief/1.0 (+https://urbanbetter.science)"
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
TILE = 256
MAX_IMAGE_BYTES = 8_000_000
SPOTTERON_HOST = "dl.spotteron.com"
PHOTO_CONCURRENCY = 3
PHOTO_ATTEMPTS = 3
_IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a")
MAP_WIDTH = 1800
MAP_HEIGHT = 375
CHART_WIDTH = 1800
CHART_HEIGHT = 405

# Same PM2.5 bands the on-screen route map uses.
_BANDS = (
    (12.0, (33, 186, 202)),
    (35.4, (244, 177, 32)),
    (55.4, (244, 123, 32)),
    (150.4, (232, 89, 60)),
)
_HAZARD = (139, 26, 58)
_TILE_CACHE: dict[tuple[int, int, int], bytes] = {}
_TILE_CACHE_MAX = 240


def band_colour(pm: float) -> tuple[int, int, int]:
    for ceiling, colour in _BANDS:
        if pm <= ceiling:
            return colour
    return _HAZARD


def image_urls(facts: BriefFactsOut) -> list[str]:
    """Run photo, evidence-card photos, then leftover gallery shots.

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

    The first request has to be Spotteron or our own media CDN. Redirects may
    leave that host (image CDNs do) but must stay on public HTTPS names.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host:
        return False
    if initial:
        return host == SPOTTERON_HOST or host == _cdn_host()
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
) -> bytes | None:
    """Filled PM2.5 line, in the same orange as the on-screen chart."""
    if len(points) < 2:
        return None
    values = [point.pm2_5 for point in points]
    peak = max(values)
    ceiling = max(peak * 1.15, 1.0)
    left, right, top, bottom = 96, 36, 28, 64
    plot_w = width - left - right
    plot_h = height - top - bottom
    image = Image.new("RGB", (width, height), (244, 246, 250))
    draw = ImageDraw.Draw(image)
    label = _font(18)
    axis = _font(16)

    for step in range(5):
        fraction = step / 4
        y = top + plot_h * (1 - fraction)
        draw.line((left, y, width - right, y), fill=(225, 230, 238), width=1)
        reading = ceiling * fraction
        draw.text((12, y - 10), f"{reading:.0f}", fill=(105, 115, 134), font=axis)

    coordinates: list[tuple[float, float]] = []
    last = len(points) - 1
    for index, value in enumerate(values):
        x = left + plot_w * (index / last)
        y = top + plot_h * (1 - value / ceiling)
        coordinates.append((x, y))

    fill = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fill_draw = ImageDraw.Draw(fill)
    polygon = coordinates + [(coordinates[-1][0], top + plot_h), (coordinates[0][0], top + plot_h)]
    fill_draw.polygon(polygon, fill=(244, 123, 32, 36))
    fill_draw.line(coordinates, fill=(244, 123, 32, 255), width=4)
    image = Image.alpha_composite(image.convert("RGBA"), fill).convert("RGB")
    draw = ImageDraw.Draw(image)

    ticks = {0, last // 2, last}
    for index in ticks:
        moment = points[index].time
        x = left + plot_w * (index / last)
        draw.text(
            (x - 24, height - bottom + 16),
            moment.strftime("%H:%M"),
            fill=(105, 115, 134),
            font=label,
        )
    draw.text((left, 4), "PM2.5 (µg/m³)", fill=(105, 115, 134), font=axis)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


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
    coords = _coordinates(points)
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


def compose_map(
    points: list[SensorReadingPoint],
    tiles: dict[tuple[int, int, int], bytes] | None = None,
    *,
    width: int = MAP_WIDTH,
    height: int = MAP_HEIGHT,
) -> bytes | None:
    """Draw the route on OpenStreetMap tiles, or on a plain ground if tiles are missing."""
    plan = plan_map(points, width=width, height=height)
    coords = _coordinates(points)
    if plan is None or not coords:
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

    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    pixels: list[tuple[float, float]] = []
    readings: list[float] = []
    for lat, lon, pm in coords:
        x, y = _project(lat, lon, plan.zoom)
        pixels.append(((x - plan.origin_x) * TILE, (y - plan.origin_y) * TILE))
        readings.append(pm)
    if len(pixels) >= 2:
        draw.line(pixels, fill=(1, 19, 67, 90), width=4)
    for (x, y), pm in zip(pixels, readings, strict=True):
        radius = 6
        colour = band_colour(pm)
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=(*colour, 242),
            outline=(255, 255, 255, 255),
            width=2,
        )
    flattened = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    credit = ImageDraw.Draw(flattened)
    credit.text((14, plan.height - 26), "© OpenStreetMap", fill=(1, 19, 67), font=_font(16))
    output = io.BytesIO()
    flattened.save(output, format="PNG")
    return output.getvalue()


async def load_assets(
    facts: BriefFactsOut,
) -> tuple[dict[str, bytes], dict[int, bytes]]:
    """Download photos and render one route map per sensor. Failures are skipped."""
    from app.modules.media import s3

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
            *(_load_image(client, s3, url, photo_slots) for url in image_urls(facts))
        )
        maps = await _load_maps(client, facts.air_quality.sensors)
    images = {url: data for url, data in loaded if data is not None}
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


async def _load_maps(
    client: httpx.AsyncClient, sensors: list[SensorFacts]
) -> dict[int, bytes]:
    rendered = await asyncio.gather(*(_load_map(client, sensor) for sensor in sensors))
    return {session_id: png for session_id, png in rendered if png is not None}


async def _load_map(
    client: httpx.AsyncClient, sensor: SensorFacts
) -> tuple[int, bytes | None]:
    points = [point for point in sensor.readings if _coordinates([point])]
    plan = plan_map(points)
    if plan is None:
        return sensor.session_id, None
    tiles = await _fetch_tiles(client, plan)
    png = await run_in_threadpool(compose_map, points, tiles)
    return sensor.session_id, png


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
