"""Build an unbranded insight-brief PowerPoint from facts + narrative."""
from __future__ import annotations

import io
import re
from datetime import date, datetime, time

from pptx import Presentation
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from app.modules.runs.schemas import BriefFactsOut, BriefNarrative

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def filename_for(facts: BriefFactsOut) -> str:
    slug = _SLUG_RE.sub("-", (facts.run_name or "run").lower()).strip("-")
    slug = slug[:40] or "run"
    return f"cityzens-brief-{facts.run_id}-{slug}.pptx"


def _when(value_date: date | None, value_time: time | None) -> str:
    if value_date and value_time:
        return datetime.combine(value_date, value_time).strftime("%d %b %Y · %H:%M")
    if value_date:
        return value_date.strftime("%d %b %Y")
    return "Date not recorded"


def _add_title(slide, title: str, subtitle: str | None = None) -> None:
    box = slide.shapes.add_textbox(Inches(0.6), Inches(0.35), Inches(12.1), Inches(1.1))
    frame = box.text_frame
    frame.word_wrap = True
    run = frame.paragraphs[0].add_run()
    run.text = title
    run.font.size = Pt(28)
    run.font.bold = True
    if subtitle:
        extra = frame.add_paragraph()
        extra_run = extra.add_run()
        extra_run.text = subtitle
        extra_run.font.size = Pt(14)


def _add_body(slide, lines: list[str], *, top: float = 1.6) -> None:
    box = slide.shapes.add_textbox(Inches(0.6), Inches(top), Inches(12.1), Inches(5.4))
    frame = box.text_frame
    frame.word_wrap = True
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.space_after = Pt(10)
        run = paragraph.add_run()
        run.text = line
        run.font.size = Pt(16)


def _bullets(items: list[str]) -> list[str]:
    return [f"• {item}" for item in items]


def build_pptx(facts: BriefFactsOut, narrative: BriefNarrative) -> bytes:
    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    blank = presentation.slide_layouts[6]
    air = facts.air_quality
    observations = facts.observations
    where = ", ".join(part for part in (facts.city, facts.country) if part) or "Location not recorded"
    hub = facts.hub_name or facts.city or "Unassigned hub"

    cover = presentation.slides.add_slide(blank)
    _add_title(cover, narrative.headline, "Cityzens insight brief")
    _add_body(
        cover,
        [
            facts.run_name or f"Run {facts.run_id}",
            _when(facts.date, facts.starting_time),
            f"{hub} · {where}",
            facts.project_name or "",
        ],
        top=2.0,
    )

    activity = presentation.slides.add_slide(blank)
    _add_title(activity, "The activation", facts.run_name)
    activity_lines = [
        facts.run_description or "No description was recorded for this run.",
        f"Participants: {facts.participant_count}",
        f"Distance: {facts.distance_km} km" if facts.distance_km is not None else "Distance: not recorded",
        f"Start: {facts.starting_address or 'not recorded'}",
        f"Organised by: {facts.organiser_name or 'not recorded'}",
        f"Sensors: {air.sensor_count}" + (f" ({', '.join(air.sensor_names)})" if air.sensor_names else ""),
    ]
    _add_body(activity, activity_lines)

    did = presentation.slides.add_slide(blank)
    _add_title(did, "What we did")
    _add_body(did, [narrative.what_we_did])

    air_slide = presentation.slides.add_slide(blank)
    _add_title(air_slide, "Air quality snapshot")
    if air.has_data:
        peak = air.peak
        peak_line = "Peak reading not isolated."
        if peak is not None:
            when = peak.time.strftime("%H:%M") if peak.time else "unspecified time"
            peak_line = f"Peak PM2.5: {peak.pm2_5} µg/m³ at {when}"
            if peak.air_quality:
                peak_line += f" ({peak.air_quality})"
        _add_body(
            air_slide,
            [
                f"Mean PM2.5: {air.mean_pm2_5} µg/m³ · {air.aqi_band or 'band unknown'}",
                f"Range: {air.min_pm2_5} – {air.max_pm2_5} µg/m³",
                peak_line,
                f"Readings: {air.readings_count}",
                f"Duration: {air.duration_minutes} minutes"
                if air.duration_minutes is not None
                else "Duration: not recorded",
                "Citizen-science sensors, not a regulatory monitor.",
            ],
        )
    else:
        _add_body(
            air_slide,
            ["No AirBeam readings were linked to this run.", "Do not infer air quality numbers."],
        )

    noticed = presentation.slides.add_slide(blank)
    _add_title(noticed, "What people noticed")
    if observations.has_data:
        tags = [f"{item.label} ({item.count})" for item in observations.negative_tags[:5]]
        pos = [f"{item.label} ({item.count})" for item in observations.positive_tags[:5]]
        _add_body(
            noticed,
            [
                narrative.lived_experience,
                f"Observations: {observations.total}",
                f"Concerns: {', '.join(tags) or 'none tagged'}",
                f"Assets: {', '.join(pos) or 'none tagged'}",
            ],
        )
    else:
        _add_body(noticed, [narrative.lived_experience, "No Spotteron observations were linked to this run."])

    findings = presentation.slides.add_slide(blank)
    _add_title(findings, "Findings")
    _add_body(findings, _bullets(narrative.findings))

    recs = presentation.slides.add_slide(blank)
    _add_title(recs, "Recommendations")
    _add_body(recs, _bullets(narrative.recommendations))

    ask = presentation.slides.add_slide(blank)
    _add_title(ask, "Ask")
    _add_body(ask, [narrative.ask])

    close = presentation.slides.add_slide(blank)
    _add_title(close, "Notes")
    _add_body(
        close,
        [
            "This brief summarises one Cityzens activation.",
            "Air readings come from portable sensors carried on the run.",
            "They are indicative, not a substitute for official monitoring.",
        ],
    )
    footer = close.shapes.add_textbox(Inches(0.6), Inches(6.6), Inches(12.1), Inches(0.4))
    footer_run = footer.text_frame.paragraphs[0].add_run()
    footer_run.text = "Cityzens · UrbanBetter"
    footer_run.font.size = Pt(12)
    footer.text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT

    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()
