"""Build a Cityzens insight-brief PowerPoint that follows the on-screen report."""
from __future__ import annotations

import io
import re
from datetime import date, time

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from app.modules.runs.brief_visuals import (
    CHART_HEIGHT,
    CHART_WIDTH,
    fit_photo,
    gallery_urls,
    render_chart,
    render_cover,
)
from app.modules.runs.schemas import (
    BriefFactsOut,
    BriefNarrative,
    ObservationHighlight,
    SensorFacts,
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")
SLIDE_W = 13.333
SLIDE_H = 7.5
MARGIN = 0.55
CONTENT_W = SLIDE_W - MARGIN * 2

NAVY = RGBColor(0x01, 0x13, 0x43)
ORANGE = RGBColor(0xF3, 0x72, 0x2E)
CYAN = RGBColor(0x25, 0xA9, 0xE0)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
MUTED = RGBColor(0x4D, 0x5A, 0x6E)
PALE = RGBColor(0x9F, 0xB3, 0xCE)
PAGE = RGBColor(0xF5, 0xF7, 0xFB)
VIOLET = RGBColor(0x6D, 0x4B, 0xD6)
CYAN_WASH = RGBColor(0xE7, 0xF6, 0xFC)
ORANGE_WASH = RGBColor(0xFE, 0xF3, 0xEC)
LINE = RGBColor(0xE3, 0xE8, 0xF0)

METHODOLOGY = (
    "Portable sensors recorded PM2.5 throughout the activation while participants "
    "captured street-level observations in the Cityzens mobile app."
)
INDICATIVE = (
    "Portable sensor readings are indicative and should be interpreted alongside "
    "local context; they are not a substitute for regulatory monitoring."
)


def filename_for(facts: BriefFactsOut) -> str:
    slug = _SLUG_RE.sub("-", (facts.run_name or "run").lower()).strip("-")
    slug = slug[:40] or "run"
    return f"cityzens-brief-{facts.run_id}-{slug}.pptx"


def build_pptx(
    facts: BriefFactsOut,
    narrative: BriefNarrative,
    *,
    images: dict[str, bytes] | None = None,
    maps: dict[int, bytes] | None = None,
) -> bytes:
    images = images or {}
    maps = maps or {}
    presentation = Presentation()
    presentation.slide_width = Inches(SLIDE_W)
    presentation.slide_height = Inches(SLIDE_H)
    presentation.core_properties.title = facts.run_name or "Cityzens insight brief"
    presentation.core_properties.author = "Cityzens"
    presentation.core_properties.subject = "Cityzens insight brief"

    _cover_slide(presentation, facts, narrative, images)
    _introduction_slide(presentation, facts, narrative, images)
    _methodology_slide(presentation, facts)
    _air_summary_slide(presentation, facts)
    for index, sensor in enumerate(facts.air_quality.sensors, start=1):
        _sensor_slide(presentation, sensor, index, maps.get(sensor.session_id))
    if facts.heat.has_data:
        _heat_slide(presentation, facts)
    _observations_slide(presentation, facts, narrative)
    positives = facts.observations.positive_highlights
    negatives = facts.observations.negative_highlights
    if positives:
        _evidence_slide(presentation, "What is working", CYAN, positives, images)
    if negatives:
        _evidence_slide(presentation, "What needs attention", ORANGE, negatives, images)
    gallery = [url for url in gallery_urls(facts) if url in images]
    if gallery:
        _gallery_slide(presentation, gallery, images)
    _summary_slide(presentation, narrative)

    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _cover_slide(presentation, facts: BriefFactsOut, narrative: BriefNarrative, images: dict[str, bytes]) -> None:
    slide = _blank(presentation, NAVY)
    photo = images.get(facts.run_image) if facts.run_image else None
    _picture(slide, render_cover(photo), 0, 0, SLIDE_W, SLIDE_H)

    _text(
        slide, 0.7, 0.48, 6.5, 0.38,
        "CITYZENS INSIGHT BRIEF", 13, CYAN, bold=True,
    )
    _text(
        slide, 0.7, 1.15, 11.6, 1.7,
        _clip(facts.run_name or f"Run {facts.run_id}", 140),
        40, WHITE, bold=True,
    )
    _text(slide, 0.7, 3.05, 10.5, 1.15, _clip(narrative.headline, 280), 18, CYAN)

    place = ", ".join(
        part for part in (facts.starting_address or facts.city, facts.country) if part
    ) or "—"
    meta = [
        place,
        _long_date(facts.date),
        _clock(facts.starting_time),
        "Distance not recorded" if facts.distance_km is None else f"{facts.distance_km} km",
    ]
    column = CONTENT_W / 4
    for index, item in enumerate(meta):
        left = MARGIN + index * column
        _rect(slide, left, 6.15, 0.12, 0.12, ORANGE)
        _text(slide, left + 0.24, 6.02, column - 0.35, 0.55, _clip(item, 48), 13, WHITE)
    _text(slide, 8.4, 6.85, 4.4, 0.32, "Cityzens  ·  UrbanBetter", 12, PALE, align=PP_ALIGN.RIGHT)


def _introduction_slide(presentation, facts: BriefFactsOut, narrative: BriefNarrative, images: dict[str, bytes]) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "01", "Introduction to the run")
    photo = images.get(facts.run_image) if facts.run_image else None
    text_left = MARGIN
    text_width = CONTENT_W
    if photo:
        fitted = fit_photo(photo, 1100, 825, radius=28)
        if _picture(slide, fitted, MARGIN, 1.5, 5.35, 4.01):
            text_left = 6.15
            text_width = SLIDE_W - text_left - MARGIN
    _text(slide, text_left, 1.5, text_width, 2.15, _clip(narrative.what_we_did, 700), 16, MUTED)
    chips = [
        facts.hub_name,
        facts.project_name,
        f"Led by {facts.organiser_name}" if facts.organiser_name else None,
        f"{facts.participant_count} participants",
    ]
    chip_bottom = _chips(slide, [chip for chip in chips if chip], text_left, 3.8, text_width)
    if facts.run_description:
        _rect(slide, text_left, chip_bottom + 0.2, 0.06, 0.85, ORANGE)
        _text(
            slide, text_left + 0.2, chip_bottom + 0.15, text_width - 0.2, 1.15,
            _clip(facts.run_description, 280), 13, MUTED,
        )


