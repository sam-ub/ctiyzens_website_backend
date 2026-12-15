"""
Clients for the open air-quality networks used for Scoping.

Both are read server-side so the API keys never reach the browser, and both
are turned into the same shape: a `RawSensor` with one PM2.5 value per day.

- OpenAQ v3 (https://docs.openaq.org): government / reference monitors and
  other networks it collects, read through OpenAQ's Python SDK, which paces
  requests from OpenAQ's rate-limit headers (free keys: 60 a minute, 2,000 an
  hour). Requests go out one at a time and a refusal is never retried.
- AirQo (https://platform.airqo.net/docs/api): calibrated low-cost sensors.
  Token as the `token` query parameter. Daily history comes from the
  analytics data-download endpoint, which needs AirQo's Standard plan; without
  it the sensors are still listed, with a note that history is unavailable.

Response shapes are read defensively: a missing field drops that one value,
never the whole city.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import math
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from openaq import (
    ApiKeyMissingError,
    ForbiddenError,
    HTTPRateLimitError,
    NotAuthorizedError,
    RateLimitError,
)
from openaq import OpenAQ as OpenAQClient

from app.core.config import settings
from app.modules.scoping.cities import City

logger = logging.getLogger(__name__)

AIRQO_BASE = "https://api.airqo.net"
TIMEOUT = httpx.Timeout(45.0, connect=10.0)
MAX_SENSORS_PER_NETWORK = 60


class ProviderError(RuntimeError):
    """A network could not be read. The message is safe to show staff."""


@dataclass
class RawSensor:
    network: str  # "openaq" | "airqo"
    external_id: str
    name: str
    lat: float
    lon: float
    kind: str  # "reference" | "low-cost"
    provider: str
    last_seen: str | None = None
    #: ISO date -> daily mean PM2.5 (µg/m³)
    days: dict[str, float] = field(default_factory=dict)


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or number < 0 or number > 1000:  # missing or impossible
        return None
    return round(number, 1)


def _coord(value: Any, limit: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if -limit <= number <= limit else None


def _today() -> datetime.date:
    return datetime.datetime.now(datetime.UTC).date()


# ---------------------------------------------------------------- OpenAQ


# ---------------------------------------------------------------- OpenAQ

#: Free keys allow 60 requests a minute and 2,000 an hour. The SDK keeps under
#: the minute limit by reading OpenAQ's rate-limit headers; this caps the hour,
#: with room to spare.
OPENAQ_HOURLY_BUDGET = 1800
#: OpenAQ sensors read per city. Each costs one history request.
OPENAQ_MAX_SENSORS = 30

# One SDK client per key for the whole process, used by one call at a time, so
# its count of requests left (from OpenAQ's headers) is always right.
_sdk_lock = threading.Lock()
_sdk_clients: dict[str, OpenAQClient] = {}
_sdk_calls: deque[float] = deque()


def _sdk_client(key: str) -> OpenAQClient:
    client = _sdk_clients.get(key)
    if client is None:
        # auto_wait: when the minute's allowance is used up, wait for the reset
        # instead of sending a request that would be refused.
        client = _sdk_clients[key] = OpenAQClient(api_key=key, auto_wait=True)
    return client


def _spend_hourly_budget() -> None:
    now = time.monotonic()
    while _sdk_calls and now - _sdk_calls[0] > 3600:
        _sdk_calls.popleft()
    if len(_sdk_calls) >= OPENAQ_HOURLY_BUDGET:
        raise ProviderError("OpenAQ's hourly allowance is used up: try again later.")
    _sdk_calls.append(now)


def _openaq_error(exc: Exception) -> ProviderError:
    """The SDK's exceptions as messages staff can act on. Never retried."""

    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, ApiKeyMissingError):
        return ProviderError("OPENAQ_API is not set to a valid OpenAQ key.")
    if isinstance(exc, (NotAuthorizedError, ForbiddenError)):
        return ProviderError("OpenAQ refused the API key (check OPENAQ_API).")
    if isinstance(exc, (HTTPRateLimitError, RateLimitError)):
        return ProviderError("OpenAQ rate limit: try again in a minute.")
    return ProviderError(f"OpenAQ could not be read ({type(exc).__name__}).")


