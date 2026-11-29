import datetime
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.models.spotteron import observation_point
from app.modules.scoping.cities import CITIES
from app.modules.scoping.observations import (
    feature_key,
    media_urls,
    months_before,
    observation_detail,
    summarise,
)

LAGOS = CITIES["lagos"]


def _row(root_id, *, positive=None, negative=None, lat=Decimal("6.5"), lon=Decimal("3.4"), **extra):
    return SimpleNamespace(
        root_id=root_id,
        latitude=lat,
        longitude=lon,
        spotted_at=extra.get("spotted_at", datetime.datetime(2026, 5, 1, 9, 30)),
        description=extra.get("description"),
        image=extra.get("image"),
        images_path=extra.get("images_path"),
        positive_features_spot=positive,
        negative_features_spot=negative,
    )


def test_months_before_keeps_the_day_or_falls_back_to_the_month_end():
    assert months_before(datetime.date(2026, 11, 23), 24) == datetime.date(2024, 11, 23)
    assert months_before(datetime.date(2026, 3, 31), 1) == datetime.date(2026, 2, 28)
    assert months_before(datetime.date(2026, 1, 15), 2) == datetime.date(2025, 11, 15)


def test_feature_keys_ignore_case_and_slash_spacing():
    assert feature_key("Construction/Dust ") == "construction / dust"
    assert feature_key("Waste  management") == "waste management"


def test_summarise_counts_features_per_group_and_skips_untagged_rows():
    rows = [
        _row(1, negative='{"Waste management",Traffic}', positive='{"street trees"}', image="a/b.jpg"),
        _row(2, negative="{Waste management}", description="  Dumped bags  ", images_path=["c/d.jpg"]),
        _row(3),  # no features: never reachable through a filter
        _row(4, positive="{aesthetics}", lat=None),  # no position
    ]
    out = summarise(LAGOS, datetime.date(2024, 11, 23), rows)

    assert out.city == "lagos"
    assert [o.id for o in out.observations] == [1, 2]
    assert [(f.key, f.label, f.count) for f in out.negative_features] == [
        ("waste management", "Waste management", 2),
        ("traffic", "Traffic", 1),
    ]
    assert [(f.key, f.count) for f in out.positive_features] == [("street trees", 1)]
    first, second = out.observations
    assert first.negative == ["waste management", "traffic"]
    assert first.positive == ["street trees"]
    assert first.image_url == "https://dl.spotteron.com/m/s/a/b.jpg"
    assert second.image_url == "https://dl.spotteron.com/m/s/c/d.jpg"
    assert second.description == "Dumped bags"
    assert second.positive == []


def test_long_descriptions_are_shortened():
    out = summarise(LAGOS, datetime.date(2024, 11, 23), [_row(1, positive="{other}", description="x" * 1000)])
    assert len(out.observations[0].description) == 400
    assert out.observations[0].description.endswith("…")


def test_observation_point_matches_the_index_expression():
    sql = str(observation_point().compile(dialect=postgresql.dialect()))
    assert sql == "ST_SetSRID(ST_MakePoint(spotteron_api.longitude, spotteron_api.latitude), 4326)"


def test_media_urls_drop_placeholders_and_repeats():
    assert media_urls(
        [
            "000067/2025/01/12/abc",
            '"No gallery ID found for root_id 1071485"',
            "000067/2025/01/12/abc",
            None,
            "https://example.org/x.jpg",
        ]
    ) == ["https://dl.spotteron.com/m/s/000067/2025/01/12/abc", "https://example.org/x.jpg"]


def test_observation_detail_splits_sides_and_links_only_a_published_run():
    row = SimpleNamespace(
        root_id=7,
        latitude=Decimal("5.6"),
        longitude=Decimal("-0.17"),
        spotted_at=datetime.datetime(2026, 5, 3, 8, 27),
        observation_type_on_the_move=" urbanbetter hub activity ",
        description="",
        image="p/1",
        images_path=["p/1", "p/2"],
        audios_path=['"No gallery audio ID found for root_id 7"', "a/1"],
        positive_features_spot='{"open spaces"}',
        positive_aspects_of_feature='{"Pleasant view"}',
        positive_feature_aspect_description_text=None,
        negative_features_spot='{"Waste management",Traffic}',
        negative_aspects_feature='{"Bad smells","Improper waste disposal","bad smells"}',
        negative_aspects_feature_description_text=" Bins overflowing ",
    )
    run = SimpleNamespace(id=3, run_name="Accra walk", date=datetime.date(2026, 5, 3), public_slug="accra-walk")

    out = observation_detail(row, run)

    assert out.observation_type == "urbanbetter hub activity"
    assert out.description is None
    assert out.photos == ["https://dl.spotteron.com/m/s/p/1", "https://dl.spotteron.com/m/s/p/2"]
    assert out.voice_notes == ["https://dl.spotteron.com/m/s/a/1"]
    assert out.positive.features == ["Open spaces"]
    assert out.positive.aspects == ["Pleasant view"]
    assert out.negative.features == ["Waste management", "Traffic"]
    assert out.negative.aspects == ["Bad smells", "Improper waste disposal"]
    assert out.negative.note == "Bins overflowing"
    assert out.run is not None and out.run.public_slug == "accra-walk"
    assert observation_detail(row, None).run is None
