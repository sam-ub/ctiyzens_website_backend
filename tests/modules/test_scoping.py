import asyncio
import json

import httpx
import pytest

from app.modules.scoping import service
from app.modules.scoping.cities import CITIES
from app.modules.scoping.providers import AirQo, OpenAQ, ProviderError, RawSensor

LAGOS = CITIES["lagos"]

# Without this the async tests below are never run (the project has no asyncio_mode=auto).
pytestmark = pytest.mark.asyncio


def _openaq_handler(calls):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, dict(request.url.params), request.headers.get("x-api-key")))
        path = request.url.path
        if path == "/v3/locations":
            return httpx.Response(200, json={"meta": {"found": 4}, "results": [
                {"id": 1, "name": "Lagos US Consulate", "isMobile": False, "isMonitor": True,
                 "coordinates": {"latitude": 6.43, "longitude": 3.42},
                 "provider": {"name": "AirNow"}, "datetimeLast": {"utc": "2026-11-19T10:00:00Z"},
                 "sensors": [{"id": 11, "parameter": {"name": "pm25"}}, {"id": 12, "parameter": {"name": "pm10"}}]},
                {"id": 2, "name": "Bus", "isMobile": True, "coordinates": {"latitude": 6.5, "longitude": 3.3},
                 "sensors": [{"id": 21, "parameter": {"name": "pm25"}}]},
                {"id": 3, "name": "Only NO2", "coordinates": {"latitude": 6.5, "longitude": 3.3},
                 "sensors": [{"id": 31, "parameter": {"name": "no2"}}]},
                {"id": 4, "name": "Gone quiet", "coordinates": {"latitude": 6.5, "longitude": 3.3},
                 "datetimeLast": {"utc": "2019-01-01T00:00:00Z"},
                 "sensors": [{"id": 41, "parameter": {"name": "pm25"}}]},
            ]})
        if path == "/v3/sensors/11/days":
            return httpx.Response(200, json={"results": [
                {"value": 40.04, "period": {"datetimeFrom": {"local": "2026-11-17T01:00:00+01:00"}}},
                {"value": "bad", "period": {"datetimeFrom": {"local": "2026-11-18T01:00:00+01:00"}}},
                {"value": 22.5, "period": {"datetimeFrom": {"utc": "2026-11-19T00:00:00Z"}}},
            ]})
        if path == "/v3/sensors/11/hours/hourofday":
            return httpx.Response(200, json={"results": [
                {"value": 30, "factor": {"label": "0"}}, {"value": 55.55, "factor": {"label": "8"}}]})
        return httpx.Response(404)
    return handle


async def test_openaq_reads_fixed_pm25_sensors_with_daily_values():
    calls = []
    client = OpenAQ(key="k", transport=httpx.MockTransport(_openaq_handler(calls)))
    sensors = await client.sensors(LAGOS)
    assert [s.external_id for s in sensors] == ["11"]
    sensor = sensors[0]
    assert sensor.kind == "reference" and sensor.provider == "AirNow"
    assert sensor.days == {"2026-11-17": 40.0, "2026-11-19": 22.5}
    assert calls[0][1]["bbox"] == "3.05,6.38,3.7,6.75"
    assert all(key == "k" for *_, key in calls)


async def test_openaq_hour_of_day_has_24_slots():
    client = OpenAQ(key="k", transport=httpx.MockTransport(_openaq_handler([])))
    hours = await client.hour_of_day("11")
    assert len(hours) == 24 and hours[0] == 30.0 and hours[8] == 55.5 and hours[3] is None


async def test_openaq_without_a_key_says_so():
    with pytest.raises(ProviderError, match="OPENAQ_API"):
        await OpenAQ(key="").sensors(LAGOS)


