"""
Check the Scoping view's open-sensor networks for one city, using the keys in
.env (OPENAQ_API, AIRQO_API). Prints what each network returns; changes nothing.

Usage:
    python scripts/check_open_sensors.py lagos
    python scripts/check_open_sensors.py addis-ababa
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.modules.scoping.cities import CITIES  # noqa: E402
from app.modules.scoping.providers import AirQo, OpenAQ, ProviderError  # noqa: E402


def show(name, sensors, note=None):
    with_days = [s for s in sensors if s.days]
    print(f"\n{name}: {len(sensors)} sensors, {len(with_days)} with daily values")
    if note:
        print(f"  note: {note}")
    for s in sorted(sensors, key=lambda s: -len(s.days))[:15]:
        span = f"{min(s.days)} to {max(s.days)}" if s.days else "no days"
        print(f"  - {s.name[:40]:40} {s.kind:9} {s.provider[:18]:18} {len(s.days):4} days  {span}")


async def main(key: str) -> None:
    city = CITIES[key]
    print(f"Checking {city.name} ({city.country})…")
    try:
        show("OpenAQ", await OpenAQ().sensors(city))
    except ProviderError as exc:
        print(f"\nOpenAQ: {exc}")
    try:
        sensors, note = await AirQo().sensors(city)
        show("AirQo", sensors, note)
    except ProviderError as exc:
        print(f"\nAirQo: {exc}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "lagos"))
