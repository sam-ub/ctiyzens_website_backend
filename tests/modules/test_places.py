import datetime
import json

import httpx
import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import AppError, NotFoundError, ServiceUnavailableError
from app.modules.aircast_sessions.repository import time_of_day_for_hour
from app.modules.aircast_sessions.schemas import TimeOfDay
from app.modules.places import nominatim, repository
from app.modules.places.nominatim import (
    LINE_RADIUS_M,
    POINT_RADIUS_M,
    NominatimPlace,
    parse_results,
    search,
)
from app.modules.places.schemas import Evidence, PlaceSessionOut, SessionSource
from app.modules.places.service import normalize_search_name, place_data, summarise

IKEJA_POLYGON = {
    "type": "Polygon",
    "coordinates": [[[3.33, 6.58], [3.37, 6.58], [3.37, 6.62], [3.33, 6.62], [3.33, 6.58]]],
}


def _result(**overrides):
    result = {
        "osm_type": "relation",
        "osm_id": 3720712,
        "category": "boundary",
        "type": "administrative",
        "importance": 0.52,
        "name": "Ikeja",
        "display_name": "Ikeja, Lagos State, Nigeria",
        "address": {"country_code": "NG"},
        "extratags": {"admin_level": "6"},
        "geojson": IKEJA_POLYGON,
    }
    result.update(overrides)
    return result


@pytest.fixture(autouse=True)
def no_spacing(monkeypatch):
    monkeypatch.setattr(nominatim, "SPACING_S", 0)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Ikeja", "ikeja"),
        ("  Bogotá ,  Usaquén ", "bogota, usaquen"),
        ("Ikeja,Lagos.", "ikeja, lagos"),
        ("VICTORIA   ISLAND", "victoria island"),
        ("  ", ""),
    ],
)
def test_normalizes_search_names(raw, expected) -> None:
    assert normalize_search_name(raw) == expected


def test_parses_an_official_outline() -> None:
    [place] = parse_results([_result()])

    assert place.osm_type == "relation"
    assert place.osm_id == 3720712
    assert place.name == "Ikeja"
    assert place.kind == "boundary:administrative"
    assert place.admin_level == 6
    assert place.country_code == "ng"
    assert place.radius_m is None
    assert json.loads(place.geojson) == IKEJA_POLYGON


def test_point_and_line_places_get_a_search_radius() -> None:
    point, line = parse_results(
        [
            _result(osm_type="node", osm_id=1, geojson={"type": "Point", "coordinates": [3.37, 6.5]}),
            _result(
                osm_type="way",
                osm_id=2,
                geojson={"type": "LineString", "coordinates": [[3.3, 6.5], [3.4, 6.6]]},
            ),
        ]
    )

    assert point.radius_m == POINT_RADIUS_M
    assert line.radius_m == LINE_RADIUS_M


def test_drops_results_without_a_shape_or_id() -> None:
    places = parse_results(
        [
            _result(geojson=None),
            _result(osm_id=None),
            _result(geojson={"coordinates": []}),
            "not a result",
        ]
    )

    assert places == []


def test_falls_back_to_the_display_name_when_unnamed() -> None:
    [place] = parse_results([_result(name="", extratags=None, address=None)])

    assert place.name == "Ikeja"
    assert place.admin_level is None
    assert place.country_code is None


@pytest.mark.asyncio
async def test_search_asks_nominatim_for_shapes_in_one_country() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[_result()])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        places = await search("Ikeja, Lagos", country_code="ng", client=client)

    assert [place.name for place in places] == ["Ikeja"]
    params = seen[0].url.params
    assert params["q"] == "Ikeja, Lagos"
    assert params["countrycodes"] == "ng"
    assert params["polygon_geojson"] == "1"
    assert params["format"] == "jsonv2"
    assert seen[0].headers["user-agent"].startswith("Cityzens/")


@pytest.mark.asyncio
async def test_search_failure_is_reported_as_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ServiceUnavailableError):
            await search("Ikeja", client=client)


