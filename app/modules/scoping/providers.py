"""
Clients for the open air-quality networks used for Scoping.

Both are read server-side so the API keys never reach the browser, and both
are turned into the same shape: a `RawSensor` with one PM2.5 value per day.

- OpenAQ v3 (https://docs.openaq.org): government / reference monitors and
  other networks it collects. Key in the `X-API-Key` header. Free keys allow
  60 requests a minute, so requests go out a few at a time and back off on 429.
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
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings
from app.modules.scoping.cities import City

logger = logging.getLogger(__name__)

OPENAQ_BASE = "https://api.openaq.org"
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


def _openaq_pm25_sensor(loc: dict) -> RawSensor | None:
    """A fixed OpenAQ location's PM2.5 sensor, or None (mobile, no PM2.5, no position)."""
    if loc.get("isMobile"):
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
    last = ((loc.get("datetimeLast") or {}).get("utc") or "")[:10]
    return RawSensor(
        network="openaq",
        external_id=str(pm25["id"]),
        name=(loc.get("name") or f"OpenAQ {loc.get('id')}").strip(),
        lat=float(lat),
        lon=float(lon),
        kind="reference" if loc.get("isMonitor") else "low-cost",
        provider=((loc.get("provider") or {}).get("name") or "OpenAQ").strip(),
        last_seen=last or None,
    )


class OpenAQ:
    def __init__(self, key: str | None = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.key = key if key is not None else settings.OPENAQ_API
        self.transport = transport
        self._gate = asyncio.Semaphore(4)

    @property
    def configured(self) -> bool:
        return bool(self.key)

    async def _get(self, http: httpx.AsyncClient, path: str, params: dict[str, Any]) -> dict:
        for attempt in range(4):
            async with self._gate:
                response = await http.get(path, params=params)
            if response.status_code == 429:
                wait = float(response.headers.get("x-ratelimit-reset") or 5)
                await asyncio.sleep(min(max(wait, 1.0), 30.0) + attempt)
                continue
            if response.status_code in (401, 403):
                raise ProviderError("OpenAQ refused the API key (check OPENAQ_API).")
            if response.status_code >= 400:
                raise ProviderError(f"OpenAQ answered {response.status_code} for {path}.")
            return response.json()
        raise ProviderError("OpenAQ rate limit: try again in a minute.")

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=OPENAQ_BASE, headers={"X-API-Key": self.key}, timeout=TIMEOUT, transport=self.transport
        )

    async def sensors(self, city: City, days_back: int = 365) -> list[RawSensor]:
        if not self.configured:
            raise ProviderError("OPENAQ_API is not set.")
        oldest = _today() - datetime.timedelta(days=days_back)
        async with self._client() as http:
            found = await self._get(
                http,
                "/v3/locations",
                {"bbox": ",".join(str(v) for v in city.bbox), "limit": 1000},
            )
            sensors: list[RawSensor] = []
            for loc in found.get("results") or []:
                sensor = _openaq_pm25_sensor(loc)
                if sensor is None:
                    continue
                if sensor.last_seen and sensor.last_seen < oldest.isoformat():
                    continue  # nothing in the window we show
                sensors.append(sensor)
            sensors = sensors[:MAX_SENSORS_PER_NETWORK]
            await asyncio.gather(*(self._fill_days(http, s, oldest) for s in sensors))
        return [s for s in sensors if s.days]

    async def _fill_days(self, http: httpx.AsyncClient, sensor: RawSensor, oldest: datetime.date) -> None:
        start = oldest.isoformat()
        end = (_today() + datetime.timedelta(days=1)).isoformat()
        try:
            data = await self._get(
                http,
                f"/v3/sensors/{sensor.external_id}/days",
                # The docs use both spellings; unknown parameters are ignored.
                {"date_from": start, "date_to": end, "datetime_from": start, "datetime_to": end, "limit": 1000},
            )
        except ProviderError as exc:
            logger.warning("OpenAQ days failed for sensor %s: %s", sensor.external_id, exc)
            return
        for row in data.get("results") or []:
            period = row.get("period") or {}
            stamp = (period.get("datetimeFrom") or {}).get("local") or (period.get("datetimeFrom") or {}).get("utc")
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
        if not self.configured:
            raise ProviderError("OPENAQ_API is not set.")
        async with self._client() as http:
            found = await self._get(
                http,
                "/v3/locations",
                {"coordinates": f"{lat:.5f},{lon:.5f}", "radius": min(max(radius_m, 1), 25_000), "limit": 1000},
            )
        sensors: list[RawSensor] = []
        offset: datetime.timedelta | None = None
        for loc in found.get("results") or []:
            last = loc.get("datetimeLast") or {}
            if offset is None and last.get("local"):
                try:
                    offset = datetime.datetime.fromisoformat(str(last["local"]).replace("Z", "+00:00")).utcoffset()
                except ValueError:
                    pass
            sensor = _openaq_pm25_sensor(loc)
            if sensor is not None:
                sensors.append(sensor)
        return sensors[:MAX_SENSORS_PER_NETWORK], offset

    async def hourly(
        self, sensor_id: str, start: datetime.datetime, end: datetime.datetime
    ) -> dict[datetime.datetime, float]:
        """Hourly PM2.5 for one sensor between two UTC times: {UTC hour start: value}."""
        if not self.configured:
            raise ProviderError("OPENAQ_API is not set.")
        start_s = start.strftime("%Y-%m-%dT%H:%M:%SZ")
        end_s = end.strftime("%Y-%m-%dT%H:%M:%SZ")
        async with self._client() as http:
            data = await self._get(
                http,
                f"/v3/sensors/{sensor_id}/hours",
                {"datetime_from": start_s, "datetime_to": end_s, "date_from": start_s, "date_to": end_s, "limit": 100},
            )
        out: dict[datetime.datetime, float] = {}
        for row in data.get("results") or []:
            period = row.get("period") or {}
            frm = period.get("datetimeFrom") or {}
            when = _utc_hour(str(frm.get("utc") or frm.get("local") or ""))
            value = _num(row.get("value"))
            if when is not None and value is not None:
                out[when] = value
        return out

    async def hour_of_day(self, sensor_id: str, days_back: int = 90) -> list[float | None]:
        if not self.configured:
            raise ProviderError("OPENAQ_API is not set.")
        start = (_today() - datetime.timedelta(days=days_back)).isoformat()
        end = (_today() + datetime.timedelta(days=1)).isoformat()
        async with self._client() as http:
            data = await self._get(
                http,
                f"/v3/sensors/{sensor_id}/hours/hourofday",
                {"datetime_from": start, "datetime_to": end, "date_from": start, "date_to": end},
            )
        hours: list[float | None] = [None] * 24
        for index, row in enumerate(data.get("results") or []):
            factor = row.get("factor") or {}
            try:
                hour = int(factor.get("label", factor.get("order", index)))
            except (TypeError, ValueError):
                hour = index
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


