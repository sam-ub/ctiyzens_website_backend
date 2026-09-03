"""Helpers that turn raw run / sensor / observation rows into a facts pack."""
from __future__ import annotations

from collections import Counter

from app.modules.runs.schemas import TagCount

AQI_BANDS: tuple[tuple[float, str], ...] = (
    (12.0, "Good"),
    (35.4, "Moderate"),
    (55.4, "Unhealthy for Sensitive Groups"),
    (150.4, "Unhealthy"),
    (250.4, "Very Unhealthy"),
)
SPOTTERON_MEDIA_BASE = "https://dl.spotteron.com/m/s/"
MAX_SNIPPETS = 8
MAX_TAGS = 8
MAX_PHOTOS = 5


def aqi_band(value: float | None) -> str | None:
    if value is None:
        return None
    for ceiling, label in AQI_BANDS:
        if value <= ceiling:
            return label
    return "Hazardous"


def parse_pg_text_array(value: str | None) -> list[str]:
    """Parse Spotteron's `{Traffic,"Waste management"}` tag strings."""
    if not value:
        return []
    inner = value.strip()
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1]
    if not inner:
        return []

    out: list[str] = []
    field = ""
    quoted = False
    i = 0
    while i < len(inner):
        char = inner[i]
        if quoted:
            if char == "\\" and i + 1 < len(inner):
                field += inner[i + 1]
                i += 2
                continue
            if char == '"':
                quoted = False
            else:
                field += char
        elif char == '"':
            quoted = True
        elif char == ",":
            out.append(field)
            field = ""
        else:
            field += char
        i += 1
    out.append(field)
    return [item.strip() for item in out if item.strip()]


def count_tags(values: list[str | None], *, limit: int = MAX_TAGS) -> list[TagCount]:
    counter: Counter[str] = Counter()
    for raw in values:
        for tag in parse_pg_text_array(raw):
            counter[tag] += 1
    return [
        TagCount(label=label, count=count)
        for label, count in counter.most_common(limit)
    ]


def rounded(value: float | None, digits: int = 1) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def display_name(first: str | None, last: str | None) -> str | None:
    name = " ".join(part for part in (first, last) if part)
    return name or None


def spotteron_image_url(path: str | None) -> str | None:
    if not path:
        return None
    if path.startswith(("http://", "https://")):
        return path
    return f"{SPOTTERON_MEDIA_BASE}{path.lstrip('/')}"
