"""Import a walking route from a shared Google Maps directions URL.

Google does not expose a supported "share URL to polyline" API. Shared
directions URLs do, however, include their ordered stops as longitude/latitude
pairs (and sometimes named places). This module extracts those stops and asks
an OpenStreetMap routing service for a pedestrian LineString that the existing
run editor can use.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

from app.core.config import settings

GOOGLE_MAPS_HOSTS = {
    "google.com",
    "www.google.com",
    "maps.google.com",
    "maps.app.goo.gl",
}
MAX_REDIRECTS = 4
MAX_ROUTE_STOPS = 50
# Google's data= encoding: !<field><type><value>, where type "m" is a message
# whose value is how many descendant tokens it owns (itself counts as 1).
DATA_TOKEN = re.compile(r"!(\d+)([a-zA-Z])([^!]*)")
PATH_COORDINATE = re.compile(r"^(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)$")
DATA_BLOB = re.compile(r"(?:[?&/]|^)data=([^&]*)")


class RouteImportError(ValueError):
    """The submitted link is valid input, but cannot be imported."""


class RouteRoutingError(RuntimeError):
    """The external map or routing service could not complete the import."""


@dataclass(slots=True)
class DataNode:
    field: int
    type: str
    value: str | list[DataNode]


def _normalise_host(host: str | None) -> str:
    return (host or "").rstrip(".").lower()


def _is_allowed_google_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and _normalise_host(parsed.hostname) in GOOGLE_MAPS_HOSTS


def _reject_private_google_resolution(url: str) -> None:
    """Defence in depth if an allowed Google hostname is poisoned locally."""
    hostname = urlparse(url).hostname
    if not hostname:
        raise RouteImportError("Enter a valid Google Maps link.")
    try:
        addresses = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise RouteRoutingError("Google Maps could not be reached.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise RouteImportError("The Google Maps link resolved to an unsafe address.")


def _decode_nested(value: str, rounds: int = 3) -> str:
    for _ in range(rounds):
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    return value


def unwrap_google_url(url: str) -> str:
    """Unwrap Google's consent page when it appears in a redirect chain."""
    decoded = _decode_nested(url)
    parsed = urlparse(decoded)
    if _normalise_host(parsed.hostname) == "consent.google.com":
        continued = parse_qs(parsed.query).get("continue", [])
        if continued:
            return _decode_nested(continued[0])
    return decoded


async def resolve_google_maps_url(url: str, client: httpx.AsyncClient) -> str:
    """Resolve only allow-listed Google redirects, never arbitrary URLs."""
    current = unwrap_google_url(url.strip())
    if not _is_allowed_google_url(current):
        raise RouteImportError("Use a valid Google Maps directions link.")

    for _ in range(MAX_REDIRECTS + 1):
        current = unwrap_google_url(current)
        if not _is_allowed_google_url(current):
            raise RouteImportError("The link redirected outside Google Maps.")
        if "/maps/dir/" in urlparse(current).path:
            return current

        _reject_private_google_resolution(current)
        try:
            response = await client.get(
                current,
                follow_redirects=False,
                headers={"User-Agent": "Mozilla/5.0 (compatible; CityzensRouteImporter/1.0)"},
            )
        except httpx.HTTPError as exc:
            raise RouteRoutingError("Google Maps could not be reached.") from exc

        if response.is_redirect:
            location = response.headers.get("location")
            if not location:
                break
            current = urljoin(current, location)
            continue
        break

    raise RouteImportError(
        "This link does not contain Google Maps directions. Share a route, not a place or pin."
    )


def _path_stop_coordinates(url: str) -> list[tuple[float, float] | None]:
    """Ordered path stops: literal ``lat,lng`` becomes a point, names stay empty."""
    path = _decode_nested(urlparse(url).path)
    if "/maps/dir/" not in path:
        return []
    route_path = path.split("/maps/dir/", 1)[1].split("/@", 1)[0].split("/data=", 1)[0]
    stops: list[tuple[float, float] | None] = []
    for segment in route_path.split("/"):
        if not segment:
            continue
        match = PATH_COORDINATE.fullmatch(segment.strip())
        if match:
            latitude, longitude = (float(match.group(1)), float(match.group(2)))
            stops.append((longitude, latitude))
        else:
            stops.append(None)
    return stops


def _parse_data_nodes(tokens: list[tuple[str, str, str]], budget: int) -> list[DataNode]:
    """Consume ``budget`` descendant slots from a flat token stream into a tree."""
    nodes: list[DataNode] = []
    used = 0
    while used < budget and tokens:
        field_s, typ, raw = tokens.pop(0)
        field = int(field_s)
        if typ == "m":
            child_budget = int(raw or "0")
            children = _parse_data_nodes(tokens, child_budget)
            nodes.append(DataNode(field=field, type=typ, value=children))
            used += 1 + child_budget
        else:
            nodes.append(DataNode(field=field, type=typ, value=raw))
            used += 1
    return nodes


def _parse_data_tree(data_blob: str) -> list[DataNode]:
    tokens = DATA_TOKEN.findall(data_blob)
    root: list[DataNode] = []
    while tokens:
        field_s, typ, raw = tokens.pop(0)
        field = int(field_s)
        if typ == "m":
            children = _parse_data_nodes(tokens, int(raw or "0"))
            root.append(DataNode(field=field, type=typ, value=children))
        else:
            root.append(DataNode(field=field, type=typ, value=raw))
    return root


