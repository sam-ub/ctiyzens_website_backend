import datetime
import io
from types import SimpleNamespace

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from app.modules.runs.brief_facts import (
    aqi_band,
    highlights,
    parse_pg_text_array,
    rounded,
)
from app.modules.runs.brief_llm import _extract_text
from app.modules.runs.brief_pptx import build_pptx, filename_for
from app.modules.runs.brief_visuals import (
    chart_points,
    compose_coords,
    compose_map,
    gallery_urls,
    image_host_allowed,
    image_urls,
    looks_like_image,
    render_chart,
    report_hotspots,
)
from app.modules.runs.schemas import (
    AirQualityFacts,
    BriefHeat,
    BriefHeatBand,
    BriefHeatTile,
    BriefAnalysts,
    BriefChartWindow,
    BriefFactsOut,
    BriefHotspotCard,
    BriefHotspots,
    BriefHotspotShape,
    BriefNarrative,
    BriefPlainWords,
    BriefReportExtras,
    BriefSensorCard,
    BriefStat,
    BriefTextBlock,
    ObservationFacts,
    ObservationHighlight,
    SensorFacts,
    SensorReadingPoint,
)


def test_parse_pg_text_array_handles_quoted_and_plain_tags() -> None:
    assert parse_pg_text_array('{Traffic,"Waste management"}') == [
        "Traffic",
        "Waste management",
    ]
    assert parse_pg_text_array(None) == []
    assert parse_pg_text_array("{}") == []


def test_aqi_band_matches_portal_thresholds() -> None:
    assert aqi_band(8) == "Good"
    assert aqi_band(12) == "Good"
    assert aqi_band(20) == "Moderate"
    assert aqi_band(300) == "Hazardous"
    assert aqi_band(None) is None


def test_rounded_one_decimal() -> None:
    assert rounded(12.34) == 12.3
    assert rounded(None) is None


def test_extract_text_strips_json_fences() -> None:
    text = _extract_text(
        {
            "choices": [
                {
                    "message": {
                        "content": '```json\n{"headline": "Hi"}\n```',
                    }
                }
            ]
        }
    )
    assert text == '{"headline": "Hi"}'


def _observation_row(root_id: int, **overrides) -> SimpleNamespace:
    row = {
        "root_id": root_id,
        "description": None,
        "image": None,
        "images_path": None,
        "positive_features_spot": None,
        "negative_features_spot": None,
        "spotted_at": None,
    }
    row.update(overrides)
    return SimpleNamespace(**row)


def test_highlights_lead_with_photographed_observations() -> None:
    rows = [
        _observation_row(1, negative_features_spot="{Traffic}"),
        _observation_row(2, positive_features_spot="{Shade}"),
        _observation_row(
            3,
            negative_features_spot='{Waste,"Broken pavement",Noise,Fumes}',
            images_path=["media/kerb.jpg"],
            description="  Bags of waste on the kerb.  ",
        ),
    ]

    negatives = highlights(rows, positive=False)

    assert [item.root_id for item in negatives] == [3, 1]
    assert negatives[0].image_url.endswith("media/kerb.jpg")
    assert negatives[0].description == "Bags of waste on the kerb."
    assert negatives[0].tags == ["Waste", "Broken pavement", "Noise"]
    assert [item.root_id for item in highlights(rows, positive=True)] == [2]


def test_highlights_respect_the_limit() -> None:
    rows = [_observation_row(index, positive_features_spot="{Trees}") for index in range(6)]

    assert len(highlights(rows, positive=True)) == 3


def test_narrative_accepts_newline_findings() -> None:
    narrative = BriefNarrative.model_validate(
        {
            "headline": "A corridor worth acting on.",
            "what_we_did": "We ran a monitoring loop using the published run description.",
            "findings": "Mean PM2.5 was moderate.\nThe peak sat at a junction.",
            "lived_experience": "Runners tagged traffic.",
            "recommendations": "Calm the school-run traffic.",
            "ask": "Meet the transport office next month.",
        }
    )
    assert len(narrative.findings) == 2
    assert narrative.recommendations == ["Calm the school-run traffic."]


