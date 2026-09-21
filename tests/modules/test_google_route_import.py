import httpx
import pytest

from app.modules.runs.google_route_import import (
    RouteImportError,
    extract_google_route_points,
    resolve_google_maps_url,
    route_points,
)

# Shared Lagos loop: nine literal lat,lng stops plus one named place. The data=
# blob only carries coordinates for the named place; empty !1m0 entries mark the
# literal stops. This is the shape that broke the old flat regex extractor.
LAGOS_MIXED_URL = (
    "https://www.google.com/maps/dir/"
    "6.5176818,3.3845827/"
    "6.5342071,3.3912936/"
    "6.5337804,3.3835126/"
    "Value4Life+Cakes+%26Snacks/"
    "6.5243679,3.3782274/"
    "6.5231187,3.3785627/"
    "6.5232629,3.3801036/"
    "6.5196827,3.3821729/"
    "6.5170033,3.381582/"
    "6.5176764,3.3845833/"
    "@6.527022,3.3757121,15.79z/data="
    "!4m17!4m16"
    "!1m0!1m0!1m0"
    "!1m5!1m1!1s0x103b8d86a2503cb5:0x58589ba3a06a203b!2m2!1d3.3746015!2d6.527915"
    "!1m0!1m0!1m0!1m0!1m0!1m0"
    "!3e2"
)

# All-named Nairobi loop. The first stop also carries a nested entrance
# coordinate (!3m4!1m2!1d...!2d...) which must not become an extra waypoint.
NAIROBI_NAMED_URL = (
    "https://www.google.com/maps/dir/"
    "USIU+University+Gate+A/"
    "USIU+-+Africa+'Gate+B'/"
    "Pan+Africa+Christian+University/"
    "TRM+-+Thika+Road+Mall/"
    "Royal+Suburbs+by+TSAVO/"
    "La+Tessara+Lounge/"
    "KHETIAS+SUPERMARKET+Mirema/"
    "Roysambu+Roundabout/"
    "USIU+Rd/"
    "USIU+University+Gate+A/"
    "@-1.2180227,36.8801835,16z/data="
    "!4m67!4m66"
    "!1m10!1m1!1s0x182f15840c0dbeff:0x90b1bd8250731089"
    "!2m2!1d36.8792948!2d-1.2197484"
    "!3m4!1m2!1d36.8789166!2d-1.2191035!3s0x182f15f82cb9f3a9:0x98801a2c83cdbd78"
    "!1m5!1m1!1s0x182f3f4f3e9200f1:0xaa24e8d29006aaeb!2m2!1d36.8798788!2d-1.2138972"
    "!1m5!1m1!1s0x182f3e1e421d6089:0xc55a1d5173c915bf!2m2!1d36.8845086!2d-1.2159648"
    "!1m5!1m1!1s0x182f3fc955678a67:0x2c30e07746ac972a!2m2!1d36.8884244!2d-1.2195761"
    "!1m5!1m1!1s0x182f15d5e0b42a23:0xa927b00344458db3!2m2!1d36.8875405!2d-1.2176741"
    "!1m5!1m1!1s0x182f3f842f251475:0xd44eafaa66de8b47!2m2!1d36.8863757!2d-1.210833"
    "!1m5!1m1!1s0x182f3f607f74d0f1:0xf31b117875d8099e!2m2!1d36.8931847!2d-1.2132884"
    "!1m5!1m1!1s0x182f158b71a82ef1:0x292c05fed70f3a58!2m2!1d36.8911816!2d-1.2194661"
    "!1m5!1m1!1s0x182f15f1a793cc69:0xe86c1ce9acf53924!2m2!1d36.8833909!2d-1.2211537"
    "!1m5!1m1!1s0x182f15840c0dbeff:0x90b1bd8250731089!2m2!1d36.8792948!2d-1.2197484"
    "!3e2"
)


def test_extracts_mixed_literal_and_named_stops() -> None:
    points = extract_google_route_points(LAGOS_MIXED_URL)

    assert len(points) == 10
    assert points[0] == (3.3845827, 6.5176818)
    assert points[3] == (3.3746015, 6.527915)
    assert points[-1] == (3.3845833, 6.5176764)


def test_extracts_named_stops_without_entrance_waypoint() -> None:
    points = extract_google_route_points(NAIROBI_NAMED_URL)

    assert len(points) == 10
    assert points[0] == (36.8792948, -1.2197484)
    assert (36.8789166, -1.2191035) not in points
    assert points[-1] == (36.8792948, -1.2197484)


def test_extracts_ordered_stops_from_google_directions_data() -> None:
    # !1m3 (not !1m5): these fixtures only carry the coordinate message, so the
    # descendant budget must match the tokens that follow or the tree shifts.
    url = (
        "https://www.google.com/maps/dir/Start/Stop/Finish/"
        "@-1.2,36.8,15z/data="
        "!4m14!4m13"
        "!1m3!2m2!1d36.8792!2d-1.2197"
        "!1m3!2m2!1d36.8845!2d-1.2159"
        "!1m3!2m2!1d36.8792!2d-1.2197"
        "!3e2"
    )

    assert extract_google_route_points(url) == [
        (36.8792, -1.2197),
        (36.8845, -1.2159),
        (36.8792, -1.2197),
    ]


def test_extracts_literal_coordinate_path() -> None:
    url = "https://www.google.com/maps/dir/-1.2197,36.8792/-1.2159,36.8845"

    assert extract_google_route_points(url) == [
        (36.8792, -1.2197),
        (36.8845, -1.2159),
    ]


def test_falls_back_to_path_when_blob_stop_count_mismatches() -> None:
    # Three path literals, but the blob only describes two stops — guessing at
    # alignment would invent the wrong route, so path wins.
    url = (
        "https://www.google.com/maps/dir/"
        "6.5176818,3.3845827/"
        "6.5342071,3.3912936/"
        "6.5337804,3.3835126/"
        "@6.5,3.3,15z/data="
        "!4m10!4m9"
        "!1m3!2m2!1d3.3845827!2d6.5176818"
        "!1m3!2m2!1d3.3912936!2d6.5342071"
        "!3e2"
    )

    assert extract_google_route_points(url) == [
        (3.3845827, 6.5176818),
        (3.3912936, 6.5342071),
        (3.3835126, 6.5337804),
    ]


def test_rejects_google_place_link() -> None:
    with pytest.raises(RouteImportError, match="directions"):
        extract_google_route_points("https://www.google.com/maps/place/Nairobi")


@pytest.mark.asyncio
async def test_resolves_short_link_only_to_google_directions(monkeypatch) -> None:
    expanded = (
        "https://www.google.com/maps/dir/Start/Finish/@-1.2,36.8,15z/data="
        "!4m10!4m9"
        "!1m3!2m2!1d36.8!2d-1.2"
        "!1m3!2m2!1d36.9!2d-1.3"
        "!3e2"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": expanded})

    monkeypatch.setattr(
        "app.modules.runs.google_route_import._reject_private_google_resolution",
        lambda _url: None,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        resolved = await resolve_google_maps_url(
            "https://maps.app.goo.gl/example",
            client,
        )

    assert resolved == expanded


@pytest.mark.asyncio
async def test_routes_stops_as_geojson_feature() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["geometries"] == "geojson"
        return httpx.Response(
            200,
            json={
                "routes": [
                    {
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[36.8, -1.2], [36.85, -1.25], [36.9, -1.3]],
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        route = await route_points([(36.8, -1.2), (36.9, -1.3)], client)

    assert route["type"] == "Feature"
    assert route["geometry"]["type"] == "LineString"
    assert len(route["geometry"]["coordinates"]) == 3