def _openaq_pm25_sensor(loc: dict) -> RawSensor | None:
    """A fixed OpenAQ location's PM2.5 sensor, or None (mobile, no PM2.5, no position).

    ``loc`` is one SDK location as ``.dict()`` gives it (snake_case keys).
    """
    if loc.get("is_mobile"):
        return None
    coords = loc.get("coordinates") or {}
    lat, lon = _coord(coords.get("latitude"), 90), _coord(coords.get("longitude"), 180)
    if lat is None or lon is None:
        return None
    pm25 = next(
        (
            s
            for s in loc.get("sensors") or []
            if ((s.get("parameter") or {}).get("name") or "").lower() in ("pm25", "pm2.5")
        ),
        None,
    )
    if pm25 is None or pm25.get("id") is None:
        return None
    last = ((loc.get("datetime_last") or {}).get("utc") or "")[:10]
    return RawSensor(
        network="openaq",
        external_id=str(pm25["id"]),
        name=(loc.get("name") or f"OpenAQ {loc.get('id')}").strip(),
        lat=float(lat),
        lon=float(lon),
        kind="reference" if loc.get("is_monitor") else "low-cost",
        provider=((loc.get("provider") or {}).get("name") or "OpenAQ").strip(),
        last_seen=last or None,
    )


def _period_start(row: dict) -> dict:
    return ((row.get("period") or {}).get("datetime_from")) or {}


