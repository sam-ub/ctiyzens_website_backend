import asyncio
import http.client
import json
import threading
import time
import urllib.parse

import httpx
import pytest
from openaq import OpenAQ as OpenAQClient
from openaq.core.transport import Response, Transport

from app.modules.scoping import providers, service
from app.modules.scoping.cities import CITIES
from app.modules.scoping.providers import AirQo, OpenAQ, ProviderError, RawSensor

LAGOS = CITIES["lagos"]
KEY = "a" * 64  # the SDK only accepts 64-character hex keys

# Without this the async tests below are never run (the project has no asyncio_mode=auto).
pytestmark = pytest.mark.asyncio

META = {"name": "openaq-api", "website": "/", "page": 1, "limit": 1000, "found": 1}
WHEN = {"utc": "2026-11-19T10:00:00Z", "local": "2026-11-19T11:00:00+01:00"}


def _location(loc_id, name, sensors, *, mobile=False, monitor=False, last=WHEN, provider="AirNow"):
    """One location as OpenAQ v3 sends it (every field the SDK's model needs)."""
    return {
        "id": loc_id, "name": name, "locality": None, "timezone": "Africa/Lagos",
        "country": {"id": 100, "code": "NG", "name": "Nigeria"},
        "owner": {"id": 4, "name": "Unknown Governmental Organization"},
        "provider": {"id": 119, "name": provider}, "isMobile": mobile, "isMonitor": monitor,
        "instruments": [{"id": 2, "name": "Government Monitor"}],
        "sensors": [{"id": sid, "name": p, "parameter": {"id": 2, "name": p, "units": "µg/m³", "displayName": None}}
                    for sid, p in sensors],
        "coordinates": {"latitude": 6.43, "longitude": 3.42}, "licenses": None,
        "bounds": [3.42, 6.43, 3.42, 6.43], "distance": None,
        "datetimeFirst": {"utc": "2020-01-01T00:00:00Z", "local": "2020-01-01T01:00:00+01:00"},
        "datetimeLast": last,
    }


def _row(value, start, label="1day"):
    """One measurement row (daily, hourly or hour-of-day) as OpenAQ v3 sends it."""
    span = {"utc": start.get("utc", "2026-11-17T00:00:00Z"), "local": start.get("local", "2026-11-17T01:00:00+01:00")}
    return {
        "value": value, "flagInfo": {"hasFlags": False},
        "parameter": {"id": 2, "name": "pm25", "units": "µg/m³", "displayName": None},
        "period": {"label": label, "interval": "24:00:00", "datetimeFrom": start, "datetimeTo": span},
        "coordinates": None,
        "summary": {"min": 1, "q02": 1, "q25": 1, "median": 1, "q75": 1, "q98": 1, "max": 1, "sd": None, "avg": value},
        "coverage": {"expectedCount": 24, "expectedInterval": "24:00:00", "observedCount": 24,
                     "observedInterval": "24:00:00", "percentComplete": 100.0, "percentCoverage": 100.0,
                     "datetimeFrom": span, "datetimeTo": span},
    }


LOCATIONS = [
    _location(1, "Lagos US Consulate", [(11, "pm25"), (12, "pm10")], monitor=True),
    _location(2, "Bus", [(21, "pm25")], mobile=True),
    _location(3, "Only NO2", [(31, "no2")]),
    _location(4, "Gone quiet", [(41, "pm25")], last={"utc": "2019-01-01T00:00:00Z", "local": "2019-01-01T01:00:00+01:00"}),
]
DAYS = [
    _row(40.04, {"utc": "2026-11-17T00:00:00Z", "local": "2026-11-17T01:00:00+01:00"}),
    _row(22.5, {"utc": "2026-11-19T00:00:00Z", "local": "2026-11-19T01:00:00+01:00"}),
]
HOUR_OF_DAY = [_row(30, {"utc": "x", "local": "x"}, label="0"), _row(55.55, {"utc": "x", "local": "x"}, label="8")]


