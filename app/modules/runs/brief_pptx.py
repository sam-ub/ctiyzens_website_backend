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
    CHART_WIDTH,
    HOTSPOT_MAP_HEIGHT,
    HOTSPOT_MAP_KEY,
    HOTSPOT_MAP_WIDTH,
    chart_points,
    fit_photo,
    gallery_urls,
    render_chart,
    render_cover,
    sensor_map_key,
)
from app.modules.runs.schemas import (
    BriefAnalysts,
    BriefFactsOut,
    BriefHotspotCard,
    BriefHotspots,
    BriefNarrative,
    BriefReportExtras,
    BriefSensorCard,
    BriefTextBlock,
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
SOFT = RGBColor(0xEE, 0xF1, 0xF6)
GLANCE = RGBColor(0x1A, 0x2B, 0x5C)
GLANCE_HOT = RGBColor(0x5C, 0x33, 0x3A)
GOLD = RGBColor(0xF2, 0xD4, 0x5C)
PEACH = RGBColor(0xFF, 0xB4, 0x8A)
CHECK_WASH = RGBColor(0xFF, 0xFB, 0xF0)
CHECK_LINE = RGBColor(0xF5, 0xE3, 0xB5)
CHECK_BADGE = RGBColor(0xFF, 0xF1, 0xCC)
CHECK_TEXT = RGBColor(0x7A, 0x52, 0x00)
GREEN_TEXT = RGBColor(0x1E, 0x7A, 0x45)
AMBER_TEXT = RGBColor(0x8A, 0x5A, 0x00)
RED_TEXT = RGBColor(0xC6, 0x2D, 0x1E)
# The report's PM2.5 bands, Good … Hazardous.
BAND_COLOURS = (
    RGBColor(0x2E, 0xA3, 0x5B),
    RGBColor(0xE3, 0xC4, 0x2A),
    RGBColor(0xE6, 0x8A, 0x2A),
    RGBColor(0xDC, 0x3B, 0x2A),
    RGBColor(0x94, 0x48, 0xB4),
    RGBColor(0x7E, 0x1F, 0x2D),
)

METHODOLOGY = (
    "Portable sensors recorded PM2.5 throughout the activation while participants "
    "captured street-level observations in the Cityzens mobile app."
)
INDICATIVE = (
    "Portable sensor readings are indicative and should be interpreted alongside "
    "local context; they are not a substitute for regulatory monitoring."
)
NO_HEAT = (
    "Heat was not measured on this run: no heat-logger data was uploaded. Upload the "
    "heat-logger files to add temperature, humidity and heat stress here."
)
HOTSPOT_CARDS_PER_SLIDE = 3


def filename_for(facts: BriefFactsOut) -> str:
    slug = _SLUG_RE.sub("-", (facts.run_name or "run").lower()).strip("-")
    slug = slug[:40] or "run"
    return f"cityzens-brief-{facts.run_id}-{slug}.pptx"


def build_pptx(
    facts: BriefFactsOut,
    narrative: BriefNarrative,
    *,
    report: BriefReportExtras | None = None,
    images: dict[str, bytes] | None = None,
    maps: dict[str, bytes] | None = None,
) -> bytes:
    """The deck, section by section as on screen (01–08).

    `report` carries what the page worked out in the browser (hotspots, plain
    words, data checks, per-sensor stats). Without it the deck falls back to
    the run facts and leaves those sections out.
    """
    images = images or {}
    maps = maps or {}
    presentation = Presentation()
    presentation.slide_width = Inches(SLIDE_W)
    presentation.slide_height = Inches(SLIDE_H)
    presentation.core_properties.title = facts.run_name or "Cityzens insight brief"
    presentation.core_properties.author = "Cityzens"
    presentation.core_properties.subject = "Cityzens insight brief"

    _cover_slide(presentation, facts, narrative, images, report)
    _introduction_slide(presentation, facts, narrative, images)
    _methodology_slide(presentation, facts, report)
    if report is not None and report.checks is not None and report.checks.items:
        _checks_slide(presentation, report.checks)
    _air_summary_slide(presentation, facts, report)
    if report is not None and report.sensors:
        for index, card in enumerate(report.sensors):
            _report_sensor_slide(presentation, report, card, index, maps.get(sensor_map_key(index)))
    else:
        for index, sensor in enumerate(facts.air_quality.sensors):
            _sensor_slide(presentation, sensor, index + 1, maps.get(sensor_map_key(index)))
    if report is not None and report.hotspots is not None:
        _hotspot_map_slide(presentation, report.hotspots, maps.get(HOTSPOT_MAP_KEY))
        _hotspot_card_slides(presentation, report.hotspots, images)
    if facts.heat.has_data:
        _heat_slide(presentation, facts)
    else:
        _no_heat_slide(presentation, report.heat_missing if report is not None else None)
    _observations_slide(presentation, facts, narrative, report.linked if report is not None else None)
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
    if report is not None and report.analysts is not None:
        _analysts_slide(presentation, report.analysts)

    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _cover_slide(
    presentation,
    facts: BriefFactsOut,
    narrative: BriefNarrative,
    images: dict[str, bytes],
    report: BriefReportExtras | None,
) -> None:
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
    glance = report.glance if report is not None else []
    _text(
        slide, 0.7, 3.05 if not glance else 2.85, 10.5, 1.15 if not glance else 1.0,
        _clip(narrative.headline, 280), 18 if not glance else 16, CYAN,
    )
    if glance:
        gap = 0.16
        width = (CONTENT_W - gap * (len(glance) - 1)) / len(glance)
        note_colours = (GOLD, PALE, PEACH, PALE)
        for index, stat in enumerate(glance):
            left = MARGIN + index * (width + gap)
            tile = _card(slide, left, 4.15, width, 1.55, GLANCE_HOT if index == 2 else GLANCE, radius=0.14)
            lines = [
                (stat.label.upper(), 10, PEACH if index == 2 else PALE, True),
                (stat.value, 24, WHITE, True),
            ]
            if stat.note:
                lines.append((_clip(stat.note, 90), 11, note_colours[index % 4], False))
            _fill(tile, lines)

    place = ", ".join(
        part for part in (facts.starting_address or facts.city, facts.country) if part
    ) or "—"
    time_label = report.time_label if report is not None and report.time_label else _clock(facts.starting_time)
    if report is not None and report.distance_label:
        distance = report.distance_label
    else:
        distance = "Distance not recorded" if facts.distance_km is None else f"{facts.distance_km} km"
    meta = [place, _long_date(facts.date), time_label, distance]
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


def _methodology_slide(presentation, facts: BriefFactsOut, report: BriefReportExtras | None) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "02", "Methodology")
    _text(slide, MARGIN, 1.4, CONTENT_W, 0.7, METHODOLOGY, 14, MUTED)
    air = facts.air_quality
    # The report merges a sensor's sessions, so its list is the one on screen.
    if report is not None and report.sensors:
        cards = [(card.name, card.subtitle) for card in report.sensors]
    else:
        cards = [(sensor.name, f"{sensor.readings_count:,} readings") for sensor in air.sensors]
    names = [name for name, _ in cards] or air.sensor_names
    tiles = [
        (str(facts.participant_count), "Participants", ORANGE, None),
        (str(len(cards) or air.sensor_count), "Sensors used", CYAN, "  ·  ".join(names[:3]) or None),
        (f"{air.readings_count:,}", "Sensor readings", NAVY, _duration(air.duration_minutes)),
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
            + ([(_clip(note, 90), 11, WHITE, False)] if note else []),
            align=PP_ALIGN.LEFT,
        )
    if cards:
        card_w = min(2.9, (CONTENT_W - 0.16 * 3) / min(4, len(cards)))
        for index, (name, detail) in enumerate(cards[:8]):
            column = index % 4
            row = index // 4
            left = MARGIN + column * (card_w + 0.16)
            top = 4.2 + row * 1.15
            shape = _card(slide, left, top, card_w, 1.0, WHITE, radius=0.14, line=LINE)
            _fill(
                shape,
                [
                    (f"SENSOR {index + 1}", 10, ORANGE, True),
                    (_clip(name, 28), 14, NAVY, True),
                    (_clip(detail, 40), 11, MUTED, False),
                ],
            )