class OpenAQ:
    """OpenAQ through its official Python SDK (https://python.openaq.org).

    The SDK paces requests from OpenAQ's rate-limit headers, as OpenAQ asks.
    It is synchronous, so each call runs in a worker thread, one at a time.
    A refused request (401, 403, 429...) is reported, never retried.
    """

    def __init__(self, key: str | None = None, client: OpenAQClient | None = None) -> None:
        self.key = key if key is not None else settings.OPENAQ_API
        self._client = client  # tests pass an SDK client with a fake transport

    @property
    def configured(self) -> bool:
        return bool(self.key)

    async def _call(self, request: Callable[[OpenAQClient], Any]) -> dict:
        """Run one SDK request and return its response as plain data."""

        if not self.configured:
            raise ProviderError("OPENAQ_API is not set.")

        def run() -> dict:
            with _sdk_lock:
                _spend_hourly_budget()
                client = self._client or _sdk_client(self.key)
                return request(client).dict()

        try:
            return await asyncio.to_thread(run)
        except Exception as exc:  # every SDK failure becomes a ProviderError
            raise _openaq_error(exc) from exc

    async def sensors(self, city: City, days_back: int = 365) -> list[RawSensor]:
        oldest = _today() - datetime.timedelta(days=days_back)
        bbox = tuple(round(v, 4) for v in city.bbox)
        found = await self._call(lambda c: c.locations.list(bbox=bbox, limit=1000))
        sensors: list[RawSensor] = []
        for loc in found.get("results") or []:
            sensor = _openaq_pm25_sensor(loc)
            if sensor is None:
                continue
            if sensor.last_seen and sensor.last_seen < oldest.isoformat():
                continue  # nothing in the window we show
            sensors.append(sensor)
        # Reference monitors first, then the most recently active.
        sensors.sort(key=lambda s: s.last_seen or "", reverse=True)
        sensors.sort(key=lambda s: s.kind != "reference")
        sensors = sensors[:OPENAQ_MAX_SENSORS]
        # One after another: the calls are serialised anyway, and this keeps
        # worker threads free instead of queueing them all on the lock.
        for sensor in sensors:
            await self._fill_days(sensor, oldest)
        return [s for s in sensors if s.days]

    async def _fill_days(self, sensor: RawSensor, oldest: datetime.date) -> None:
        end = _today() + datetime.timedelta(days=1)
        try:
            data = await self._call(
                lambda c: c.measurements.list(
                    int(sensor.external_id), data="days", date_from=oldest, date_to=end, limit=1000
                )
            )
        except ProviderError as exc:
            logger.warning("OpenAQ days failed for sensor %s: %s", sensor.external_id, exc)
            return
        for row in data.get("results") or []:
            start = _period_start(row)
            stamp = start.get("local") or start.get("utc")
            value = _num(row.get("value"))
            if stamp and value is not None:
                sensor.days[stamp[:10]] = value

    async def near(
        self, lat: float, lon: float, radius_m: int
    ) -> tuple[list[RawSensor], datetime.timedelta | None]:
        """Fixed PM2.5 sensors within `radius_m` (OpenAQ caps it at 25 km) of a point.

        Also returns the area's UTC offset, read from OpenAQ's own local
        timestamps, so readings can be lined up with local clock times.
        """
        point = (round(lat, 4), round(lon, 4))
        radius = min(max(int(radius_m), 1), 25_000)
        found = await self._call(lambda c: c.locations.list(coordinates=point, radius=radius, limit=1000))
        sensors: list[RawSensor] = []
        offset: datetime.timedelta | None = None
        for loc in found.get("results") or []:
            last = loc.get("datetime_last") or {}
            if offset is None and last.get("local"):
                try:
                    offset = datetime.datetime.fromisoformat(str(last["local"]).replace("Z", "+00:00")).utcoffset()
                except ValueError:
                    pass
            sensor = _openaq_pm25_sensor(loc)
            if sensor is not None:
                sensors.append(sensor)
        return sensors[:OPENAQ_MAX_SENSORS], offset

    async def hourly(
        self, sensor_id: str, start: datetime.datetime, end: datetime.datetime
    ) -> dict[datetime.datetime, float]:
        """Hourly PM2.5 for one sensor between two UTC times: {UTC hour start: value}."""
        start_s = start.strftime("%Y-%m-%dT%H:%M:%SZ")
        end_s = end.strftime("%Y-%m-%dT%H:%M:%SZ")
        data = await self._call(
            lambda c: c.measurements.list(
                int(sensor_id), data="hours", datetime_from=start_s, datetime_to=end_s, limit=100
            )
        )
        out: dict[datetime.datetime, float] = {}
        for row in data.get("results") or []:
            frm = _period_start(row)
            when = _utc_hour(str(frm.get("utc") or frm.get("local") or ""))
            value = _num(row.get("value"))
            if when is not None and value is not None:
                out[when] = value
        return out

    async def hour_of_day(self, sensor_id: str, days_back: int = 90) -> list[float | None]:
        start = f"{(_today() - datetime.timedelta(days=days_back)).isoformat()}T00:00:00Z"
        end = f"{(_today() + datetime.timedelta(days=1)).isoformat()}T00:00:00Z"
        data = await self._call(
            lambda c: c.measurements.list(
                int(sensor_id), data="hours", rollup="hourofday", datetime_from=start, datetime_to=end, limit=24
            )
        )
        hours: list[float | None] = [None] * 24
        for index, row in enumerate(data.get("results") or []):
            # The hour is the row's period label when it is a number, else its position.
            label = str((row.get("period") or {}).get("label") or "")
            hour = int(label) if label.isdigit() else index
            if 0 <= hour < 24:
                hours[hour] = _num(row.get("value"))
        return hours


# ---------------------------------------------------------------- AirQo


def _find_list(payload: Any, keys: tuple[str, ...]) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    return []


#: AirQo allows 10 requests a minute per client: one every 6.5 s keeps under it.
AIRQO_PAUSE = 6.5
#: History is asked for in pieces of this many days (AirQo's maximum is 365)...
AIRQO_CHUNK_DAYS = 92
#: ...and for this many devices at a time, so no single request is huge.
AIRQO_DEVICE_BATCH = 20

# The next moment an AirQo request may go out, shared by the whole process so
# two cities building at once still stay under AirQo's limit.
_airqo_next_slot = 0.0
_sleep = asyncio.sleep  # swapped in tests, so pacing can be checked without waiting