class FakeOpenAQ(Transport):
    """Answers like api.openaq.org, under the SDK's real parsing, errors and rate limiting."""

    def __init__(self, status=200, remaining=59, locations=None):
        super().__init__()
        self.locations = LOCATIONS if locations is None else locations
        self.calls = []
        self.status = status
        self.remaining = remaining
        self.in_flight = 0
        self.most_in_flight = 0
        self.guard = threading.Lock()

    def _raw_request(self, method, host, path, headers):
        with self.guard:
            self.in_flight += 1
            self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            time.sleep(0.01)
            url = urllib.parse.urlparse(path)
            self.calls.append((url.path, dict(urllib.parse.parse_qsl(url.query)), headers.get("X-API-Key")))
            if url.path == "/v3/locations":
                body = self.locations
            elif url.path == "/v3/sensors/11/days":
                body = DAYS
            elif url.path == "/v3/sensors/11/hours/hourofday":
                body = HOUR_OF_DAY
            else:
                body = []
            message = http.client.HTTPMessage()
            for name, value in {
                "content-type": "application/json", "x-ratelimit-limit": "60", "x-ratelimit-used": "1",
                "x-ratelimit-remaining": str(self.remaining), "x-ratelimit-reset": "60",
            }.items():
                message[name] = value
            payload = {"detail": "nope"} if self.status != 200 else {"meta": META, "results": body}
            return Response(self.status, json.dumps(payload).encode(), message)
        finally:
            with self.guard:
                self.in_flight -= 1


def _openaq(transport):
    return OpenAQ(key=KEY, client=OpenAQClient(api_key=KEY, _transport=transport))


@pytest.fixture(autouse=True)
def fresh_hourly_budget():
    providers._sdk_calls.clear()
    yield
    providers._sdk_calls.clear()


async def test_openaq_reads_fixed_pm25_sensors_with_daily_values():
    fake = FakeOpenAQ()
    sensors = await _openaq(fake).sensors(LAGOS)
    assert [s.external_id for s in sensors] == ["11"]
    sensor = sensors[0]
    assert sensor.kind == "reference" and sensor.provider == "AirNow"
    assert sensor.days == {"2026-11-17": 40.0, "2026-11-19": 22.5}
    assert fake.calls[0][1]["bbox"] == "3.05,6.38,3.7,6.75"
    assert all(key == KEY for *_, key in fake.calls)


async def test_openaq_hour_of_day_has_24_slots():
    hours = await _openaq(FakeOpenAQ()).hour_of_day("11")
    assert len(hours) == 24 and hours[0] == 30.0 and hours[8] == 55.5 and hours[3] is None


async def test_openaq_without_a_key_says_so():
    with pytest.raises(ProviderError, match="OPENAQ_API"):
        await OpenAQ(key="").sensors(LAGOS)


async def test_openaq_refused_key_is_reported():
    with pytest.raises(ProviderError, match="refused"):
        await _openaq(FakeOpenAQ(status=401)).sensors(LAGOS)


async def test_a_malformed_key_is_reported_not_sent():
    with pytest.raises(ProviderError, match="valid OpenAQ key"):
        await OpenAQ(key=' "not-a-key" ').sensors(LAGOS)


async def test_a_429_is_reported_once_and_never_retried():
    fake = FakeOpenAQ(status=429)
    with pytest.raises(ProviderError, match="rate limit"):
        await _openaq(fake).sensors(LAGOS)
    assert len(fake.calls) == 1


async def test_requests_go_out_one_at_a_time_even_when_called_together():
    fake = FakeOpenAQ()
    client = _openaq(fake)
    await asyncio.gather(*(client.hour_of_day("11") for _ in range(6)))
    assert len(fake.calls) == 6 and fake.most_in_flight == 1


async def test_the_sdk_waits_for_the_reset_instead_of_going_over(monkeypatch):
    slept = []
    monkeypatch.setattr("openaq.client.time.sleep", lambda s: slept.append(s))
    client = _openaq(FakeOpenAQ(remaining=0))
    await client.hour_of_day("11")
    await client.hour_of_day("11")
    assert any(s >= 60 for s in slept), "waited for the minute to reset"


async def test_the_hourly_budget_stops_requests_before_openaq_would(monkeypatch):
    monkeypatch.setattr(providers, "OPENAQ_HOURLY_BUDGET", 2)
    fake = FakeOpenAQ()
    client = _openaq(fake)
    await client.hour_of_day("11")
    await client.hour_of_day("11")
    with pytest.raises(ProviderError, match="hourly allowance"):
        await client.hour_of_day("11")
    assert len(fake.calls) == 2


