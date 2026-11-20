import datetime

import pytest

from app.modules.scoping import run_static
from app.modules.scoping.providers import AirQo, OpenAQ, ProviderError, RawSensor

pytestmark = pytest.mark.asyncio

# A short route in Lagos, run from 14:32 to 16:06 local time (UTC+1).
ROUTE = [(6.5800, 3.3900), (6.5850, 3.3950)]
START = datetime.datetime(2026, 7, 7, 14, 32)
END = datetime.datetime(2026, 7, 7, 16, 6)
UTC = datetime.datetime


def _sensor(network, ident, name, lat, lon, provider="Lagos State"):
    return RawSensor(network, ident, name, lat, lon, "reference", provider)


@pytest.fixture
def networks(monkeypatch):
    async def near(self, lat, lon, radius_m):
        return [
            _sensor("openaq", "1", "Ojota School", 6.590, 3.395),  # ~0.6 km from the route
            _sensor("openaq", "2", "Far away", 6.700, 3.395),  # ~13 km: outside 5 km
            _sensor("openaq", "3", "airqo_g5465", 6.581, 3.391, provider="AirQo"),  # AirQo's copy
        ], datetime.timedelta(hours=1)

    async def oa_hourly(self, sensor_id, start, end):
        assert sensor_id == "1", "only the near, non-AirQo OpenAQ sensor is read"
        # 13:00-15:00 UTC = 14:00-16:00 local: the run's three hours.
        return {UTC(2026, 7, 7, 12): 10.0, UTC(2026, 7, 7, 13): 20.0, UTC(2026, 7, 7, 14): 30.0, UTC(2026, 7, 7, 15): 40.0}

    async def aq_hourly(self, lat, lon, radius_km, start, end):
        assert start == UTC(2026, 7, 7, 12) and end == UTC(2026, 7, 7, 17)  # an hour either side, in UTC
        site = _sensor("airqo", "s1", "LAMATA Place", 6.583, 3.393, provider="AirQo")
        return [site], {"s1": {UTC(2026, 7, 7, 13): 40.0, UTC(2026, 7, 7, 14): 50.0}}, None

    monkeypatch.setattr(OpenAQ, "near", near)
    monkeypatch.setattr(OpenAQ, "hourly", oa_hourly)
    monkeypatch.setattr(AirQo, "hourly", aq_hourly)


async def test_sensors_near_the_route_are_lined_up_in_local_time(networks):
    out = await run_static._build(65, ROUTE, START, END, "nigeria")

    assert out.utc_offset_minutes == 60
    assert [s.name for s in out.sensors] == ["LAMATA Place", "Ojota School"]  # nearest first, no duplicate
    ojota = out.sensors[1]
    # Hours are plotted mid-hour in local time; 12:00 UTC is 13:30 local.
    assert ojota.hours[0] == ("2026-07-07T13:30:00", 10.0)
    # During the run (local 14:00-17:00 hours overlap 14:32-16:06): 20, 30, 40.
    assert ojota.avg == 30.0
    # Hourly mean across sensors: 14:30 -> (20+40)/2, 15:30 -> (30+50)/2, 16:30 -> 40.
    assert out.hourly[1:] == [("2026-07-07T14:30:00", 30.0, 2), ("2026-07-07T15:30:00", 40.0, 2), ("2026-07-07T16:30:00", 40.0, 1)]
    assert out.avg_during_run == 36.7
    assert out.notes == []


async def test_country_offset_is_used_when_openaq_is_down(monkeypatch, networks):
    async def broken(self, lat, lon, radius_m):
        raise ProviderError("OpenAQ refused the API key (check OPENAQ_API).")

    monkeypatch.setattr(OpenAQ, "near", broken)
    out = await run_static._build(65, ROUTE, START, END, "nigeria")

    assert out.utc_offset_minutes == 60
    assert [s.network for s in out.sensors] == ["airqo"]
    assert "OpenAQ refused" in out.notes[0]


async def test_no_sensor_nearby_says_so(monkeypatch):
    async def none_near(self, lat, lon, radius_m):
        return [], datetime.timedelta(hours=3)

    async def no_sites(self, *args):
        return [], {}, None

    monkeypatch.setattr(OpenAQ, "near", none_near)
    monkeypatch.setattr(AirQo, "hourly", no_sites)
    out = await run_static._build(1, ROUTE, START, END, "kenya")

    assert out.sensors == [] and out.avg_during_run is None
    assert "No open sensor within 5 km" in out.notes[-1]