async def _airqo_slot(pause: float) -> None:
    """Wait for this request's turn. Reads and books the slot without awaiting
    in between, so concurrent callers on the event loop never share a slot."""
    global _airqo_next_slot
    now = time.monotonic()
    wait = max(0.0, _airqo_next_slot - now)
    _airqo_next_slot = max(now, _airqo_next_slot) + pause
    if wait:
        await _sleep(wait)


def _airqo_message(response: httpx.Response) -> str:
    """AirQo's own explanation of an error, short and safe enough for a staff note."""
    text = response.text.strip()
    if text.startswith("<"):
        # An HTML error page: its title says enough ("500 - Internal Server Error").
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        message = " ".join(title.group(1).split()) if title else "AirQo's server returned an error page"
    else:
        message = text
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            for key in ("message", "error", "errors", "detail"):
                if payload.get(key):
                    message = str(payload[key])
                    break
    # Never echo a token back, even if AirQo quotes the request.
    message = re.sub(r"(token=)[^&\s\"']+", r"\1***", message, flags=re.IGNORECASE)
    return message[:200]


def _site_devices(raw: Any) -> list[dict]:
    """A site's `devices` field as a list of device objects, whatever its shape:
    a list, one device object, or an object keyed by device."""
    if isinstance(raw, list):
        return [d for d in raw if isinstance(d, dict)]
    if isinstance(raw, dict):
        if any(key in raw for key in ("name", "_id", "long_name")):
            return [raw]
        return [d for d in raw.values() if isinstance(d, dict)]
    return []


def _windows(start: datetime.datetime, end: datetime.datetime, days: int):
    """[start, end) cut into consecutive windows of at most `days` days."""
    step = datetime.timedelta(days=days)
    while start < end:
        yield start, min(start + step, end)
        start += step


