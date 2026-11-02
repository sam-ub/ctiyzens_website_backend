import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.core.exceptions import AppError, NotFoundError
from app.models.aircast import AircastSession
from app.modules.aircast_sessions import repository, service
from app.modules.aircast_sessions.schemas import TimeOfDay


def _session(**overrides):
    values = {
        "id": 1975284,
        "title": "Run4CleanAir Unilag 3",
        "start_time_local": datetime.datetime(2026, 9, 26, 7, 48, 58),
        "end_time_local": datetime.datetime(2026, 9, 26, 8, 51, 3),
        "city": "lagos",
        "sensor_package_name": "AirBeam3:94e686f5c338",
        "measurements_count": 3683,
        "pm2_5_average_value": 18.4,
        "start_latitude": 6.5172,
        "start_longitude": 3.3854,
        "latitude": 6.52,
        "longitude": 3.39,
        "run_id": 29,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _sql(conditions) -> str:
    statement = select(AircastSession.id).where(*conditions)
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("lagos", "lagos"),
        ("Addis Ababa", "addis ababa"),
        ("addis_ababa", "addis ababa"),
        ("Bogotá ", "bogota"),
        ("porto-novo", "porto novo"),
    ],
)
def test_city_key_folds_case_accents_and_separators(raw: str, key: str) -> None:
    assert repository.city_key(raw) == key


def test_sql_accent_fold_tables_line_up() -> None:
    # translate() pairs characters by position.
    assert len(repository._ACCENTED) == len(repository._PLAIN)


def test_filters_include_every_recording_and_the_whole_end_day() -> None:
    sql = _sql(repository._filters("Lagos", datetime.date(2026, 1, 1), datetime.date(2026, 10, 29), None))

    assert "contribute" not in sql
    assert "run_id" not in sql
    assert "'lagos'" in sql
    assert "start_time_local >= '2026-01-01 00:00:00'" in sql
    assert "start_time_local < '2026-10-30 00:00:00'" in sql


def test_night_wraps_past_midnight() -> None:
    sql = _sql(repository._filters("lagos", datetime.date(2026, 1, 1), datetime.date(2026, 1, 2), TimeOfDay.NIGHT))

    assert ">= 20 OR" in sql
    assert "< 6" in sql


def test_morning_is_six_to_ten() -> None:
    sql = _sql(repository._filters("lagos", datetime.date(2026, 1, 1), datetime.date(2026, 1, 2), TimeOfDay.MORNING))

    assert ">= 6" in sql
    assert "< 10" in sql


def test_session_out_places_the_session_where_it_started() -> None:
    out = service.session_out(_session())

    assert (out.latitude, out.longitude) == (6.5172, 3.3854)
    assert out.run_id == 29


def test_session_out_falls_back_then_gives_up_on_zero_positions() -> None:
    fallback = service.session_out(_session(start_latitude=0, start_longitude=0))
    assert (fallback.latitude, fallback.longitude) == (6.52, 3.39)

    unknown = service.session_out(_session(start_latitude=None, latitude=0, longitude=0, run_id=None))
    assert (unknown.latitude, unknown.longitude) == (None, None)
    assert unknown.run_id is None


@pytest.mark.asyncio
async def test_list_sessions_rejects_a_backwards_date_range() -> None:
    with pytest.raises(AppError, match="on or before"):
        await service.list_sessions(
            None,  # type: ignore[arg-type]
            city="lagos",
            date_from=datetime.date(2026, 5, 1),
            date_to=datetime.date(2026, 4, 1),
            time_of_day=None,
            limit=500,
            offset=0,
        )


@pytest.mark.asyncio
async def test_list_sessions_returns_the_page_and_total(monkeypatch) -> None:
    async def fake_list(db, **kwargs):
        assert kwargs["time_of_day"] is TimeOfDay.MORNING
        return [_session(), _session(id=2, run_id=None)], 53

    monkeypatch.setattr(repository, "list_sessions", fake_list)
    out = await service.list_sessions(
        None,  # type: ignore[arg-type]
        city="lagos",
        date_from=datetime.date(2026, 1, 1),
        date_to=datetime.date(2026, 10, 29),
        time_of_day=TimeOfDay.MORNING,
        limit=500,
        offset=0,
    )

    assert out.total == 53
    assert [s.id for s in out.sessions] == [1975284, 2]
    assert out.sessions[1].run_id is None


@pytest.mark.asyncio
async def test_cities_are_labelled_from_their_key(monkeypatch) -> None:
    async def fake_cities(db):
        return [("lagos", 308), ("addis ababa", 19)]

    monkeypatch.setattr(repository, "list_cities", fake_cities)
    cities = await service.list_cities(None)  # type: ignore[arg-type]

    assert [(c.key, c.label, c.sessions) for c in cities] == [
        ("lagos", "Lagos", 308),
        ("addis ababa", "Addis Ababa", 19),
    ]


@pytest.mark.asyncio
async def test_missing_session_readings_are_not_found(monkeypatch) -> None:
    async def fake_get(db, session_id):
        return None

    monkeypatch.setattr(repository, "get_session", fake_get)
    with pytest.raises(NotFoundError):
        await service.get_session_readings(None, 99, limit=10, offset=0)  # type: ignore[arg-type]


def test_routes() -> None:
    from app.modules.aircast_sessions.router import router

    paths = {route.path for route in router.routes}
    assert paths == {"/aircast-sessions", "/aircast-sessions/cities", "/aircast-sessions/{session_id}/readings"}