class AirQo:
    def __init__(self, token: str | None = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.token = token if token is not None else settings.AIRQO_API
        self.transport = transport
        self.pause = 6.5  # seconds between history pages: 10 requests a minute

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
            by_site, names = await self._sites(http, city.lat, city.lon, city.radius_km)
            if not by_site:
                return [], None
            note = await self._fill_days(http, by_site, names, days_back)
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
            by_site, names = await self._sites(http, lat, lon, max(1, math.ceil(radius_km)))
            if not by_site:
                return [], {}, None
            rows, note = await self._download(http, by_site, start, end, "hourly")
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
    ) -> tuple[dict[str, RawSensor], dict[str, str]]:
        """AirQo sites near a point, and lower-cased site / device names -> site id.

        History rows carry `site_name` and `device_name`, not ids, so the names
        are what they are matched back with.
        """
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
            # Each site lists the devices installed there.
            for device in site.get("devices") or []:
                if not isinstance(device, dict):
                    continue
                for key in ("name", "long_name", "_id"):
                    if isinstance(device.get(key), str) and device[key].strip():
                        names[device[key].strip().lower()] = site_id
        return by_site, names

    async def _download(
        self,
        http: httpx.AsyncClient,
        by_site: dict[str, RawSensor],
        start: datetime.datetime,
        end: datetime.datetime,
        frequency: str,
    ) -> tuple[list[dict], str | None]:
        """PM2.5 rows for these sites (asked for by site id: AirQo's device list
        doesn't say which site a device is at). Returns the rows and a note when
        they could not be read."""
        body: dict[str, Any] = {
            "startDateTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDateTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "network": "airqo",
            "datatype": "calibrated",
            "downloadType": "json",
            "frequency": frequency,
            "sites": sorted(by_site),
            "pollutants": ["pm2_5"],
            "metaDataFields": ["latitude", "longitude"],
        }
        rows: list[dict] = []
        for _page in range(20):
            response = await http.post(
                "/api/v3/public/analytics/data-download", params={"token": self.token}, json=body
            )
            if response.status_code in (401, 402, 403):
                return rows, "AirQo: history needs AirQo's Standard plan, so only locations are shown."
            if response.status_code >= 400:
                logger.warning("AirQo data-download answered %s: %s", response.status_code, response.text[:300])
                return rows, f"AirQo history could not be read ({response.status_code})."
            payload = response.json()
            rows.extend(_find_list(payload, ("data", "results", "measurements")))
            meta = payload.get("metadata") if isinstance(payload, dict) else None
            if not (isinstance(meta, dict) and meta.get("has_more") and meta.get("next")):
                break
            body["cursor"] = meta["next"]
            await asyncio.sleep(self.pause)
        return rows, None

    async def _fill_days(
        self,
        http: httpx.AsyncClient,
        by_site: dict[str, RawSensor],
        names: dict[str, str],
        days_back: int,
    ) -> str | None:
        end = datetime.datetime.now(datetime.UTC).replace(minute=0, second=0, microsecond=0)
        start = end - datetime.timedelta(days=min(days_back, 365))
        rows, note = await self._download(http, by_site, start, end, "daily")
        if note:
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
            return "AirQo returned no daily values for these sites."
        return None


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