def _checks_slide(presentation, checks: BriefTextBlock) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "02", _clip(checks.title, 80))
    items = checks.items[:10]
    row = min(0.62, 5.2 / max(len(items), 1))
    _card(slide, MARGIN, 1.35, CONTENT_W, 0.5 + row * len(items), CHECK_WASH, radius=0.06, line=CHECK_LINE)
    size = 13 if row >= 0.5 else 11
    for index, item in enumerate(items):
        y = 1.6 + index * row
        badge = _oval(slide, MARGIN + 0.25, y, 0.3, CHECK_BADGE)
        _fill(badge, [(str(index + 1), 10, CHECK_TEXT, True)], align=PP_ALIGN.CENTER)
        _text(slide, MARGIN + 0.7, y - 0.02, CONTENT_W - 0.95, row, _clip(item, 260), size, NAVY)


def _air_summary_slide(presentation, facts: BriefFactsOut, report: BriefReportExtras | None) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "03", "Air-quality evidence")
    air = facts.air_quality
    if not air.has_data and (report is None or not report.metrics):
        _text(
            slide, MARGIN, 2.4, CONTENT_W, 1.0,
            "No air readings were linked to this run.", 18, MUTED,
        )
        return
    if report is not None and report.metrics:
        metrics = [(stat.label, stat.value, stat.note) for stat in report.metrics]
    else:
        peak_note = None
        if air.peak is not None and air.peak.time is not None:
            peak_note = air.peak.time.strftime("%H:%M")
        metrics = [
            ("Mean PM2.5", _pm(air.mean_pm2_5), air.aqi_band or "No air readings"),
            ("Peak PM2.5", _pm(air.max_pm2_5), peak_note),
            ("Lowest PM2.5", _pm(air.min_pm2_5), None),
            ("Monitoring time", _duration(air.duration_minutes), None),
        ]
    plain = report.plain if report is not None else None
    gap = 0.18
    width = (CONTENT_W - gap * 3) / 4
    card_h = 1.45 if plain else 1.85
    for index, (label, value, note) in enumerate(metrics[:4]):
        left = MARGIN + index * (width + gap)
        shape = _card(slide, left, 1.4 if plain else 1.55, width, card_h, WHITE, radius=0.16, line=LINE)
        lines = [(label.upper(), 11, MUTED, True), (value, 22, NAVY, True)]
        if note:
            lines.append((_clip(note, 60), 11, MUTED, False))
        _fill(shape, lines)
    if plain is None:
        _text(slide, MARGIN, 3.7, CONTENT_W, 0.8, INDICATIVE, 13, MUTED)
        if air.sensors:
            _text(
                slide, MARGIN, 4.7, CONTENT_W, 0.4,
                "Each sensor follows, with its route and PM2.5 through the activation.",
                15, NAVY, bold=True,
            )
        return

    top = 3.05
    height = 3.15
    left_w = CONTENT_W * 0.54
    _card(slide, MARGIN, top, left_w, height, SOFT, radius=0.08)
    _text(slide, MARGIN + 0.25, top + 0.2, left_w - 0.5, 0.3, plain.title.upper(), 10, MUTED, bold=True)
    _text(slide, MARGIN + 0.25, top + 0.5, left_w - 0.5, 1.85, _clip(plain.text, 520), 13, NAVY)
    bar_top = top + height - 0.72
    bar_left = MARGIN + 0.25
    bar_w = left_w - 0.5
    x = bar_left
    total = sum(share for share in plain.mix if share > 0) or 1
    for index, share in enumerate(plain.mix[: len(BAND_COLOURS)]):
        if share <= 0:
            continue
        segment = bar_w * share / total
        _rect(slide, x, bar_top, segment, 0.16, BAND_COLOURS[index])
        x += segment
    _text(slide, bar_left, bar_top + 0.24, bar_w, 0.35, _clip(plain.mix_label, 200), 10, MUTED)

    right_left = MARGIN + left_w + 0.2
    right_w = CONTENT_W - left_w - 0.2
    _card(slide, right_left, top, right_w, height, WHITE, radius=0.08, line=LINE)
    _text(slide, right_left + 0.25, top + 0.2, right_w - 0.5, 0.3, plain.health_title.upper(), 10, MUTED, bold=True)
    box = _text(slide, right_left + 0.25, top + 0.5, right_w - 0.5, 1.9, "", 12, NAVY)
    frame = box.text_frame
    for index, line in enumerate(plain.health):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.space_after = Pt(4)
        _run(paragraph, _clip(line, 260), 12, NAVY, False)
    if plain.note:
        _text(slide, right_left + 0.25, top + height - 0.78, right_w - 0.5, 0.7, _clip(plain.note, 220), 10, MUTED)

    _text(slide, MARGIN, 6.38, CONTENT_W, 0.4, INDICATIVE, 11, MUTED)
    if report is not None and report.sensor_caption:
        _text(slide, MARGIN, 6.78, CONTENT_W, 0.55, _clip(report.sensor_caption, 320), 10, MUTED)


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
    chart = render_chart(sensor.readings, width=CHART_WIDTH, height=_chart_px(chart_height))
    if chart:
        _picture(slide, chart, MARGIN, chart_top, CONTENT_W, chart_height)
    else:
        _placeholder(
            slide, MARGIN, chart_top, CONTENT_W, chart_height,
            "No chart readings were available for this sensor.",
        )