def _methodology_slide(presentation, facts: BriefFactsOut) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "02", "Methodology")
    _text(slide, MARGIN, 1.4, CONTENT_W, 0.7, METHODOLOGY, 14, MUTED)
    air = facts.air_quality
    notes = [
        "  ·  ".join(air.sensor_names[:3]) if air.sensor_names else None,
        _duration(air.duration_minutes),
        None,
    ]
    tiles = [
        (str(facts.participant_count), "Participants", ORANGE, None),
        (str(air.sensor_count), "Sensors used", CYAN, notes[0]),
        (f"{air.readings_count:,}", "Sensor readings", NAVY, notes[1]),
        (str(facts.observations.total), "Mobile observations", VIOLET, None),
    ]
    gap = 0.18
    width = (CONTENT_W - gap * 3) / 4
    for index, (value, label, colour, note) in enumerate(tiles):
        left = MARGIN + index * (width + gap)
        shape = _card(slide, left, 2.25, width, 1.7, colour, radius=0.18)
        _fill(
            shape,
            [(value, 28, WHITE, True), (label.upper(), 11, WHITE, True)]
            + ([(note, 11, WHITE, False)] if note else []),
            align=PP_ALIGN.LEFT,
        )
    if air.sensors:
        card_w = min(2.9, (CONTENT_W - 0.16 * 3) / min(4, len(air.sensors)))
        for index, sensor in enumerate(air.sensors[:8]):
            column = index % 4
            row = index // 4
            left = MARGIN + column * (card_w + 0.16)
            top = 4.2 + row * 1.15
            shape = _card(slide, left, top, card_w, 1.0, WHITE, radius=0.14, line=LINE)
            _fill(
                shape,
                [
                    (f"SENSOR {index + 1}", 10, ORANGE, True),
                    (_clip(sensor.name, 28), 14, NAVY, True),
                    (f"{sensor.readings_count:,} readings", 11, MUTED, False),
                ],
            )