class AirQo:
    def __init__(self, token: str | None = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.token = token if token is not None else settings.AIRQO_API
        self.transport = transport
        self.pause = AIRQO_PAUSE  # seconds between AirQo requests: 10 a minute

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=AIRQO_BASE, timeout=TIMEOUT, transport=self.transport)

    async def sensors(self, city: City, days_back: int = 365) -> tuple[list[RawSensor], str | None]:
        """Sites near the city, with daily history when the plan allows it.

        Returns the sensors and a note for staff when history is missing.
        """
        if not self.configured:
            raise ProviderError("AIRQO_API is not set.")
        async with self._client() as http:
            by_site, names, devices = await self._sites(http, city.lat, city.lon, city.radius_km)
            if not by_site:
                return [], None
            note = await self._fill_days(http, by_site, names, devices, days_back)
        return list(by_site.values()), note

    async def hourly(
        self,
        lat: float,
        lon: float,
        radius_km: float,
        start: datetime.datetime,
        end: datetime.datetime,
    ) -> tuple[list[RawSensor], dict[str, dict[datetime.datetime, float]], str | None]:
        """Sites within `radius_km` of a point, with hourly PM2.5 between two UTC times.

        Returns the sites, site id -> {UTC hour start: value}, and a note when
        the readings could not be read.
        """
        if not self.configured:
            raise ProviderError("AIRQO_API is not set.")
        async with self._client() as http:
            by_site, names, devices = await self._sites(http, lat, lon, max(1, math.ceil(radius_km)))
            if not by_site:
                return [], {}, None
            rows, note = await self._download(http, devices, start, end, "hourly")
        hours: dict[str, dict[datetime.datetime, list[float]]] = {}
        for site, stamp, value in _airqo_values(rows, by_site, names):
            when = _utc_hour(stamp)
            if when is not None:
                hours.setdefault(site, {}).setdefault(when, []).append(value)
        means = {
            site: {when: round(sum(v) / len(v), 1) for when, v in by_hour.items()}
            for site, by_hour in hours.items()
        }
        return list(by_site.values()), means, note

    async def _sites(
        self, http: httpx.AsyncClient, lat: float, lon: float, radius_km: float
    ) -> tuple[dict[str, RawSensor], dict[str, str], list[str]]:
        """AirQo sites near a point, lower-cased site / device names -> site id,
        and the devices' names as AirQo spells them.

        History is asked for by device name (AirQo's documented way) and its
        rows carry `site_name` and `device_name`, not ids, so the names are
        what they are matched back with.
        """
        await _airqo_slot(self.pause)
        response = await http.get(
            "/api/v2/devices/sites/nearest",
            params={"token": self.token, "latitude": lat, "longitude": lon, "radius": radius_km, "limit": 80},
        )
        if response.status_code in (401, 403):
            raise ProviderError("AirQo refused the token (check AIRQO_API).")
        if response.status_code >= 400:
            raise ProviderError(f"AirQo answered {response.status_code} for its site list.")
        sites = _find_list(response.json(), ("sites", "data", "results", "nearest_sites"))

        by_site: dict[str, RawSensor] = {}
        names: dict[str, str] = {}
        devices: list[str] = []
        for site in sites[:MAX_SENSORS_PER_NETWORK]:
            site_id = str(site.get("_id") or site.get("site_id") or site.get("id") or "")
            site_lat = _coord(site.get("latitude", site.get("approximate_latitude")), 90)
            site_lon = _coord(site.get("longitude", site.get("approximate_longitude")), 180)
            if not site_id or site_lat is None or site_lon is None:
                continue
            by_site[site_id] = RawSensor(
                network="airqo",
                external_id=site_id,
                name=(site.get("formatted_name") or site.get("long_name") or site.get("name") or "AirQo site").strip(),
                lat=float(site_lat),
                lon=float(site_lon),
                kind="low-cost",
                provider="AirQo",
            )
            for key in ("formatted_name", "long_name", "name", "search_name", "location_name", "generated_name"):
                if isinstance(site.get(key), str) and site[key].strip():
                    names.setdefault(site[key].strip().lower(), site_id)
            # The devices installed at the site. AirQo has sent this as a list,
            # and since Nov 2026 as a single object (one site per row).
            for device in _site_devices(site.get("devices")):
                for key in ("name", "long_name", "_id"):
                    if isinstance(device.get(key), str) and device[key].strip():
                        names[device[key].strip().lower()] = site_id
                device_name = device.get("name")
                if isinstance(device_name, str) and device_name.strip() and device_name.strip() not in devices:
                    devices.append(device_name.strip())
        return by_site, names, devices

    async def _download(
        self,
        http: httpx.AsyncClient,
        devices: list[str],
        start: datetime.datetime,
        end: datetime.datetime,
        frequency: str,
    ) -> tuple[list[dict], str | None]:
        """PM2.5 rows for these devices between two UTC times.

        Asked for by `device_names`, as AirQo documents, in windows of at most
        AIRQO_CHUNK_DAYS days and AIRQO_DEVICE_BATCH devices, one request per
        slot so AirQo's 10-a-minute limit holds. A piece AirQo fails on (5xx)
        is skipped, not retried, and the others are still read. Returns the
        rows read and, when any piece failed, a note with AirQo's reason.
        """
        if not devices:
            return [], "AirQo lists no devices at these sites, so there is no history to show."
        rows: list[dict] = []
        pieces = 0
        failed: list[tuple[int, str]] = []
        for batch_at in range(0, len(devices), AIRQO_DEVICE_BATCH):
            batch = devices[batch_at : batch_at + AIRQO_DEVICE_BATCH]
            for window_start, window_end in _windows(start, end, AIRQO_CHUNK_DAYS):
                body: dict[str, Any] = {
                    "startDateTime": window_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "endDateTime": window_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "network": "airqo",
                    "datatype": "calibrated",
                    "downloadType": "json",
                    "frequency": frequency,
                    "device_names": batch,
                    "pollutants": ["pm2_5"],
                    "metaDataFields": ["latitude", "longitude"],
                }
                pieces += 1
                for _page in range(20):
                    await _airqo_slot(self.pause)
                    response = await http.post(
                        "/api/v3/public/analytics/data-download", params={"token": self.token}, json=body
                    )
                    if response.status_code in (401, 402, 403):
                        return rows, "AirQo: history needs AirQo's Standard plan, so only locations are shown."
                    if response.status_code >= 400:
                        logger.warning(
                            "AirQo data-download answered %s for %s to %s (%d devices): %s",
                            response.status_code, body["startDateTime"], body["endDateTime"], len(batch),
                            response.text[:1000],
                        )
                        failed.append((response.status_code, _airqo_message(response)))
                        if response.status_code < 500:
                            # Our request is wrong, so the other pieces would be too.
                            return rows, f"AirQo history could not be read ({response.status_code}): {failed[-1][1]}"
                        break  # skip this piece, read the next
                    payload = response.json()
                    rows.extend(_find_list(payload, ("data", "results", "measurements")))
                    meta = payload.get("metadata") if isinstance(payload, dict) else None
                    if not (isinstance(meta, dict) and meta.get("has_more") and meta.get("next")):
                        break
                    body["cursor"] = meta["next"]
        if failed:
            status, reason = failed[0]
            return rows, f"AirQo history could not be read for {len(failed)} of {pieces} requests ({status}): {reason}."
        return rows, None

    async def _fill_days(
        self,
        http: httpx.AsyncClient,
        by_site: dict[str, RawSensor],
        names: dict[str, str],
        devices: list[str],
        days_back: int,
    ) -> str | None:
        end = datetime.datetime.now(datetime.UTC).replace(minute=0, second=0, microsecond=0)
        start = end - datetime.timedelta(days=min(days_back, 365))
        rows, note = await self._download(http, devices, start, end, "daily")
        if note and not rows:
            return note
        # A site with several devices gets their mean for the day.
        values: dict[tuple[str, str], list[float]] = {}
        for site, stamp, value in _airqo_values(rows, by_site, names):
            if stamp[:10]:
                values.setdefault((site, stamp[:10]), []).append(value)
        for (site, day), readings in values.items():
            by_site[site].days[day] = round(sum(readings) / len(readings), 1)
            by_site[site].last_seen = max(by_site[site].last_seen or "", day)
        if not any(s.days for s in by_site.values()):
            return note or "AirQo returned no daily values for these sites."
        # Some pieces failed but others arrived: show those, and say it is partial.
        return f"{note} The rest of the history is shown." if note else None