def _facts() -> BriefFactsOut:
    return BriefFactsOut(
        run_id=42,
        run_name="Lekki clean air morning",
        run_description="A youth run along the lagoon to map traffic pollution.",
        date=datetime.date(2026, 8, 9),
        starting_time=datetime.time(7, 30),
        city="Lagos",
        country="Nigeria",
        starting_address="Lekki Conservation Centre",
        hub_name="Lagos Hub",
        project_name=None,
        organiser_name="Zuri Kamau",
        distance_km=6.4,
        participant_count=24,
        air_quality=AirQualityFacts(
            sensor_count=2,
            sensor_names=["AirBeam-1"],
            sensors=[
                SensorFacts(
                    session_id=1,
                    name="AirBeam-1",
                    readings_count=2,
                    duration_minutes=10,
                    mean_pm2_5=20.0,
                    max_pm2_5=30.0,
                    min_pm2_5=10.0,
                    aqi_band="Moderate",
                    readings=[
                        SensorReadingPoint(
                            time=datetime.datetime(
                                2026, 8, 9, 7, 30, tzinfo=datetime.UTC
                            ),
                            pm2_5=10.0,
                        ),
                        SensorReadingPoint(
                            time=datetime.datetime(
                                2026, 8, 9, 7, 40, tzinfo=datetime.UTC
                            ),
                            pm2_5=30.0,
                        ),
                    ],
                    has_data=True,
                )
            ],
            readings_count=1200,
            duration_minutes=48,
            mean_pm2_5=28.4,
            max_pm2_5=91.0,
            min_pm2_5=9.1,
            aqi_band="Moderate",
            has_data=True,
        ),
        observations=ObservationFacts(
            total=18,
            snippets=["Heavy traffic at the junction."],
            positive_highlights=[
                ObservationHighlight(root_id=7, tags=["Shade"], description="Tree cover here.")
            ],
            negative_highlights=[
                ObservationHighlight(root_id=8, tags=["Waste"], description=None)
            ],
            has_data=True,
        ),
    )


def _narrative() -> BriefNarrative:
    return BriefNarrative(
        headline="Traffic pollution peaked at the junction.",
        what_we_did="Young Cityzens ran a monitoring loop along Lekki.",
        findings=["Mean PM2.5 sat in the moderate band.", "The peak sat at a junction."],
        lived_experience="Runners tagged traffic and waste as the main concerns.",
        recommendations=["Time school-run traffic calming for this corridor."],
        ask="Join a follow-up walk with the local transport office.",
    )


def _deck_text(payload: bytes) -> str:
    presentation = Presentation(io.BytesIO(payload))
    chunks: list[str] = []
    for slide in presentation.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                chunks.append(shape.text_frame.text)
    return "\n".join(chunks)


def test_pptx_export_is_a_powerpoint_file() -> None:
    payload = build_pptx(_facts(), _narrative())

    assert payload[:2] == b"PK"
    assert filename_for(_facts()).endswith(".pptx")
    assert "42" in filename_for(_facts())