def _report_sensor_slide(
    presentation,
    report: BriefReportExtras,
    card: BriefSensorCard,
    index: int,
    route: bytes | None,
) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "03", "Air-quality evidence")
    _text(slide, MARGIN, 1.12, 6.2, 0.28, f"SENSOR {index + 1}", 11, ORANGE, bold=True)
    _text(slide, MARGIN, 1.34, 6.2, 0.4, _clip(card.name, 48), 20, NAVY, bold=True)
    if card.subtitle:
        _text(slide, MARGIN, 1.74, 6.2, 0.26, _clip(card.subtitle, 80), 11, MUTED)
    stats = card.stats[:4]
    if stats:
        stat_w = 1.38
        gap = 0.1
        left0 = SLIDE_W - MARGIN - len(stats) * stat_w - (len(stats) - 1) * gap
        for position, stat in enumerate(stats):
            tile = _card(slide, left0 + position * (stat_w + gap), 1.12, stat_w, 0.8, SOFT, radius=0.14)
            _fill(tile, [(stat.label.upper(), 9, MUTED, True), (stat.value, 16, NAVY, True)])

    map_top = 2.08
    map_height = 2.5
    if route:
        _picture(slide, route, MARGIN, map_top, CONTENT_W, map_height)
    else:
        _placeholder(slide, MARGIN, map_top, CONTENT_W, map_height, "This sensor recorded no mapped locations.")

    chart_top = map_top + map_height + 0.1
    chart_height = 2.1 if card.notes else 2.55
    windows = [(window.start, window.end, window.rank) for window in report.windows]
    chart = render_chart(
        chart_points(card.chart),
        width=CHART_WIDTH,
        height=_chart_px(chart_height),
        start=report.chart_start,
        end=report.chart_end,
        windows=windows,
    )
    if chart:
        _picture(slide, chart, MARGIN, chart_top, CONTENT_W, chart_height)
    else:
        _placeholder(
            slide, MARGIN, chart_top, CONTENT_W, chart_height,
            "No chart readings were available for this sensor.",
        )
    if card.notes:
        _text(
            slide, MARGIN, chart_top + chart_height + 0.08, CONTENT_W, 0.5,
            _clip("  ·  ".join(card.notes), 330), 10, CHECK_TEXT,
        )