async def test_a_city_reads_at_most_30_openaq_sensors_reference_first():
    many = [_location(100 + i, f"Low-cost {i}", [(1000 + i, "pm25")]) for i in range(40)]
    many.append(_location(99, "Reference", [(11, "pm25")], monitor=True))
    fake = FakeOpenAQ(locations=many)
    await _openaq(fake).sensors(LAGOS)
    day_calls = [path for path, *_ in fake.calls if path.endswith("/days")]
    assert len(day_calls) == providers.OPENAQ_MAX_SENSORS
    assert day_calls[0] == "/v3/sensors/11/days"


def _airqo_handler(download_status=200, bodies=None, fail_after=None):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("token") == "t"
        path = request.url.path
        # Shapes as AirQo returned them in Nov 2026: sites list their devices,
        # and history rows carry names, not ids.
        if path == "/api/v2/devices/sites/nearest":
            return httpx.Response(200, json={"success": True, "sites": [
                {"_id": "s1", "name": "Ikeja", "latitude": -1.29, "longitude": -0.19,
                 "devices": [{"_id": "d1", "name": "aq_g5_118"}, {"_id": "d3", "name": "aq_g5_119"}]},
                # Since Nov 2026 a site's `devices` can be a single object.
                {"_id": "s2", "formatted_name": "Apapa, Lagos", "approximate_latitude": 6.45, "approximate_longitude": 3.36,
                 "devices": {"_id": "d9", "name": "aq_g5_200"}},
            ]})
        if path == "/api/v3/public/analytics/data-download":
            body = json.loads(request.content)
            if bodies is not None:
                bodies.append(body)
            assert body["frequency"] == "daily" and "sites" not in body
            if download_status != 200:
                return httpx.Response(download_status, json={"message": "upgrade"})
            if fail_after is not None and len(bodies) > fail_after:
                return httpx.Response(500, json={"success": False, "message": "Internal Server Error: query too large"})
            rows = []
            # Only the window that covers 18 Nov 2026 has readings.
            if body["startDateTime"] <= "2026-11-18T00:00:00Z" < body["endDateTime"]:
                rows = [
                    {"device_name": "aq_g5_118", "site_name": "Ikeja", "datetime": "2026-11-18 00:00:00Z", "pm2_5": 30, "pm2_5_calibrated_value": 30},
                    {"device_name": "aq_g5_119", "site_name": "Ikeja", "datetime": "2026-11-18 00:00:00Z", "pm2_5": 36.6},
                    {"device_name": "aq_g5_200", "site_name": "Apapa, Lagos", "datetime": "2026-11-18 00:00:00Z", "pm2_5": 61},
                ]
            return httpx.Response(200, json={"data": rows, "metadata": {"has_more": False}})
        return httpx.Response(404)
    return handle


def _airqo(handler):
    client = AirQo(token="t", transport=httpx.MockTransport(handler))
    client.pause = 0  # pacing has its own test
    return client


@pytest.fixture(autouse=True)
def fresh_airqo_slots(monkeypatch):
    monkeypatch.setattr(providers, "_airqo_next_slot", 0.0)