def _airqo_values(rows: list[dict], by_site: dict[str, RawSensor], names: dict[str, str]):
    """(site id, raw timestamp, PM2.5) for each AirQo row that matches a site."""

    def site_of(row: dict) -> str | None:
        if str(row.get("site_id") or "") in by_site:
            return str(row["site_id"])
        # The row's site comes first: it says where the reading was taken,
        # while a device may have moved to another site since.
        for key in ("site_name", "device_name", "device_id", "device"):
            found = names.get(str(row.get(key) or "").strip().lower())
            if found:
                return found
        return None

    for row in rows:
        # Calibrated when AirQo has it; newer sites come back with it empty,
        # so fall back to the plain value rather than dropping the reading.
        value = None
        for key in ("pm2_5_calibrated_value", "pm2_5"):
            raw = row.get(key)
            value = _num(raw.get("value") if isinstance(raw, dict) else raw)
            if value is not None:
                break
        stamp = str(row.get("datetime") or row.get("time") or "")
        site = site_of(row)
        if site is not None and value is not None and stamp:
            yield site, stamp, value


def _utc_hour(stamp: str) -> datetime.datetime | None:
    """'2026-10-20 09:00:00Z' / ISO with an offset -> that hour, in UTC, without tzinfo."""
    try:
        when = datetime.datetime.fromisoformat(stamp.strip().replace(" ", "T").replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is not None:
        when = when.astimezone(datetime.UTC).replace(tzinfo=None)
    return when.replace(minute=0, second=0, microsecond=0)