def _hotspot_map_slide(presentation, hotspots: BriefHotspots, route: bytes | None) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "04", _clip(hotspots.title, 70), eyebrow=hotspots.eyebrow)
    intro = hotspots.intro if not hotspots.none else f"{hotspots.intro}  {hotspots.none}"
    _text(slide, MARGIN, 1.15, CONTENT_W, 0.95, _clip(intro, 600), 12, MUTED)
    map_top = 2.15
    map_height = CONTENT_W * HOTSPOT_MAP_HEIGHT / HOTSPOT_MAP_WIDTH
    if route:
        _picture(slide, route, MARGIN, map_top, CONTENT_W, map_height)
    else:
        _placeholder(slide, MARGIN, map_top, CONTENT_W, map_height, "The route had no located readings to map.")
    legend = "   ·   ".join(part for part in [hotspots.map_title, *hotspots.legend] if part)
    if legend:
        _text(slide, MARGIN, map_top + map_height + 0.08, CONTENT_W, 0.45, _clip(legend, 320), 10, MUTED)


def _hotspot_card_slides(presentation, hotspots: BriefHotspots, images: dict[str, bytes]) -> None:
    items = hotspots.items
    for first in range(0, len(items), HOTSPOT_CARDS_PER_SLIDE):
        slide = _blank(presentation, PAGE)
        _heading(slide, "04", _clip(hotspots.title, 70), eyebrow=hotspots.eyebrow)
        chunk = items[first : first + HOTSPOT_CARDS_PER_SLIDE]
        for position, item in enumerate(chunk):
            _hotspot_card(slide, item, images, 1.2 + position * 1.95, 1.8)
        last = first + HOTSPOT_CARDS_PER_SLIDE >= len(items)
        if last and hotspots.more:
            _text(slide, MARGIN, 7.05, CONTENT_W, 0.3, _clip(hotspots.more, 200), 10, MUTED)