def test_pptx_follows_the_on_screen_sections() -> None:
    payload = build_pptx(_facts(), _narrative())
    text = _deck_text(payload)

    assert "CITYZENS INSIGHT BRIEF" in text
    assert "Lekki clean air morning" in text
    assert "Introduction to the run" in text
    assert "Methodology" in text
    assert "Air-quality evidence" in text
    assert "What people observed" in text
    assert "What is working" in text
    assert "What needs attention" in text
    assert "Summary and recommendations" in text
    assert "Join a follow-up walk with the local transport office." in text
    presentation = Presentation(io.BytesIO(payload))
    pictures = [
        shape
        for slide in presentation.slides
        for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    # Template cover logo, plus the sensor chart. No coordinates, so the map is a placeholder.
    assert len(pictures) >= 2


def test_pptx_embeds_a_route_map_and_observation_photo() -> None:
    facts = _facts()
    facts.air_quality.sensors[0].readings[0].latitude = 6.45
    facts.air_quality.sensors[0].readings[0].longitude = 3.47
    facts.air_quality.sensors[0].readings[1].latitude = 6.47
    facts.air_quality.sensors[0].readings[1].longitude = 3.50
    facts.observations.positive_highlights[0].image_url = "https://dl.spotteron.com/m/s/shade.jpg"
    photo = render_chart(facts.air_quality.sensors[0].readings)
    assert photo is not None
    route = compose_map(facts.air_quality.sensors[0].readings, tiles={})
    assert route is not None and route.startswith(b"\x89PNG")

    payload = build_pptx(
        facts,
        _narrative(),
        images={"https://dl.spotteron.com/m/s/shade.jpg": photo},
        maps={"sensor-0": route},
    )
    presentation = Presentation(io.BytesIO(payload))
    pictures = [
        shape
        for slide in presentation.slides
        for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(pictures) >= 4
    assert "SHADE" in _deck_text(payload)


def _report() -> BriefReportExtras:
    start = datetime.datetime(2026, 8, 9, 7, 30, tzinfo=datetime.UTC).timestamp() * 1000
    minute = 60_000
    route = [(6.45 + i * 0.001, 3.47 + i * 0.001, 20.0 + i * 8) for i in range(20)]
    line = [(lat, lon) for lat, lon, _pm in route]
    return BriefReportExtras(
        glance=[
            BriefStat(label="Average PM2.5", value="28.4 µg/m³", note="Moderate · 1.9× the WHO daily guideline"),
            BriefStat(label="Time above WHO 15", value="64%", note="of readings"),
            BriefStat(label="Hotspots", value="2", note="worst 3.1× · Admiralty Way"),
            BriefStat(label="Observations", value="18", note="9 need attention · 6 working · 3 other"),
        ],
        time_label="Sensors 07:30–08:18",
        distance_label="6.1 km recorded",
        checks=BriefTextBlock(
            title="Data checks · 2 notes",
            items=["The run was listed to start at 07:00.", "AirBeam-2 stopped at 08:01."],
        ),
        metrics=[
            BriefStat(label="Mean PM2.5", value="28.4 µg/m³", note="Moderate"),
            BriefStat(label="Median PM2.5", value="22.0 µg/m³"),
            BriefStat(label="Peak PM2.5", value="160 µg/m³", note="07:52 · AirBeam-1"),
            BriefStat(label="Monitoring time", value="48 min"),
        ],
        plain=BriefPlainWords(
            title="In plain words",
            text="Most readings (55%) were in the Moderate range.",
            mix=[20, 55, 15, 10, 0, 0],
            mix_label="Good 20% · Moderate 55%",
            health_title="What this means for health",
            health=["Fine for most people."],
            note="PM2.5 is fine dust and smoke.",
        ),
        sensors=[
            BriefSensorCard(
                name="AirBeam-1",
                subtitle="07:30–08:18 · 1,200 readings",
                stats=[BriefStat(label="Mean", value="28.4"), BriefStat(label="Peak", value="160")],
                notes=["AirBeam-1 recorded in 2 sessions, merged here."],
                chart=[(start + i * minute, 20.0 + (140 if i == 22 else i)) for i in range(48)],
                track=route,
            )
        ],
        chart_start=start,
        chart_end=start + 48 * minute,
        windows=[BriefChartWindow(start=start + 20 * minute, end=start + 24 * minute, rank=1)],
        sensor_caption="Charts: 45-second medians.",
        hotspots=BriefHotspots(
            eyebrow="Hotspots",
            title="Where the air was much worse than the rest of the route",
            intro="We cut the route into 100 m pieces.",
            map_title="Hotspot map",
            legend=["Hotspot, solid = confirmed"],
            route=route,
            shapes=[
                BriefHotspotShape(rank=1, colour="#DC3B2A", confirmed=True, line=line[10:14], pin=line[12]),
                BriefHotspotShape(rank=2, colour="#E68A2A", confirmed=False, line=line[3:6], pin=line[4]),
            ],
            items=[
                BriefHotspotCard(
                    rank=1,
                    name="Admiralty Way",
                    where="1.00–1.40 km",
                    tags=["Stretch", "Confirmed by 2 of 2 sensors"],
                    levels=["3.1× the typical level", "Average 120 · Unhealthy"],
                    details=[BriefStat(label="When", value="07:50–07:54 · 400 m")],
                ),
                BriefHotspotCard(rank=2, name="Hotspot 2 · 300 m in", confirmed=False),
            ],
        ),
        heat_missing="Heat was not measured on this run.",
        linked=BriefTextBlock(title="Linked to the air", items=["4 observations were logged at the hotspots."]),
        analysts=BriefAnalysts(
            eyebrow="For analysts",
            title="Data and methods",
            columns=["Sensor", "Recorded", "Readings", "Mean", "Median", "P95", "Max"],
            rows=[["AirBeam-1", "07:30–08:18", "1,200", "28.4", "22.0", "90", "160"]],
            methods_title="Methods",
            methods=["PM2.5 categories: US EPA."],
        ),
    )


def test_pptx_shows_the_report_sections_worked_out_on_screen() -> None:
    report = _report()
    route = compose_coords(report.hotspots.route, {}, width=900, height=320, hotspots=report_hotspots(report))
    assert route is not None and route.startswith(b"\x89PNG")

    payload = build_pptx(
        _facts(), _narrative(), report=report, maps={"sensor-0": route, "hotspots": route}
    )
    text = _deck_text(payload)

    for expected in (
        "AVERAGE PM2.5",
        "Sensors 07:30–08:18",
        "6.1 km recorded",
        "Data checks · 2 notes",
        "IN PLAIN WORDS",
        "WHAT THIS MEANS FOR HEALTH",
        "MEDIAN PM2.5",
        "AirBeam-1 recorded in 2 sessions, merged here.",
        "Where the air was much worse than the rest of the route",
        "Admiralty Way",
        "3.1× the typical level",
        "Heat was not measured on this run.",
        "LINKED TO THE AIR",
        "Data and methods",
        "PM2.5 categories: US EPA.",
        "Summary and recommendations",
    ):
        assert expected in text, expected
    presentation = Presentation(io.BytesIO(payload))
    tables = [shape for slide in presentation.slides for shape in slide.shapes if shape.has_table]
    assert len(tables) == 1


def test_chart_draws_on_a_fixed_time_axis_with_capped_values() -> None:
    report = _report()
    sensor = report.sensors[0]
    chart = render_chart(
        chart_points(sensor.chart),
        start=report.chart_start,
        end=report.chart_end,
        windows=[(w.start, w.end, w.rank) for w in report.windows],
    )
    assert chart is not None and chart.startswith(b"\x89PNG")


def test_image_urls_keep_gallery_photos_off_the_evidence_cards() -> None:
    facts = _facts()
    facts.run_image = "https://cdn.example/run.jpg"
    facts.observations.positive_highlights[0].image_url = "https://dl.spotteron.com/m/s/shade.jpg"
    facts.observations.photo_urls = [
        "https://dl.spotteron.com/m/s/shade.jpg",
        "https://dl.spotteron.com/m/s/kerb.jpg",
        "https://dl.spotteron.com/m/s/extra.jpg",
    ]

    assert image_urls(facts) == [
        "https://cdn.example/run.jpg",
        "https://dl.spotteron.com/m/s/shade.jpg",
        "https://dl.spotteron.com/m/s/kerb.jpg",
        "https://dl.spotteron.com/m/s/extra.jpg",
    ]
    assert gallery_urls(facts) == [
        "https://dl.spotteron.com/m/s/kerb.jpg",
        "https://dl.spotteron.com/m/s/extra.jpg",
    ]


def test_spotteron_photos_without_a_content_type_are_kept() -> None:
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 16

    assert looks_like_image("", jpeg)
    assert looks_like_image("application/octet-stream", jpeg)
    assert looks_like_image("image/jpeg; charset=binary", b"")
    assert not looks_like_image("", b"<html>not a photo</html>")
    assert not looks_like_image("text/html", jpeg)


def test_remote_image_hosts_are_limited() -> None:
    assert image_host_allowed("https://dl.spotteron.com/m/s/a.jpg", initial=True)
    assert not image_host_allowed("http://dl.spotteron.com/m/s/a.jpg", initial=True)
    assert not image_host_allowed("https://169.254.169.254/latest", initial=True)
    assert not image_host_allowed("https://localhost/secret.png", initial=False)


def test_pptx_is_built_on_the_cityzens_template() -> None:
    payload = build_pptx(_facts(), _narrative())
    presentation = Presentation(io.BytesIO(payload))
    slides = list(presentation.slides)

    # 13.333 × 7.5 in, scaled up from the Google Slides template.
    assert round(presentation.slide_width / 914400, 2) == 13.33
    # Cover: the template's logo; last slide: the template's "Thank you".
    assert any(shape.shape_type == MSO_SHAPE_TYPE.PICTURE for shape in slides[0].shapes)
    assert "Thank You" in "".join(
        shape.text_frame.text for shape in slides[-1].shapes if shape.has_text_frame
    )
    # The template's own sample slides are not left in the deck.
    assert "The UrbanBetter Cityzens initiative" not in _deck_text(payload)
    assert "AT A GLANCE" in _deck_text(payload)


def test_pptx_shows_heat_stress_when_the_report_sends_it() -> None:
    report = _report()
    report.heat = BriefHeat(
        section_title="Heat stress, temperature and humidity",
        note="The heat index is how hot it feels in the shade.",
        tiles=[BriefHeatTile(label="Typical feels-like", value="35.8 °C", note="Extreme caution", colour="#E68A2A")],
        time_title="Time at each heat level",
        bands=[
            BriefHeatBand(label="Caution", minutes=8, colour="#E3C42A"),
            BriefHeatBand(label="Extreme caution", minutes=57, colour="#E68A2A"),
        ],
        finding="The walk mostly felt like 35.8 °C (Extreme caution).",
        hotspots_title="Heat hotspots",
        hotspots_intro="We cut the route into 200 m pieces.",
        hotspot_items=[
            BriefHotspotCard(
                rank=1,
                name="Pariola Street",
                levels=["+3 °C hotter than around it", "Felt like 38.9 °C · Extreme caution"],
            )
        ],
        checks_title="Heat data checks",
        checks=["4 heat loggers matched to an AirBeam route."],
    )
    text = _deck_text(build_pptx(_facts(), _narrative(), report=report))

    assert "Heat stress, temperature and humidity" in text
    assert "35.8 °C" in text
    assert "Extreme caution · 57 min" in text
    assert "Pariola Street" in text
    assert "HEAT DATA CHECKS" in text


def test_long_text_shrinks_instead_of_being_cut() -> None:
    narrative = _narrative()
    narrative.what_we_did = "We walked the route and logged what we saw. " * 18
    text = _deck_text(build_pptx(_facts(), narrative))

    assert narrative.what_we_did.strip().split()[-1] in text
    assert "…" not in text.split("Introduction to the run", 1)[1].split("Methodology", 1)[0]


def test_wordpress_run_photos_are_allowed() -> None:
    assert image_host_allowed(
        "https://cityzens.urbanbetter.science/wp-content/uploads/run.jpg", initial=True
    )
    assert not image_host_allowed("https://example.com/run.jpg", initial=True)
