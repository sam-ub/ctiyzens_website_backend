"""Build a Cityzens insight-brief PowerPoint from facts + narrative."""
from __future__ import annotations

import io
import re
from datetime import date, datetime, time

from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from app.modules.runs.schemas import BriefFactsOut, BriefNarrative

_SLUG_RE = re.compile(r"[^a-z0-9]+")
NAVY = RGBColor(1, 19, 67)
ORANGE = RGBColor(244, 123, 32)
MUTED = RGBColor(91, 103, 125)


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
    accent = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.16), Inches(7.5)
    )
    accent.fill.solid()
    accent.fill.fore_color.rgb = ORANGE
    accent.line.fill.background()
    box = slide.shapes.add_textbox(Inches(0.6), Inches(0.35), Inches(12.1), Inches(1.1))
    frame = box.text_frame
    frame.word_wrap = True
    run = frame.paragraphs[0].add_run()
    run.text = title
    run.font.size = Pt(28)
    run.font.bold = True
    run.font.color.rgb = NAVY
    if subtitle:
        extra = frame.add_paragraph()
        extra_run = extra.add_run()
        extra_run.text = subtitle
        extra_run.font.size = Pt(14)
        extra_run.font.color.rgb = ORANGE


def _add_body(
    slide, lines: list[str], *, top: float = 1.6, width: float = 12.1
) -> None:
    box = slide.shapes.add_textbox(Inches(0.6), Inches(top), Inches(width), Inches(5.4))
    frame = box.text_frame
    frame.word_wrap = True
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.space_after = Pt(10)
        run = paragraph.add_run()
        run.text = line
        run.font.size = Pt(16)
        run.font.color.rgb = MUTED


def _add_sensor_chart(slide, sensor) -> None:
    if len(sensor.readings) < 2:
        _add_body(slide, ["No chart readings were available for this sensor."], top=3.2)
        return
    chart_data = ChartData()
    chart_data.categories = [
        point.time.strftime("%H:%M") for point in sensor.readings
    ]
    chart_data.add_series("PM2.5", [point.pm2_5 for point in sensor.readings])
    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.LINE,
        Inches(0.75),
        Inches(2.45),
        Inches(11.85),
        Inches(4.25),
        chart_data,
    ).chart
    chart.has_legend = False
    chart.value_axis.has_title = True
    chart.value_axis.axis_title.text_frame.text = "PM2.5 (µg/m³)"
    chart.value_axis.minimum_scale = 0
    chart.category_axis.tick_labels.font.size = Pt(9)
    chart.value_axis.tick_labels.font.size = Pt(9)
    series = chart.series[0]
    series.format.line.color.rgb = ORANGE
    series.format.line.width = Pt(2.25)


def _bullets(items: list[str]) -> list[str]:
    return [f"• {item}" for item in items]


def _add_picture(slide, image: bytes, left: float, top: float, width: float, height: float) -> bool:
    """Place an image, reporting whether Pillow could decode it."""
    try:
        slide.shapes.add_picture(
            io.BytesIO(image), Inches(left), Inches(top), width=Inches(width), height=Inches(height)
        )
    except (OSError, ValueError):
        return False
    return True


def _highlight_lines(highlights) -> list[str]:
    lines = []
    for highlight in highlights:
        text = ", ".join(highlight.tags) or "tagged observation"
        description = (highlight.description or "").strip()
        if description:
            text = f"{text} — {description[:120]}"
        lines.append(f"• {text}")
    return lines