def _hotspot_card(slide, item: BriefHotspotCard, images: dict[str, bytes], top: float, height: float) -> None:
    worst = item.rank == 1
    _card(slide, MARGIN, top, CONTENT_W, height, WHITE, radius=0.08, line=ORANGE if worst else LINE)
    left = MARGIN + 0.15
    photos = [images[url] for url in item.photos if url in images][:2]
    side = height - 0.3
    for photo in photos:
        fitted = fit_photo(photo, 520, 520, radius=16)
        if _picture(slide, fitted, left, top + 0.15, side, side):
            left += side + 0.1
    left += 0.1
    width = MARGIN + CONTENT_W - left - 0.2
    badge = _oval(slide, left, top + 0.17, 0.36, ORANGE if worst else NAVY)
    _fill(badge, [(str(item.rank), 12, WHITE, True)], align=PP_ALIGN.CENTER)
    title = _text(slide, left + 0.48, top + 0.14, width - 0.48, 0.4, "", 16, NAVY)
    paragraph = title.text_frame.paragraphs[0]
    _run(paragraph, _clip(item.name, 70), 16, NAVY, True)
    if item.where:
        _run(paragraph, f"   ·  {item.where}", 12, MUTED, False)
    tag_box = _text(slide, left + 0.48, top + 0.52, width - 0.48, 0.3, "", 11, MUTED)
    tag_line = tag_box.text_frame.paragraphs[0]
    for position, tag in enumerate(item.tags):
        colour = MUTED
        if position == len(item.tags) - 1 and len(item.tags) > 1:
            colour = GREEN_TEXT if item.confirmed else AMBER_TEXT
        _run(tag_line, ("   ·   " if position else "") + tag.upper(), 10, colour, True)
    levels = _text(slide, left, top + 0.85, width, 0.32, "", 12, NAVY)
    level_line = levels.text_frame.paragraphs[0]
    for position, level in enumerate(item.levels):
        _run(level_line, ("     " if position else "") + level, 12, RED_TEXT if position == 0 else NAVY, True)
    details = _text(slide, left, top + 1.18, width, height - 1.25, "", 11, MUTED)
    frame = details.text_frame
    for position, detail in enumerate(item.details[:3]):
        line = frame.paragraphs[0] if position == 0 else frame.add_paragraph()
        _run(line, f"{detail.label}: ", 11, MUTED, False)
        _run(line, _clip(detail.value, 160), 11, NAVY, False)


def _heat_slide(presentation, facts: BriefFactsOut) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "05", "Temperature and humidity")
    heat = facts.heat
    groups = [
        (
            "Temperature",
            1.35,
            [
                ("Temp points", f"{heat.readings_count:,}"),
                ("Mean temperature", f"{heat.mean_temperature} °C"),
                ("Min temperature", f"{heat.min_temperature} °C"),
                ("Max temperature", f"{heat.max_temperature} °C"),
            ],
        ),
        (
            "Humidity",
            3.75,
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
            shape = _card(slide, left, top + 0.4, width, 1.6, WHITE, radius=0.16, line=LINE)
            _fill(shape, [(label.upper(), 11, MUTED, True), (value, 22, NAVY, True)])
    paired = heat.sensors[:4]
    if paired:
        card_w = (CONTENT_W - gap * (len(paired) - 1)) / len(paired)
        for index, sensor in enumerate(paired):
            shape = _card(slide, MARGIN + index * (card_w + gap), 6.0, card_w, 1.0, SOFT, radius=0.14)
            _fill(
                shape,
                [
                    ("PAIRED AIRBEAM", 9, ORANGE, True),
                    (_clip(sensor.sensor_package_name, 34), 12, NAVY, True),
                    (
                        f"{sensor.readings_count:,} points · {sensor.mean_temperature} °C · {sensor.mean_humidity}%",
                        10,
                        MUTED,
                        False,
                    ),
                ],
            )


def _no_heat_slide(presentation, message: str | None) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "05", "Temperature and humidity")
    box = _card(slide, MARGIN, 1.45, CONTENT_W, 1.2, SOFT, radius=0.1)
    _fill(box, [(_clip(message or NO_HEAT, 400), 15, MUTED, False)])


def _observations_slide(
    presentation,
    facts: BriefFactsOut,
    narrative: BriefNarrative,
    linked: BriefTextBlock | None,
) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "06", "What people observed")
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
    tags_height = 2.0 if linked else 2.35
    for left, fill, accent, title, tags, empty in columns:
        shape = _card(slide, left, 2.75, width, tags_height, fill, radius=0.12)
        tag_line = "    ".join(f"{tag.label}  ·  {tag.count}" for tag in tags[:5]) or empty
        _fill(shape, [(title, 16, NAVY, True), (tag_line, 13, MUTED, False)])
        _rect(slide, left, 2.75, 0.08, tags_height, accent)
    quote_top = 5.28
    if linked:
        card = _card(slide, MARGIN, 4.9, CONTENT_W, 0.95, ORANGE_WASH, radius=0.12)
        _fill(
            card,
            [
                (linked.title.upper(), 10, RGBColor(0x9C, 0x4E, 0x0C), True),
                (_clip(" ".join(linked.items), 360), 12, NAVY, False),
            ],
        )
        quote_top = 6.0
    if observations.snippets:
        quote = _card(slide, MARGIN, quote_top, CONTENT_W, 7.0 - quote_top if linked else 1.35, NAVY, radius=0.12)
        _fill(quote, [(f"“{_clip(observations.snippets[0], 220 if linked else 320)}”", 14 if linked else 16, WHITE, False)])