def _air_summary_slide(presentation, facts: BriefFactsOut) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "03", "Air-quality evidence")
    air = facts.air_quality
    if not air.has_data:
        _text(
            slide, MARGIN, 2.4, CONTENT_W, 1.0,
            "No air readings were linked to this run.", 18, MUTED,
        )
        return
    peak_note = None
    if air.peak is not None and air.peak.time is not None:
        peak_note = air.peak.time.strftime("%H:%M")
    metrics = [
        ("Mean PM2.5", _pm(air.mean_pm2_5), air.aqi_band or "No air readings"),
        ("Peak PM2.5", _pm(air.max_pm2_5), peak_note),
        ("Lowest PM2.5", _pm(air.min_pm2_5), None),
        ("Monitoring time", _duration(air.duration_minutes), None),
    ]
    gap = 0.18
    width = (CONTENT_W - gap * 3) / 4
    for index, (label, value, note) in enumerate(metrics):
        left = MARGIN + index * (width + gap)
        shape = _card(slide, left, 1.55, width, 1.85, WHITE, radius=0.16, line=LINE)
        lines = [(label.upper(), 11, MUTED, True), (value, 22, NAVY, True)]
        if note:
            lines.append((_clip(note, 42), 12, MUTED, False))
        _fill(shape, lines)
    _text(slide, MARGIN, 3.7, CONTENT_W, 0.8, INDICATIVE, 13, MUTED)
    if air.sensors:
        _text(
            slide, MARGIN, 4.7, CONTENT_W, 0.4,
            "Each sensor follows, with its route and PM2.5 through the activation.",
            15, NAVY, bold=True,
        )


def _sensor_slide(presentation, sensor: SensorFacts, index: int, route: bytes | None) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "03", "Air-quality evidence")
    _text(slide, MARGIN, 1.15, 7.2, 0.28, f"SENSOR {index}", 11, ORANGE, bold=True)
    _text(slide, MARGIN, 1.38, 7.2, 0.4, _clip(sensor.name, 60), 20, NAVY, bold=True)
    summary = (
        f"Mean {_pm(sensor.mean_pm2_5)}      "
        f"Peak {_pm(sensor.max_pm2_5)}      "
        f"{sensor.readings_count:,} readings"
    )
    _text(slide, 7.3, 1.42, 5.5, 0.4, summary, 13, MUTED, align=PP_ALIGN.RIGHT)

    map_top = 1.95
    map_height = 2.55
    if route:
        _picture(slide, route, MARGIN, map_top, CONTENT_W, map_height)
    else:
        _placeholder(slide, MARGIN, map_top, CONTENT_W, map_height, "This sensor recorded no mapped locations.")

    chart_top = map_top + map_height + 0.12
    chart_height = 2.75
    chart = render_chart(sensor.readings, width=CHART_WIDTH, height=CHART_HEIGHT)
    if chart:
        _picture(slide, chart, MARGIN, chart_top, CONTENT_W, chart_height)
    else:
        _placeholder(
            slide, MARGIN, chart_top, CONTENT_W, chart_height,
            "No chart readings were available for this sensor.",
        )


def _heat_slide(presentation, facts: BriefFactsOut) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "03", "Temperature and humidity")
    heat = facts.heat
    groups = [
        (
            "Temperature",
            1.45,
            [
                ("Temp points", f"{heat.readings_count:,}"),
                ("Mean temperature", f"{heat.mean_temperature} °C"),
                ("Min temperature", f"{heat.min_temperature} °C"),
                ("Max temperature", f"{heat.max_temperature} °C"),
            ],
        ),
        (
            "Humidity",
            4.15,
            [
                ("Hum points", f"{heat.readings_count:,}"),
                ("Mean humidity", f"{heat.mean_humidity}%"),
                ("Min humidity", f"{heat.min_humidity}%"),
                ("Max humidity", f"{heat.max_humidity}%"),
            ],
        ),
    ]
    gap = 0.16
    width = (CONTENT_W - gap * 3) / 4
    for title, top, metrics in groups:
        _text(slide, MARGIN, top, CONTENT_W, 0.35, title, 16, NAVY, bold=True)
        for index, (label, value) in enumerate(metrics):
            left = MARGIN + index * (width + gap)
            shape = _card(slide, left, top + 0.4, width, 1.7, WHITE, radius=0.16, line=LINE)
            _fill(shape, [(label.upper(), 11, MUTED, True), (value, 22, NAVY, True)])


def _observations_slide(presentation, facts: BriefFactsOut, narrative: BriefNarrative) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "04", "What people observed")
    _text(slide, MARGIN, 1.35, CONTENT_W, 1.25, _clip(narrative.lived_experience, 520), 15, MUTED)
    observations = facts.observations
    gap = 0.2
    width = (CONTENT_W - gap) / 2
    columns = [
        (
            MARGIN,
            CYAN_WASH,
            CYAN,
            "What is working",
            observations.positive_tags,
            "No positive features were tagged during this run.",
        ),
        (
            MARGIN + width + gap,
            ORANGE_WASH,
            ORANGE,
            "What needs attention",
            observations.negative_tags,
            "No problem features were tagged during this run.",
        ),
    ]
    for left, fill, accent, title, tags, empty in columns:
        shape = _card(slide, left, 2.75, width, 2.35, fill, radius=0.12)
        tag_line = "    ".join(f"{tag.label}  ·  {tag.count}" for tag in tags[:5]) or empty
        _fill(shape, [(title, 16, NAVY, True), (tag_line, 13, MUTED, False)])
        _rect(slide, left, 2.75, 0.08, 2.35, accent)
    if observations.snippets:
        quote = _card(slide, MARGIN, 5.28, CONTENT_W, 1.35, NAVY, radius=0.12)
        _fill(quote, [(f"“{_clip(observations.snippets[0], 320)}”", 16, WHITE, False)])


