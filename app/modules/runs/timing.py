"""When a run stops taking registrations.

A run's `date` and `starting_time` are local clock times in the run's own
country. Registration stays open until REGISTRATION_GRACE after the start (so
people who turn up can still sign up on the spot), or, for a run without a
start time, until the end of its day. Comparing dates alone closed sign-ups at
midnight UTC on the day of the run.
"""

from __future__ import annotations

import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: How long after the start time people can still register.
REGISTRATION_GRACE = datetime.timedelta(hours=1)

#: Countries with Cityzens hubs (and neighbours) -> their time zone.
COUNTRY_TIMEZONE = {
    "nigeria": "Africa/Lagos",
    "ghana": "Africa/Accra",
    "kenya": "Africa/Nairobi",
    "uganda": "Africa/Kampala",
    "ethiopia": "Africa/Addis_Ababa",
    "madagascar": "Indian/Antananarivo",
    "south africa": "Africa/Johannesburg",
    "botswana": "Africa/Gaborone",
    "senegal": "Africa/Dakar",
    "sierra leone": "Africa/Freetown",
    "cameroon": "Africa/Douala",
    "tanzania": "Africa/Dar_es_Salaam",
    "rwanda": "Africa/Kigali",
    "zambia": "Africa/Lusaka",
    "malawi": "Africa/Blantyre",
    "mozambique": "Africa/Maputo",
    "zimbabwe": "Africa/Harare",
    "thailand": "Asia/Bangkok",
    "colombia": "America/Bogota",
    "united kingdom": "Europe/London",
}

UTC = datetime.UTC


def run_timezone(run: Any) -> datetime.tzinfo:
    """The run's time zone: from its own country, else its hub's, else UTC."""

    hub = getattr(run, "__dict__", {}).get("hub")  # only if already loaded: never a lazy load
    for country in (getattr(run, "country", None), getattr(hub, "country", None)):
        name = COUNTRY_TIMEZONE.get((country or "").strip().casefold())
        if name:
            try:
                return ZoneInfo(name)
            except ZoneInfoNotFoundError:
                break
    return UTC


def registration_closes_at(run: Any) -> datetime.datetime | None:
    """The moment (UTC) a run stops taking registrations, or None without a date."""

    if run.date is None:
        return None
    tz = run_timezone(run)
    if run.starting_time is not None:
        start = datetime.datetime.combine(run.date, run.starting_time, tzinfo=tz)
        closes = start + REGISTRATION_GRACE
    else:
        closes = datetime.datetime.combine(run.date + datetime.timedelta(days=1), datetime.time(0), tzinfo=tz)
    return closes.astimezone(UTC)


def is_open_for_registration(run: Any, now: datetime.datetime | None = None) -> bool:
    closes = registration_closes_at(run)
    return closes is not None and (now or datetime.datetime.now(UTC)) < closes


def earliest_open_date(now: datetime.datetime | None = None) -> datetime.date:
    """No run dated before this can still be open anywhere (UTC-12 is a day behind).

    Lets the database skip old runs before the exact check in Python.
    """
    return ((now or datetime.datetime.now(UTC)) - datetime.timedelta(days=1)).date()
