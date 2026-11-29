"""
Cityzens app (Spotteron) observations for the Scoping view: the positive and
negative features people tagged around a city over the last 24 months.

Observations are picked by where they were spotted (inside the city's box,
through the ix_spotteron_api_point index), not by the `city` text, which is
"Unknown" on some rows and does not always match the Scoping keys.
Observations with no positive or negative feature are left out: the view
only shows them through a feature filter.
"""

from __future__ import annotations

import calendar
import datetime
import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.run import Run
from app.models.spotteron import SpotteronApi, observation_point
from app.modules.runs.brief_facts import parse_pg_text_array, spotteron_image_url
from app.modules.scoping.cities import City
from app.modules.scoping.schemas import (
    ObservationRunOut,
    ObservationSideOut,
    ScopingFeatureOut,
    ScopingObservationDetailOut,
    ScopingObservationOut,
    ScopingObservationsOut,
)

WINDOW_MONTHS = 24
MAX_DESCRIPTION = 400
PUBLISHED_RUN_STATUSES = ("publish", "published", "approved")
# Spotteron media paths look like "000067/2025/01/12/bijndt6w…". The import
# writes placeholders such as '"No gallery ID found for root_id 1071485"'
# where a gallery was missing; those are not files.
_MEDIA_PATH = re.compile(r"^[\w./-]+$")


def months_before(day: datetime.date, months: int) -> datetime.date:
    """The same day `months` earlier, or the month's last day when it has fewer days."""
    year, month0 = divmod(day.year * 12 + (day.month - 1) - months, 12)
    month = month0 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def feature_key(tag: str) -> str:
    """'Construction/Dust ', 'construction / dust' -> 'construction / dust'."""
    spaced = " / ".join(part.strip() for part in tag.split("/"))
    return " ".join(spaced.lower().split())


def feature_label(key: str) -> str:
    return key[:1].upper() + key[1:]


def _keys(raw: str | None) -> list[str]:
    keys: list[str] = []
    for tag in parse_pg_text_array(raw):
        key = feature_key(tag)
        if key and key not in keys:
            keys.append(key)
    return keys


def _features(counter: Counter[str]) -> list[ScopingFeatureOut]:
    return [
        ScopingFeatureOut(key=key, label=feature_label(key), count=count)
        for key, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def summarise(city: City, since: datetime.date, rows: Iterable[Any]) -> ScopingObservationsOut:
    """Turn spotteron_api rows into the Scoping payload."""
    positive_counts: Counter[str] = Counter()
    negative_counts: Counter[str] = Counter()
    observations: list[ScopingObservationOut] = []
    for row in rows:
        if row.latitude is None or row.longitude is None:
            continue
        positive = _keys(row.positive_features_spot)
        negative = _keys(row.negative_features_spot)
        if not positive and not negative:
            continue
        positive_counts.update(positive)
        negative_counts.update(negative)
        image = spotteron_image_url(row.image)
        if image is None:
            image = next((url for url in map(spotteron_image_url, row.images_path or []) if url), None)
        description = (row.description or "").strip() or None
        if description and len(description) > MAX_DESCRIPTION:
            description = description[: MAX_DESCRIPTION - 1].rstrip() + "…"
        observations.append(
            ScopingObservationOut(
                id=row.root_id,
                lat=round(float(row.latitude), 6),
                lon=round(float(row.longitude), 6),
                spotted_at=row.spotted_at,
                description=description,
                image_url=image,
                positive=positive,
                negative=negative,
            )
        )
    return ScopingObservationsOut(
        city=city.key,
        since=since,
        positive_features=_features(positive_counts),
        negative_features=_features(negative_counts),
        observations=observations,
    )


async def observations_in(
    db: AsyncSession, city: City, *, today: datetime.date | None = None
) -> ScopingObservationsOut:
    since = months_before(today or datetime.date.today(), WINDOW_MONTHS)
    min_lon, min_lat, max_lon, max_lat = city.bbox
    box = func.ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, literal_column("4326"))
    rows = (
        await db.execute(
            select(
                SpotteronApi.root_id,
                SpotteronApi.latitude,
                SpotteronApi.longitude,
                SpotteronApi.spotted_at,
                SpotteronApi.description,
                SpotteronApi.image,
                SpotteronApi.images_path,
                SpotteronApi.positive_features_spot,
                SpotteronApi.negative_features_spot,
            )
            .where(
                func.ST_Intersects(observation_point(), box),
                SpotteronApi.spotted_at >= datetime.datetime.combine(since, datetime.time()),
                or_(
                    SpotteronApi.positive_features_spot.is_not(None),
                    SpotteronApi.negative_features_spot.is_not(None),
                ),
            )
            .order_by(SpotteronApi.spotted_at.desc())
        )
    ).all()
    return summarise(city, since, rows)


def media_urls(paths: Iterable[str | None]) -> list[str]:
    """Spotteron media paths as URLs, without placeholders or repeats."""
    out: list[str] = []
    for path in paths:
        value = (path or "").strip()
        if not value:
            continue
        if not value.startswith(("http://", "https://")) and not _MEDIA_PATH.match(value):
            continue
        url = spotteron_image_url(value)
        if url and url not in out:
            out.append(url)
    return out


def _labels(raw: str | None) -> list[str]:
    out: list[str] = []
    for tag in parse_pg_text_array(raw):
        label = " ".join(tag.split())
        if label and label.lower() not in (seen.lower() for seen in out):
            out.append(label)
    return out


def _note(value: str | None) -> str | None:
    return (value or "").strip() or None


def observation_detail(row: Any, run: Any | None) -> ScopingObservationDetailOut:
    """One spotteron_api row (and its published run, if any) for the side panel."""
    return ScopingObservationDetailOut(
        id=row.root_id,
        lat=round(float(row.latitude), 6),
        lon=round(float(row.longitude), 6),
        spotted_at=row.spotted_at,
        observation_type=_note(row.observation_type_on_the_move),
        description=_note(row.description),
        photos=media_urls([row.image, *(row.images_path or [])]),
        voice_notes=media_urls(row.audios_path or []),
        positive=ObservationSideOut(
            features=[feature_label(key) for key in _keys(row.positive_features_spot)],
            aspects=_labels(row.positive_aspects_of_feature),
            note=_note(row.positive_feature_aspect_description_text),
        ),
        negative=ObservationSideOut(
            features=[feature_label(key) for key in _keys(row.negative_features_spot)],
            aspects=_labels(row.negative_aspects_feature),
            note=_note(row.negative_aspects_feature_description_text),
        ),
        run=(
            ObservationRunOut(id=run.id, name=run.run_name, date=run.date, public_slug=run.public_slug)
            if run is not None and run.public_slug
            else None
        ),
    )


async def get_observation(db: AsyncSession, observation_id: int) -> ScopingObservationDetailOut:
    row = await db.get(SpotteronApi, observation_id)
    if row is None or row.latitude is None or row.longitude is None:
        raise NotFoundError("Observation not found.")
    run = None
    if row.run_id is not None:
        run = (
            await db.execute(
                select(Run).where(Run.id == row.run_id, Run.cct_status.in_(PUBLISHED_RUN_STATUSES))
            )
        ).scalar_one_or_none()
    return observation_detail(row, run)