def _evidence_slide(presentation, title: str, accent: RGBColor, highlights: list[ObservationHighlight], images: dict[str, bytes]) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "04", title)
    cards = highlights[:3]
    gap = 0.18
    width = min(4.05, (CONTENT_W - gap * (len(cards) - 1)) / len(cards))
    for index, highlight in enumerate(cards):
        left = MARGIN + index * (width + gap)
        _evidence_card(slide, highlight, images, left, 1.45, width, accent)


def _evidence_card(slide, highlight: ObservationHighlight, images: dict[str, bytes], left: float, top: float, width: float, accent: RGBColor) -> None:
    photo = images.get(highlight.image_url) if highlight.image_url else None
    fitted = fit_photo(photo, 760, 520, radius=18) if photo else None
    _card(slide, left, top, width, 5.35 if fitted else 2.2, WHITE, radius=0.1, line=LINE)
    _rect(slide, left, top, width, 0.08, accent)
    text_top = top + 0.28
    if fitted and _picture(slide, fitted, left + 0.15, top + 0.22, width - 0.3, 2.55):
        text_top = top + 2.9
    tags = "   ".join(highlight.tags[:3]).upper() or "OBSERVATION"
    _text(slide, left + 0.18, text_top, width - 0.36, 0.7, tags, 11, accent, bold=True)
    if highlight.description:
        _text(
            slide, left + 0.18, text_top + 0.65, width - 0.36, 1.6,
            _clip(highlight.description, 220), 13, MUTED,
        )


def _gallery_slide(presentation, urls: list[str], images: dict[str, bytes]) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "04", "From the streets")
    gap = 0.16
    count = len(urls)
    side = min(2.7, (CONTENT_W - gap * (count - 1)) / count)
    top = 2.15
    row_width = count * side + (count - 1) * gap
    left0 = MARGIN + (CONTENT_W - row_width) / 2
    for index, url in enumerate(urls):
        fitted = fit_photo(images[url], 640, 640, radius=22)
        _picture(slide, fitted, left0 + index * (side + gap), top, side, side)


def _summary_slide(presentation, narrative: BriefNarrative) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "05", "Summary and recommendations")
    column_w = (CONTENT_W - 0.3) / 2
    _text(slide, MARGIN, 1.35, column_w, 0.32, "WHAT THE EVIDENCE SHOWS", 11, MUTED, bold=True)
    _text(
        slide, MARGIN + column_w + 0.3, 1.35, column_w, 0.32,
        "RECOMMENDATIONS", 11, MUTED, bold=True,
    )
    _finding_list(slide, MARGIN, 1.8, column_w, narrative.findings, numbered=True)
    _finding_list(
        slide, MARGIN + column_w + 0.3, 1.8, column_w, narrative.recommendations, numbered=False
    )
    banner = _card(slide, MARGIN, 5.55, CONTENT_W, 1.45, ORANGE, radius=0.14)
    _fill(
        banner,
        [
            ("ASK / NEXT STEP", 11, WHITE, True),
            (_clip(narrative.ask, 360), 16, WHITE, True),
        ],
        align=PP_ALIGN.LEFT,
    )


def _finding_list(slide, left: float, top: float, width: float, items: list[str], *, numbered: bool) -> None:
    count = max(len(items), 1)
    row = min(0.72, 3.5 / count)
    for index, item in enumerate(items):
        y = top + index * row
        if numbered:
            badge = _oval(slide, left, y, 0.32, NAVY)
            _fill(badge, [(str(index + 1), 11, WHITE, True)], align=PP_ALIGN.CENTER)
        else:
            _oval(slide, left + 0.08, y + 0.08, 0.14, CYAN)
        _text(slide, left + 0.44, y - 0.04, width - 0.5, row, _clip(item, 180), 13, MUTED)


def _blank(presentation, colour: RGBColor):
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(SLIDE_W), Inches(SLIDE_H))
    shape.fill.solid()
    shape.fill.fore_color.rgb = colour
    shape.line.fill.background()
    _quiet(shape)
    return slide