@pytest.mark.asyncio
async def test_upsert_adds_the_name_to_an_already_saved_place() -> None:
    captured = []

    class FakeSession:
        async def execute(self, statement):
            captured.append(statement)

    place = NominatimPlace(
        osm_type="node",
        osm_id=1,
        name="Yaba",
        display_name="Yaba, Lagos Mainland, Lagos State, Nigeria",
        kind="place:suburb",
        admin_level=None,
        importance=0.4,
        country_code="ng",
        geojson='{"type":"Point","coordinates":[3.37,6.51]}',
        radius_m=POINT_RADIUS_M,
    )
    await repository.upsert_osm_place(FakeSession(), place, search_name="yaba", hub_id=3)

    sql = str(captured[0].compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT ON CONSTRAINT uq_places_osm DO UPDATE" in sql
    assert "array_append(places.search_names" in sql
    # A point is saved with a real-metre circle as its search area.
    assert "ST_Buffer(CAST(" in sql
    assert "AS geography(GEOMETRY,4326))" in sql


# --- Data inside a place ---------------------------------------------------


def _place_session(session_id, *, mean, readings=100, hour=7, run_id=29, share=0.5):
    return PlaceSessionOut(
        session_id=session_id,
        title=f"Session {session_id}",
        start_time_local=datetime.datetime(2026, 9, 26, hour, 30),
        time_of_day=time_of_day_for_hour(hour),
        sensor_package_name="AirBeam3:94e686f5c338",
        run_id=run_id,
        run_name="Run4CleanAir" if run_id else None,
        readings_inside=readings,
        pm2_5_mean=mean,
        pm2_5_max=mean * 2,
        share_above_who=share,
    )


@pytest.mark.parametrize(
    ("hour", "band"),
    [
        (5, TimeOfDay.NIGHT),
        (6, TimeOfDay.MORNING),
        (9, TimeOfDay.MORNING),
        (10, TimeOfDay.DAY),
        (16, TimeOfDay.EVENING),
        (20, TimeOfDay.NIGHT),
        (23, TimeOfDay.NIGHT),
    ],
)
def test_time_of_day_bands_match_the_portal(hour, band) -> None:
    assert time_of_day_for_hour(hour) is band


def test_each_session_counts_once() -> None:
    # A sensor parked for half an hour (1,800 readings at 60) must not
    # outweigh a walk through (60 readings at 20): the mean is 40, not ~59.
    summary, _ = summarise(
        [
            _place_session(1, mean=60.0, readings=1800),
            _place_session(2, mean=20.0, readings=60),
        ]
    )

    assert summary.pm2_5_mean == 40.0
    assert summary.readings == 1860
    assert summary.pm2_5_lowest_session == 20.0
    assert summary.pm2_5_highest_session == 60.0


def test_summary_counts_runs_and_personal_sessions() -> None:
    summary, _ = summarise(
        [
            _place_session(1, mean=30.0, run_id=29),
            _place_session(2, mean=30.0, run_id=29),
            _place_session(3, mean=30.0, run_id=None),
        ]
    )

    assert summary.sessions == 3
    assert summary.runs == 1
    assert summary.personal_sessions == 1
    assert summary.evidence is Evidence.STRONG
    assert summary.first_date == summary.last_date == datetime.date(2026, 9, 26)


def test_every_time_of_day_band_is_listed_with_its_evidence() -> None:
    _, bands = summarise(
        [
            _place_session(1, mean=38.0, hour=7),
            _place_session(2, mean=36.0, hour=8),
            _place_session(3, mean=40.0, hour=9),
            _place_session(4, mean=24.0, hour=18),
        ]
    )

    by_band = {band.time_of_day: band for band in bands}
    assert list(by_band) == list(TimeOfDay)
    assert by_band[TimeOfDay.MORNING].pm2_5_mean == 38.0
    assert by_band[TimeOfDay.MORNING].evidence is Evidence.STRONG
    assert by_band[TimeOfDay.EVENING].evidence is Evidence.THIN
    assert by_band[TimeOfDay.DAY].evidence is Evidence.NONE
    assert by_band[TimeOfDay.DAY].pm2_5_mean is None


def test_no_sessions_means_no_evidence() -> None:
    summary, _ = summarise([])

    assert summary.sessions == 0
    assert summary.pm2_5_mean is None
    assert summary.evidence is Evidence.NONE


@pytest.mark.asyncio
async def test_place_query_uses_the_readings_index_and_drops_warm_up() -> None:
    captured = []

    class FakeSession:
        async def execute(self, statement):
            captured.append(statement)

            class Rows:
                def all(self):
                    return []

            return Rows()

    await repository.session_stats_in_place(
        FakeSession(),
        12,
        date_from=datetime.date(2026, 1, 1),
        date_to=datetime.date(2026, 10, 31),
        time_of_day=TimeOfDay.MORNING,
        source=SessionSource.PERSONAL,
    )

    sql = str(
        captured[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    # Same expression as the index, SRID inline: otherwise Postgres can't use it.
    assert (
        "ST_Intersects(ST_SetSRID(ST_MakePoint(aircast_session_measurements.longitude, "
        "aircast_session_measurements.latitude), 4326)" in sql
    )
    # Warm-up: readings count from 2 minutes after the session's first one.
    assert "WHERE inside.time >= first_reading.first_time + " in sql
    assert repository.WARMUP == datetime.timedelta(minutes=2)
    assert f"HAVING count(*) >= {repository.MIN_READINGS_INSIDE}" in sql
    assert "aircast_sessions.run_id IS NULL" in sql
    assert "EXTRACT(hour FROM aircast_sessions.start_time_local) >= 6" in sql


@pytest.mark.asyncio
async def test_place_data_rejects_a_reversed_date_range() -> None:
    with pytest.raises(AppError):
        await place_data(
            None,
            1,
            date_from=datetime.date(2026, 10, 1),
            date_to=datetime.date(2026, 9, 1),
        )


@pytest.mark.asyncio
async def test_place_data_for_an_unknown_place_is_not_found() -> None:
    class FakeSession:
        async def get(self, model, key):
            return None

    with pytest.raises(NotFoundError):
        await place_data(FakeSession(), 999)