def _coordinate_from_point_message(node: DataNode) -> tuple[float, float] | None:
    if node.type != "m" or not isinstance(node.value, list):
        return None
    longitude = latitude = None
    for child in node.value:
        if child.type != "d":
            continue
        if child.field == 1:
            longitude = float(child.value)  # type: ignore[arg-type]
        elif child.field == 2:
            latitude = float(child.value)  # type: ignore[arg-type]
    if longitude is None or latitude is None:
        return None
    return longitude, latitude


def _primary_stop_coordinate(stop: DataNode) -> tuple[float, float] | None:
    """Use the stop's own field-2 point, never a nested entrance (field 3)."""
    if stop.type != "m" or not isinstance(stop.value, list):
        return None
    for child in stop.value:
        if child.field == 2 and child.type == "m":
            return _coordinate_from_point_message(child)
    return None


def _find_stop_messages(nodes: list[DataNode]) -> list[DataNode]:
    """Pick the longest run of field-1 stop messages in the directions tree."""
    best: list[DataNode] = []

    def walk(children: list[DataNode]) -> None:
        nonlocal best
        stops = [node for node in children if node.field == 1 and node.type == "m"]
        if len(stops) > len(best):
            best = stops
        for node in children:
            if node.type == "m" and isinstance(node.value, list):
                walk(node.value)

    walk(nodes)
    return best


def _blob_stop_coordinates(url: str) -> list[tuple[float, float] | None]:
    decoded = _decode_nested(url)
    match = DATA_BLOB.search(decoded)
    if not match:
        return []
    tree = _parse_data_tree(match.group(1))
    return [_primary_stop_coordinate(stop) for stop in _find_stop_messages(tree)]


def _validate_point(point: tuple[float, float]) -> tuple[float, float]:
    longitude, latitude = point
    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
        raise RouteImportError("The Google Maps link contains invalid coordinates.")
    return point


def _dedupe_consecutive(
    points: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    deduplicated: list[tuple[float, float]] = []
    for point in points:
        validated = _validate_point(point)
        if not deduplicated or validated != deduplicated[-1]:
            deduplicated.append(validated)
    return deduplicated


def _merge_path_and_blob_stops(
    path_stops: list[tuple[float, float] | None],
    blob_stops: list[tuple[float, float] | None],
) -> list[tuple[float, float]]:
    """Align path segments with blob stops by position; never invent pairings."""
    if path_stops and blob_stops and len(path_stops) == len(blob_stops):
        merged: list[tuple[float, float]] = []
        missing = 0
        for path_point, blob_point in zip(path_stops, blob_stops, strict=True):
            point = path_point or blob_point
            if point is None:
                missing += 1
                continue
            merged.append(point)
        if missing and len(merged) < 2:
            raise RouteImportError(
                f"Only {len(merged)} of {len(path_stops)} route stops could be resolved."
            )
        return _dedupe_consecutive(merged)

    path_points = _dedupe_consecutive([point for point in path_stops if point is not None])
    blob_points = _dedupe_consecutive([point for point in blob_stops if point is not None])

    # Counts disagree or one side is empty — prefer path literals, then blob.
    if len(path_points) >= 2:
        return path_points
    if len(blob_points) >= 2:
        return blob_points

    found = max(len(path_points), len(blob_points))
    if found == 0:
        raise RouteImportError(
            "The route's stops could not be read. Try copying the full Google Maps directions URL."
        )
    raise RouteImportError(
        f"Only {found} route stop could be resolved."
        if found == 1
        else f"Only {found} route stops could be resolved."
    )


def extract_google_route_points(url: str) -> list[tuple[float, float]]:
    """Return ordered ``(longitude, latitude)`` stops from a directions URL."""
    expanded = unwrap_google_url(url)
    if not _is_allowed_google_url(expanded) or "/maps/dir/" not in urlparse(expanded).path:
        raise RouteImportError("This is not a Google Maps directions link.")

    points = _merge_path_and_blob_stops(
        _path_stop_coordinates(expanded),
        _blob_stop_coordinates(expanded),
    )
    if len(points) < 2:
        raise RouteImportError(
            "The route's stops could not be read. Try copying the full Google Maps directions URL."
        )
    if len(points) > MAX_ROUTE_STOPS:
        raise RouteImportError(f"Routes may contain at most {MAX_ROUTE_STOPS} stops.")
    return points


async def route_points(
    points: list[tuple[float, float]],
    client: httpx.AsyncClient,
) -> dict[str, Any]:
    coordinate_path = ";".join(f"{longitude},{latitude}" for longitude, latitude in points)
    endpoint = f"{settings.ROUTING_API_URL.rstrip('/')}/{coordinate_path}"
    try:
        response = await client.get(
            endpoint,
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise RouteRoutingError("The walking route service is temporarily unavailable.") from exc

    routes = payload.get("routes") if isinstance(payload, dict) else None
    geometry = routes[0].get("geometry") if routes and isinstance(routes[0], dict) else None
    if (
        not isinstance(geometry, dict)
        or geometry.get("type") != "LineString"
        or not isinstance(geometry.get("coordinates"), list)
        or len(geometry["coordinates"]) < 2
    ):
        raise RouteImportError("No walkable route was found between those Google Maps stops.")

    return {
        "type": "Feature",
        "properties": {"source": "google-maps-import"},
        "geometry": geometry,
    }


async def import_google_route(url: str) -> dict[str, Any]:
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        expanded = await resolve_google_maps_url(url, client)
        points = extract_google_route_points(expanded)
        return await route_points(points, client)