def _heading(slide, number: str, title: str) -> None:
    _text(slide, MARGIN, 0.32, 2, 0.28, number, 12, ORANGE, bold=True)
    _text(slide, MARGIN, 0.55, CONTENT_W, 0.5, title, 26, NAVY, bold=True)


def _card(slide, left: float, top: float, width: float, height: float, fill: RGBColor, *, radius: float = 0.15, line: RGBColor | None = None):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height)
    )
    _corner(shape, radius)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    _quiet(shape)
    shape.text_frame.word_wrap = True
    shape.text_frame.auto_size = None
    shape.text_frame.margin_left = Inches(0.14)
    shape.text_frame.margin_right = Inches(0.14)
    shape.text_frame.margin_top = Inches(0.1)
    shape.text_frame.margin_bottom = Inches(0.08)
    return shape


def _rect(slide, left: float, top: float, width: float, height: float, fill: RGBColor):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.fill.background()
    _quiet(shape)
    return shape


def _oval(slide, left: float, top: float, size: float, fill: RGBColor):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.OVAL, Inches(left), Inches(top), Inches(size), Inches(size)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.fill.background()
    _quiet(shape)
    frame = shape.text_frame
    frame.word_wrap = False
    frame.auto_size = None
    frame.anchor = MSO_ANCHOR.MIDDLE
    frame.margin_left = Emu(0)
    frame.margin_right = Emu(0)
    frame.margin_top = Emu(0)
    frame.margin_bottom = Emu(0)
    return shape


def _chips(slide, labels: list[str], left: float, top: float, width: float) -> float:
    x = left
    y = top
    for label in labels:
        chip_w = min(width, max(1.15, 0.32 + len(label) * 0.078))
        if x + chip_w > left + width and x > left:
            x = left
            y += 0.4
        shape = _card(slide, x, y, chip_w, 0.34, WHITE, radius=0.5, line=LINE)
        _fill(shape, [(label, 11, NAVY, False)], align=PP_ALIGN.CENTER)
        x += chip_w + 0.1
    return y + 0.34


def _text(slide, left, top, width, height, text, size, colour, *, bold=False, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    frame = box.text_frame
    frame.word_wrap = True
    frame.auto_size = None
    frame.margin_left = Emu(0)
    frame.margin_right = Emu(0)
    frame.margin_top = Emu(0)
    frame.margin_bottom = Emu(0)
    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    _run(paragraph, text, size, colour, bold)
    return box


def _fill(shape, lines: list[tuple[str, int, RGBColor, bool]], *, align=PP_ALIGN.LEFT) -> None:
    frame = shape.text_frame
    frame.word_wrap = True
    frame.anchor = MSO_ANCHOR.MIDDLE
    for index, (text, size, colour, bold) in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = align
        paragraph.space_after = Pt(2)
        _run(paragraph, text, size, colour, bold)


def _run(paragraph, text: str, size: int, colour: RGBColor, bold: bool) -> None:
    run = paragraph.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = colour
    run.font.name = "Calibri"


def _picture(slide, data: bytes | None, left: float, top: float, width: float, height: float) -> bool:
    if not data:
        return False
    try:
        slide.shapes.add_picture(
            io.BytesIO(data), Inches(left), Inches(top), Inches(width), Inches(height)
        )
    except (OSError, ValueError):
        return False
    return True


def _placeholder(slide, left: float, top: float, width: float, height: float, message: str) -> None:
    shape = _card(slide, left, top, width, height, WHITE, radius=0.12, line=LINE)
    _fill(shape, [(message, 14, MUTED, False)], align=PP_ALIGN.CENTER)


def _corner(shape, radius: float) -> None:
    try:
        shape.adjustments[0] = min(radius, 0.5)
    except (AttributeError, IndexError, ValueError):
        return


def _quiet(shape) -> None:
    try:
        shape.shadow.inherit = False
    except AttributeError:
        return


def _clip(text: str, limit: int) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _pm(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.1f} µg/m³"


def _duration(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    if minutes < 60:
        return f"{minutes} min"
    hours, remainder = divmod(minutes, 60)
    if remainder:
        return f"{hours} hr {remainder} min"
    return f"{hours} hr"


def _long_date(value: date | None) -> str:
    if value is None:
        return "—"
    return f"{value.day} {value.strftime('%B %Y')}"


def _clock(value: time | None) -> str:
    if value is None:
        return "—"
    return value.strftime("%H:%M")