def build_pptx(
    facts: BriefFactsOut,
    narrative: BriefNarrative,
    *,
    observation_images: list[bytes] | None = None,
    cover_image: bytes | None = None,
) -> bytes:
    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    blank = presentation.slide_layouts[6]
    air = facts.air_quality
    observations = facts.observations
    where = ", ".join(part for part in (facts.city, facts.country) if part) or "Location not recorded"
    hub = facts.hub_name or facts.city or "Unassigned hub"

    cover = presentation.slides.add_slide(blank)
    _add_title(cover, facts.run_name or f"Run {facts.run_id}", "Cityzens insight brief")
    cover_has_image = cover_image is not None and _add_picture(
        cover, cover_image, left=7.15, top=1.75, width=5.45, height=4.1
    )
    _add_body(
        cover,
        [
            narrative.headline,
            _when(facts.date, facts.starting_time),
            f"{hub} · {where}",
            facts.project_name or "",
        ],
        top=2.0,
        width=6.1 if cover_has_image else 12.1,
    )

    introduction = presentation.slides.add_slide(blank)
    _add_title(introduction, "Introduction to the run", facts.run_name)
    introduction_has_image = cover_image is not None and _add_picture(
        introduction, cover_image, left=8.05, top=1.75, width=4.55, height=3.4
    )
    _add_body(
        introduction,
        [
            narrative.what_we_did,
            f"When: {_when(facts.date, facts.starting_time)}",
            f"Where: {facts.starting_address or where}",
            f"Participants: {facts.participant_count}",
            f"Organised by: {facts.organiser_name or 'not recorded'}",
            f"Purpose: {facts.run_description or 'No run description was recorded.'}",
        ],
        width=7.0 if introduction_has_image else 12.1,
    )

    methodology = presentation.slides.add_slide(blank)
    _add_title(methodology, "Methodology", "How the evidence was collected")
    methodology_lines = [
        f"Participants: {facts.participant_count}",
        f"Portable sensors: {air.sensor_count}",
        f"PM2.5 readings: {air.readings_count:,}",
        f"Mobile app observations: {observations.total}",
        (
            f"Monitoring duration: {air.duration_minutes} minutes"
            if air.duration_minutes is not None
            else "Monitoring duration: not recorded"
        ),
        "",
        "Readings by sensor:",
        *[
            f"• {sensor.name}: {sensor.readings_count:,} readings"
            for sensor in air.sensors
        ],
    ]
    _add_body(methodology, methodology_lines)

    air_slide = presentation.slides.add_slide(blank)
    _add_title(air_slide, "Air-quality evidence", "Summary across all sensors")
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

    for index, sensor in enumerate(air.sensors, start=1):
        sensor_slide = presentation.slides.add_slide(blank)
        _add_title(
            sensor_slide,
            sensor.name,
            f"Sensor {index} · PM2.5 through the activation",
        )
        summary = sensor_slide.shapes.add_textbox(
            Inches(0.75), Inches(1.55), Inches(11.85), Inches(0.55)
        )
        summary_run = summary.text_frame.paragraphs[0].add_run()
        summary_run.text = (
            f"Mean {sensor.mean_pm2_5 if sensor.mean_pm2_5 is not None else '—'} µg/m³     "
            f"Peak {sensor.max_pm2_5 if sensor.max_pm2_5 is not None else '—'} µg/m³     "
            f"Range {sensor.min_pm2_5 if sensor.min_pm2_5 is not None else '—'}–"
            f"{sensor.max_pm2_5 if sensor.max_pm2_5 is not None else '—'} µg/m³     "
            f"{sensor.readings_count:,} readings"
        )
        summary_run.font.size = Pt(15)
        summary_run.font.bold = True
        summary_run.font.color.rgb = NAVY
        _add_sensor_chart(sensor_slide, sensor)

    if facts.heat.has_data:
        heat = facts.heat
        heat_slide = presentation.slides.add_slide(blank)
        _add_title(heat_slide, "Heat along the route", "Paired with the AirBeam sensors")
        _add_body(
            heat_slide,
            [
                f"Heat points: {heat.readings_count:,}",
                f"Mean temperature: {heat.mean_temperature} °C",
                f"Temperature range: {heat.min_temperature} – {heat.max_temperature} °C",
                f"Mean humidity: {heat.mean_humidity}%",
                "",
                "By paired AirBeam:",
                *[
                    (
                        f"• {sensor.sensor_package_name}: {sensor.readings_count:,} points, "
                        f"mean {sensor.mean_temperature} °C, humidity {sensor.mean_humidity}%"
                    )
                    for sensor in heat.sensors
                ],
            ],
        )

    noticed = presentation.slides.add_slide(blank)
    _add_title(noticed, "What people observed", "Mobile app evidence")
    observation_images = observation_images or []
    if observations.has_data:
        negative = [f"{item.label} ({item.count})" for item in observations.negative_tags[:5]]
        positive = [f"{item.label} ({item.count})" for item in observations.positive_tags[:5]]
        _add_body(
            noticed,
            [
                narrative.lived_experience,
                f"Observations: {observations.total}",
                f"What is working: {', '.join(positive) or 'none tagged'}",
                *_highlight_lines(observations.positive_highlights),
                f"What needs attention: {', '.join(negative) or 'none tagged'}",
                *_highlight_lines(observations.negative_highlights),
            ],
            width=5.5 if observation_images else 12.1,
        )
        for index, image in enumerate(observation_images[:4]):
            _add_picture(
                noticed,
                image,
                left=6.45 + (index % 2) * 3.05,
                top=1.65 + (index // 2) * 2.45,
                width=2.8,
                height=2.2,
            )
    else:
        _add_body(noticed, [narrative.lived_experience, "No Spotteron observations were linked to this run."])

    summary_slide = presentation.slides.add_slide(blank)
    _add_title(summary_slide, "Summary and recommendations")
    _add_body(
        summary_slide,
        [
            "What the evidence shows",
            *_bullets(narrative.findings),
            "",
            "Recommended actions",
            *_bullets(narrative.recommendations),
            "",
            f"Next step: {narrative.ask}",
        ],
    )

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
