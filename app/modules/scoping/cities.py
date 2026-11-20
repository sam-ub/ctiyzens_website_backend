"""
Cities the Scoping view covers: the hub cities, each with a search box for
the open sensor networks. Keys match the website's hub ids ("addis-ababa").

`bbox` is (min_lon, min_lat, max_lon, max_lat): the area OpenAQ is searched
in. AirQo is searched by distance from the centre, `radius_km`.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class City:
    key: str
    name: str
    country: str
    lat: float
    lon: float
    bbox: tuple[float, float, float, float]
    radius_km: int = 30
    zoom: int = 11


def _box(lat: float, lon: float, dlat: float = 0.25, dlon: float = 0.3) -> tuple[float, float, float, float]:
    return (round(lon - dlon, 4), round(lat - dlat, 4), round(lon + dlon, 4), round(lat + dlat, 4))


CITIES: dict[str, City] = {
    city.key: city
    for city in (
        City("lagos", "Lagos", "Nigeria", 6.5244, 3.3792, (3.05, 6.38, 3.70, 6.75), 35, 11),
        City("abuja", "Abuja", "Nigeria", 9.0765, 7.3986, _box(9.0765, 7.3986)),
        City("accra", "Accra", "Ghana", 5.6037, -0.187, _box(5.6037, -0.187)),
        City("nairobi", "Nairobi", "Kenya", -1.2921, 36.8219, _box(-1.2921, 36.8219)),
        City("addis-ababa", "Addis Ababa", "Ethiopia", 9.032, 38.7469, _box(9.032, 38.7469)),
        City("kampala", "Kampala", "Uganda", 0.3476, 32.5825, _box(0.3476, 32.5825)),
        City("johannesburg", "Johannesburg", "South Africa", -26.2041, 28.0473, _box(-26.2041, 28.0473, 0.3, 0.35)),
        City("cape-town", "Cape Town", "South Africa", -33.9249, 18.4241, _box(-33.9249, 18.4241, 0.3, 0.3)),
        City("gaborone", "Gaborone", "Botswana", -24.6282, 25.9231, _box(-24.6282, 25.9231)),
        City("freetown", "Freetown", "Sierra Leone", 8.4657, -13.2317, _box(8.4657, -13.2317)),
        City("dakar", "Dakar", "Senegal", 14.7167, -17.4677, _box(14.7167, -17.4677)),
        City("antananarivo", "Antananarivo", "Madagascar", -18.8792, 47.5079, _box(-18.8792, 47.5079)),
        City("bogota", "Bogotá", "Colombia", 4.711, -74.0721, _box(4.711, -74.0721, 0.3, 0.3)),
        City("bangkok", "Bangkok", "Thailand", 13.7563, 100.5018, _box(13.7563, 100.5018, 0.3, 0.35)),
    )
}