async def test_openaq_refused_key_is_reported():
    client = OpenAQ(key="bad", transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(ProviderError, match="refused"):
        await client.sensors(LAGOS)


def _airqo_handler(download_status=200):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("token") == "t"
        path = request.url.path
        # Shapes as AirQo returned them in Nov 2026: sites list their devices,
        # history is asked for by site and its rows carry names, not ids.
        if path == "/api/v2/devices/sites/nearest":
            return httpx.Response(200, json={"success": True, "sites": [
                {"_id": "s1", "name": "Ikeja", "latitude": -1.29, "longitude": -0.19,
                 "devices": [{"_id": "d1", "name": "aq_g5_118"}, {"_id": "d3", "name": "aq_g5_119"}]},
                {"_id": "s2", "formatted_name": "Apapa, Lagos", "approximate_latitude": 6.45, "approximate_longitude": 3.36},
            ]})
        if path == "/api/v3/public/analytics/data-download":
            body = json.loads(request.content)
            assert body["frequency"] == "daily" and body["sites"] == ["s1", "s2"]
            if download_status != 200:
                return httpx.Response(download_status, json={"message": "upgrade"})
            return httpx.Response(200, json={"data": [
                {"device_name": "aq_g5_118", "site_name": "Ikeja", "datetime": "2026-11-18 00:00:00Z", "pm2_5": 30, "pm2_5_calibrated_value": 30},
                {"device_name": "aq_g5_119", "site_name": "Ikeja", "datetime": "2026-11-18 00:00:00Z", "pm2_5": 36.6},
                {"device_name": "unknown", "site_name": "Apapa, Lagos", "datetime": "2026-11-18 00:00:00Z", "pm2_5": 61},
            ], "metadata": {"has_more": False}})
        return httpx.Response(404)
    return handle


async def test_airqo_sites_get_daily_history():
    client = AirQo(token="t", transport=httpx.MockTransport(_airqo_handler()))
    sensors, note = await client.sensors(LAGOS)
    assert note is None
    by_id = {s.external_id: s for s in sensors}
    assert by_id["s1"].days == {"2026-11-18": 33.3}  # two devices at one site: their mean
    assert by_id["s2"].days == {"2026-11-18": 61.0} and by_id["s2"].name == "Apapa, Lagos"  # matched by site name
    assert all(s.kind == "low-cost" for s in sensors)
    assert (by_id["s1"].lat, by_id["s1"].lon) == (-1.29, -0.19)  # southern / western hemispheres


async def test_airqo_without_the_paid_plan_still_lists_sites():
    client = AirQo(token="t", transport=httpx.MockTransport(_airqo_handler(download_status=403)))
    sensors, note = await client.sensors(LAGOS)
    assert len(sensors) == 2 and not any(s.days for s in sensors)
    assert "Standard plan" in note


async def test_one_network_failing_does_not_hide_the_other(monkeypatch):
    async def openaq_sensors(self, city, days_back=365):
        return [RawSensor("openaq", "11", "Consulate", 6.4, 3.4, "reference", "AirNow", None, {"2026-11-18": 20.0})]

    async def airqo_sensors(self, city, days_back=365):
        raise ProviderError("AirQo refused the token (check AIRQO_API).")

    monkeypatch.setattr(OpenAQ, "sensors", openaq_sensors)
    monkeypatch.setattr(AirQo, "sensors", airqo_sensors)
    out = await service._build(LAGOS, [])
    assert [s.id for s in out.sensors] == ["openaq:11"]
    assert out.sensors[0].days == [("2026-11-18", 20.0)]
    notes = {n.key: n.note for n in out.networks}
    assert notes["airqo"].startswith("AirQo refused") and notes["openaq"] is None


async def test_city_is_built_once_and_cached(monkeypatch):
    builds = []

    async def build(city, runs):
        builds.append(city.key)
        await asyncio.sleep(0.01)
        return await real_build_empty(city)

    async def real_build_empty(city):
        from datetime import UTC, datetime

        from app.modules.scoping.schemas import ScopingCityOut
        return ScopingCityOut(city=service._city_ref(city), generated_at=datetime.now(UTC), networks=[], sensors=[], runs=[])

    async def no_runs(db, city):
        return []

    service._cache.clear()
    monkeypatch.setattr(service, "_build", build)
    monkeypatch.setattr(service, "_runs_in", no_runs)
    first, second = await asyncio.gather(service.get_city(None, "lagos"), service.get_city(None, "Lagos"))
    third = await service.get_city(None, "lagos")
    assert builds == ["lagos"]
    assert first is second is third
    service._cache.clear()


async def test_unknown_city_is_404():
    from app.core.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        await service.get_city(None, "atlantis")


async def test_airqo_sensors_have_no_hour_profile_yet():
    out = await service.hour_of_day("airqo:s1")
    assert out.hours == [None] * 24