def _evidence_slide(presentation, title: str, accent: RGBColor, highlights: list[ObservationHighlight], images: dict[str, bytes]) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "06", title)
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
    _heading(slide, "06", "From the streets")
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
    _heading(slide, "07", "Summary and recommendations")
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


def _analysts_slide(presentation, analysts: BriefAnalysts) -> None:
    slide = _blank(presentation, PAGE)
    _heading(slide, "08", _clip(analysts.title, 70), eyebrow=analysts.eyebrow)
    columns = analysts.columns
    rows = analysts.rows
    bottom = 1.3
    if columns and rows:
        row_h = 0.34
        shape = slide.shapes.add_table(
            len(rows) + 1,
            len(columns),
            Inches(MARGIN),
            Inches(1.3),
            Inches(CONTENT_W),
            Inches(row_h * (len(rows) + 1)),
        )
        table = shape.table
        first_w = 3.6
        other_w = (CONTENT_W - first_w) / max(len(columns) - 1, 1)
        for index, column in enumerate(table.columns):
            column.width = Inches(first_w if index == 0 else other_w)
        for r, values in enumerate([columns, *rows]):
            for c in range(len(columns)):
                cell = table.cell(r, c)
                cell.fill.solid()
                cell.fill.fore_color.rgb = NAVY if r == 0 else (WHITE if r % 2 else SOFT)
                cell.margin_left = Inches(0.08)
                cell.margin_right = Inches(0.08)
                cell.margin_top = Emu(0)
                cell.margin_bottom = Emu(0)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                frame = cell.text_frame
                frame.word_wrap = True
                paragraph = frame.paragraphs[0]
                paragraph.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
                text = values[c] if c < len(values) else ""
                _run(
                    paragraph,
                    _clip(text.upper() if r == 0 else text, 60),
                    10 if r == 0 else 11,
                    WHITE if r == 0 else NAVY,
                    r == 0 or c == 0,
                )
        bottom = 1.3 + row_h * (len(rows) + 1)
    top = bottom + 0.35
    if analysts.methods_title:
        _text(slide, MARGIN, top, CONTENT_W, 0.3, analysts.methods_title, 13, NAVY, bold=True)
        top += 0.38
    box = _text(slide, MARGIN, top, CONTENT_W, max(0.5, 7.1 - top), "", 11, MUTED)
    frame = box.text_frame
    for index, line in enumerate(analysts.methods):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.space_after = Pt(5)
        _run(paragraph, _clip(line, 400), 11, MUTED, False)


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


def _heading(slide, number: str, title: str, *, eyebrow: str | None = None) -> None:
    label = f"{number}  ·  {eyebrow.upper()}" if eyebrow else number
    _text(slide, MARGIN, 0.32, CONTENT_W, 0.28, label, 12, ORANGE, bold=True)
    _text(slide, MARGIN, 0.55, CONTENT_W, 0.5, title, 26 if len(title) <= 50 else 22, NAVY, bold=True)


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
    if text:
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


def _chart_px(height: float) -> int:
    """Chart image height that keeps its shape at full content width."""
    return round(CHART_WIDTH * height / CONTENT_W)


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
