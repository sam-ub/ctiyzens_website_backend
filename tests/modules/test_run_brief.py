import datetime

from app.modules.runs.brief_facts import aqi_band, parse_pg_text_array, rounded
from app.modules.runs.brief_llm import _extract_text
from app.modules.runs.brief_pptx import build_pptx, filename_for
from app.modules.runs.schemas import (
    AirQualityFacts,
    BriefFactsOut,
    BriefNarrative,
    ObservationFacts,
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
        {"candidates": [{"content": {"parts": [{"text": '```json\n{"headline": "Hi"}\n```'}]}}]}
    )
    assert text == '{"headline": "Hi"}'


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
            has_data=True,
        ),
    )


def test_pptx_export_is_a_powerpoint_file() -> None:
    narrative = BriefNarrative(
        headline="Traffic pollution peaked at the junction.",
        what_we_did="Young Cityzens ran a monitoring loop along Lekki.",
        findings=["Mean PM2.5 sat in the moderate band.", "The peak sat at a junction."],
        lived_experience="Runners tagged traffic and waste as the main concerns.",
        recommendations=["Time school-run traffic calming for this corridor."],
        ask="Join a follow-up walk with the local transport office.",
    )

    payload = build_pptx(_facts(), narrative)

    assert payload[:2] == b"PK"
    assert filename_for(_facts()).endswith(".pptx")
    assert "42" in filename_for(_facts())
