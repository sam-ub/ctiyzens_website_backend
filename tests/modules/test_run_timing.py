import datetime
from types import SimpleNamespace

from app.modules.runs import service
from app.modules.runs.timing import (
    earliest_open_date,
    is_open_for_registration,
    registration_closes_at,
)

UTC = datetime.UTC
RUN_DAY = datetime.date(2026, 12, 19)


def _run(country="Nigeria", start=datetime.time(16, 0), date=RUN_DAY, hub=None, status="publish"):
    run = SimpleNamespace(date=date, starting_time=start, country=country, cct_status=status)
    if hub is not None:
        run.hub = hub  # as if loaded with the run
    return run


def _at(day, hour, minute=0):
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def test_a_lagos_run_at_4pm_is_open_all_morning_on_the_day():
    run = _run()  # 16:00 Lagos = 15:00 UTC
    assert is_open_for_registration(run, now=_at(19, 0, 1))  # just after midnight UTC: used to close here
    assert is_open_for_registration(run, now=_at(19, 9))
    assert registration_closes_at(run) == _at(19, 16)  # an hour after the start


def test_registration_closes_an_hour_after_the_start():
    run = _run()
    assert is_open_for_registration(run, now=_at(19, 15, 59))
    assert not is_open_for_registration(run, now=_at(19, 16))


def test_local_time_is_used_east_and_west_of_utc():
    nairobi = _run(country="Kenya", start=datetime.time(7, 0))  # 07:00 EAT = 04:00 UTC
    assert registration_closes_at(nairobi) == _at(19, 5)
    bogota = _run(country="Colombia", start=datetime.time(18, 0))  # 18:00 COT = 23:00 UTC
    assert registration_closes_at(bogota) == datetime.datetime(2026, 12, 20, 0, 0, tzinfo=UTC)


def test_a_run_without_a_start_time_stays_open_until_its_day_ends():
    run = _run(start=None)
    assert registration_closes_at(run) == _at(19, 23)  # midnight in Lagos
    assert is_open_for_registration(run, now=_at(19, 22, 59))


def test_the_hubs_country_is_used_when_the_run_has_none():
    run = _run(country=None, hub=SimpleNamespace(country="Kenya"), start=datetime.time(7, 0))
    assert registration_closes_at(run) == _at(19, 5)


def test_an_unknown_country_falls_back_to_utc():
    run = _run(country="Atlantis", start=datetime.time(16, 0))
    assert registration_closes_at(run) == _at(19, 17)


def test_a_run_without_a_date_is_never_open():
    assert registration_closes_at(_run(date=None)) is None
    assert not is_open_for_registration(_run(date=None))


def test_a_past_run_is_closed_and_a_future_one_open():
    now = _at(19, 12)
    assert not is_open_for_registration(_run(date=datetime.date(2026, 12, 18)), now=now)
    assert is_open_for_registration(_run(date=datetime.date(2026, 12, 20)), now=now)


def test_the_database_prefilter_never_drops_an_open_run():
    assert earliest_open_date(_at(19, 0, 30)) == datetime.date(2026, 12, 18)


def test_joining_follows_the_same_rule(monkeypatch):
    monkeypatch.setattr(service, "is_open_for_registration", lambda run: True)
    assert service._is_upcoming_published(_run())
    assert not service._is_upcoming_published(_run(status="draft"))
    monkeypatch.setattr(service, "is_open_for_registration", lambda run: False)
    assert not service._is_upcoming_published(_run())


def test_today_is_joinable_with_the_real_clock():
    # A run later today (local time) must still be open, whatever the hour now.
    later_today = datetime.datetime.now(UTC) + datetime.timedelta(hours=2)
    run = _run(country="United Kingdom", date=later_today.date(), start=None)
    assert service._is_upcoming_published(run)