@pytest.fixture
def today(monkeypatch):
    """Pin "now" so the history windows are predictable."""
    import datetime as dt

    class Fixed(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime(2026, 12, 15, 9, 30, tzinfo=tz)

    monkeypatch.setattr(providers.datetime, "datetime", Fixed)


async def test_airqo_sites_get_daily_history(today):
    sensors, note = await _airqo(_airqo_handler()).sensors(LAGOS)
    assert note is None
    by_id = {s.external_id: s for s in sensors}
    assert by_id["s1"].days == {"2026-11-18": 33.3}  # two devices at one site: their mean
    assert by_id["s2"].days == {"2026-11-18": 61.0} and by_id["s2"].name == "Apapa, Lagos"
    assert all(s.kind == "low-cost" for s in sensors)
    assert (by_id["s1"].lat, by_id["s1"].lon) == (-1.29, -0.19)  # southern / western hemispheres


async def test_airqo_history_is_asked_for_by_device_in_pieces(today):
    bodies = []
    await _airqo(_airqo_handler(bodies=bodies)).sensors(LAGOS)
    assert all(b["device_names"] == ["aq_g5_118", "aq_g5_119", "aq_g5_200"] for b in bodies)
    windows = [(b["startDateTime"], b["endDateTime"]) for b in bodies]
    assert len(windows) == 4  # a year in pieces of at most 92 days
    assert windows[0][0] == "2025-12-15T09:00:00Z" and windows[-1][1] == "2026-12-15T09:00:00Z"
    assert all(windows[i][1] == windows[i + 1][0] for i in range(len(windows) - 1))  # no gaps, no overlaps


def test_airqo_error_pages_become_short_notes_without_tokens():
    page = httpx.Response(500, text="<!DOCTYPE html><html><head><title>500 - Internal Server Error</title><style>*{}</style></head></html>")
    assert providers._airqo_message(page) == "500 - Internal Server Error"
    quoted = httpx.Response(400, json={"message": "bad request to /data-download?token=SECRET123&x=1"})
    assert "SECRET123" not in providers._airqo_message(quoted) and "token=***" in providers._airqo_message(quoted)


def test_site_devices_accepts_every_shape_airqo_has_sent():
    one = {"_id": "d1", "name": "aq_1"}
    assert providers._site_devices([one, "junk"]) == [one]
    assert providers._site_devices(one) == [one]
    assert providers._site_devices({"d1": one}) == [one]
    assert providers._site_devices(None) == [] and providers._site_devices("aq_1") == []


async def test_airqo_devices_are_asked_for_in_batches(monkeypatch, today):
    monkeypatch.setattr(providers, "AIRQO_DEVICE_BATCH", 2)  # 3 devices -> 2 + 1
    monkeypatch.setattr(providers, "AIRQO_CHUNK_DAYS", 400)
    bodies = []
    await _airqo(_airqo_handler(bodies=bodies)).sensors(LAGOS)
    assert [b["device_names"] for b in bodies] == [["aq_g5_118", "aq_g5_119"], ["aq_g5_200"]]


async def test_airqo_error_keeps_its_reason_and_the_history_already_read(monkeypatch, today):
    # Newest window first, so the readings arrive before the failure.
    real_windows = providers._windows
    monkeypatch.setattr(providers, "_windows", lambda s, e, d: reversed(list(real_windows(s, e, d))))
    bodies = []
    sensors, note = await _airqo(_airqo_handler(bodies=bodies, fail_after=1)).sensors(LAGOS)
    assert note.startswith("AirQo history could not be read for 3 of 4 requests (500): Internal Server Error: query too large")
    assert note.endswith("The rest of the history is shown.")
    assert {s.external_id: s.days for s in sensors}["s1"] == {"2026-11-18": 33.3}
    assert len(bodies) == 4  # every piece tried once: failed pieces skipped, never retried


async def test_airqo_stops_when_our_request_is_wrong(today):
    def handler(request):
        if request.url.path.endswith("/nearest"):
            return _airqo_handler()(request)
        return httpx.Response(400, json={"message": "device_names must be an array"})

    sensors, note = await _airqo(handler).sensors(LAGOS)
    assert note == "AirQo history could not be read (400): device_names must be an array"
    assert not any(s.days for s in sensors)


async def test_airqo_without_the_paid_plan_still_lists_sites(today):
    sensors, note = await _airqo(_airqo_handler(download_status=403)).sensors(LAGOS)
    assert len(sensors) == 2 and not any(s.days for s in sensors)
    assert "Standard plan" in note


async def test_airqo_requests_are_paced_across_the_whole_backend(monkeypatch, today):
    waits = []

    async def record(seconds):
        waits.append(seconds)

    monkeypatch.setattr(providers, "_sleep", record)
    clock = iter(range(1000))  # each request looks "1 second" after the last
    monkeypatch.setattr(providers.time, "monotonic", lambda: float(next(clock)))
    client = AirQo(token="t", transport=httpx.MockTransport(_airqo_handler()))
    await asyncio.gather(client.sensors(LAGOS), client.sensors(LAGOS))  # two cities at once
    # 2 site lists + 8 history requests, each booked 6.5 s after the one before.
    assert len(waits) == 9 and all(w > 0 for w in waits)
    assert max(waits) > 6.5 * 7  # the last of 10 waits behind the other nine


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
