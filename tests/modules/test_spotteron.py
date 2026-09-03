import datetime
import json

from app.tasks.spotteron import (
    activity_end,
    activity_start,
    parse_spotteron_activity_id,
    route_linestring,
    spotteron_form_fields,
)


def test_route_linestring_accepts_feature_and_geometry() -> None:
    coordinates = [[18.4241, -33.9249], [18.4341, -33.9149]]
    feature = {
        "type": "Feature",
        "properties": {},
        "geometry": {"type": "LineString", "coordinates": coordinates},
    }

    assert route_linestring(feature) == {
        "type": "LineString",
        "coordinates": coordinates,
    }
    assert route_linestring(json.dumps(feature["geometry"])) == {
        "type": "LineString",
        "coordinates": coordinates,
    }
    assert route_linestring({"type": "Point", "coordinates": [18.4, -33.9]}) is None


def test_spotteron_form_fields_match_import_contract() -> None:
    geometry = {
        "type": "LineString",
        "coordinates": [[18.4241, -33.9249], [18.4341, -33.9149]],
    }
    start = activity_start(datetime.date(2026, 9, 12), datetime.time(9, 30))
    end = activity_end(datetime.date(2026, 9, 12))
    fields = spotteron_form_fields(
        run_id=42,
        title="Clean air run",
        description="A community monitoring run.",
        city="Cape Town",
        start=start,
        end=end,
        geometry=geometry,
    )

    assert start == "2026-09-12 09:30:00"
    assert end == "2026-09-12 23:59:00"
    assert fields["data[attributes][end]"] == end
    assert fields["data[attributes][type_id]"] == "10"
    assert fields["data[attributes][topic_id]"] == "67"
    assert fields["data[attributes][timezone]"] == "UTC"
    assert fields["data[attributes][source_id]"] == "42"
    assert fields["data[attributes][title][en-GB]"] == "Clean air run"
    assert fields["data[attributes][description][en-GB]"] == "A community monitoring run."
    assert json.loads(fields["data[attributes][geometry]"]) == geometry


def test_parse_spotteron_activity_id_from_jsonapi_or_flat_payload() -> None:
    assert parse_spotteron_activity_id({"id": 91}) == 91
    assert parse_spotteron_activity_id({"data": {"id": "91"}}) == 91
    assert parse_spotteron_activity_id({"ok": True}) is None
