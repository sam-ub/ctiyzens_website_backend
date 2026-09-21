"""Certificate of completion PDF for a finished training track.

One layout serves both tracks — only the credential line and the curriculum
summary change. The artwork mirrors app/templates/email/base.html: cyan
hero rule, the UrbanBetter/Cityzens wordmark lockup, and the black strip
with an orange edge carrying the serif tagline. Inter and Source Serif 4
are web fonts, so the PDF falls back to the same stack the emails declare
(Helvetica / Times).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from io import BytesIO

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as pdf_canvas

from app.modules.training.curriculum import CURRICULUM_ITEMS

CYAN = HexColor("#25A9E0")
ORANGE = HexColor("#F3722E")
INK = HexColor("#000000")
TEXT = HexColor("#252525")
MUTED = HexColor("#5A6270")
RULE = HexColor("#E3E8F2")
WHITE = HexColor("#FFFFFF")

SANS = "Helvetica"
SANS_BOLD = "Helvetica-Bold"
SERIF_ITALIC = "Times-Italic"

TAGLINE = "A healthier city is everyone\u2019s business."
PAGE_WIDTH, PAGE_HEIGHT = landscape(A4)
MARGIN = 56


@dataclass(frozen=True)
class TrackCertificate:
    track_id: str
    credential: str
    code: str
    summary: str


_TRACKS = {
    "run-tracker": TrackCertificate(
        track_id="run-tracker",
        credential="Run Tracker",
        code="RT",
        summary=(
            "Qualified to carry an air-quality sensor on a Cityzens run and log "
            "street-level readings for their hub."
        ),
    ),
    "run-leader": TrackCertificate(
        track_id="run-leader",
        credential="Run Leader",
        code="RL",
        summary=(
            "Qualified to plan and lead Cityzens activations, brief a team of "
            "trackers, and turn the data they gather into advocacy."
        ),
    ),
}


def track_certificate(track_id: str) -> TrackCertificate | None:
    return _TRACKS.get(track_id)


def _curriculum_counts(track_id: str) -> tuple[int, int]:
    items = [item for item in CURRICULUM_ITEMS if item.track_id == track_id]
    quizzes = sum(1 for item in items if item.kind == "quiz")
    return len(items) - quizzes, quizzes


def certificate_id(track: TrackCertificate, user_id: int, awarded_on: date) -> str:
    return f"CZ-{track.code}-{awarded_on:%Y}-{user_id:05d}"


def certificate_filename(track: TrackCertificate, recipient: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", recipient.lower()).strip("-") or "cityzens"
    return f"{slug}-{track.track_id}-certificate.pdf"


def _tracking_text(
    c: pdf_canvas.Canvas,
    x: float,
    y: float,
    text: str,
    *,
    size: float,
    spacing: float,
    color: HexColor,
    font: str = SANS_BOLD,
    align: str = "left",
) -> None:
    """Uppercase label with letter spacing, as used for the email eyebrows."""
    if align == "right":
        x -= stringWidth(text, font, size) + spacing * len(text)
    text_object = c.beginText(x, y)
    text_object.setFont(font, size)
    text_object.setFillColor(color)
    text_object.setCharSpace(spacing)
    text_object.textOut(text)
    # Character spacing is part of the persistent text state, so it has to be
    # cleared here or every later string inherits it.
    text_object.setCharSpace(0)
    c.drawText(text_object)


def _wrapped(text: str, font: str, size: float, max_width: float) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if line and stringWidth(candidate, font, size) > max_width:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines


def _wordmark(c: pdf_canvas.Canvas, x: float, top: float, width: float = 170) -> float:
    """The HTML lockup from base.html, redrawn. Returns its bottom edge."""
    cyan_height, ink_height = 32, 30
    c.setFillColor(CYAN)
    c.rect(x, top - cyan_height, width, cyan_height, stroke=0, fill=1)
    c.setFillColor(INK)
    c.setFont(SANS_BOLD, 19)
    c.drawString(x + 10, top - cyan_height + 10, "UrbanBetter")

    bottom = top - cyan_height - ink_height
    c.setFillColor(INK)
    c.rect(x, bottom, width, ink_height, stroke=0, fill=1)
    c.setFillColor(ORANGE)
    c.rect(x, bottom, 5, ink_height, stroke=0, fill=1)
    c.setFillColor(WHITE)
    c.setFont(SERIF_ITALIC, 20)
    c.drawRightString(x + width - 10, bottom + 9, "Cityzens")
    return bottom


def _fitted_font_size(text: str, max_width: float, start: float, floor: float) -> float:
    size = start
    while size > floor and stringWidth(text, SANS_BOLD, size) > max_width:
        size -= 1
    return size


def _meta_column(
    c: pdf_canvas.Canvas,
    x: float,
    label: str,
    value: str,
    *,
    value_font: str = SANS_BOLD,
    value_size: float = 12,
) -> None:
    _tracking_text(c, x, 112, label.upper(), size=9, spacing=1.4, color=MUTED)
    c.setFont(value_font, value_size)
    c.setFillColor(INK)
    c.drawString(x, 90, value)


def build_certificate_pdf(
    *,
    recipient: str,
    track: TrackCertificate,
    awarded_on: date,
    reference: str,
    site_url: str = "",
) -> bytes:
    buffer = BytesIO()
    c = pdf_canvas.Canvas(buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    c.setTitle(f"{track.credential} certificate — {recipient}")
    c.setAuthor("UrbanBetter Cityzens")
    c.setSubject("Cityzens Academy certificate of completion")

    content_width = PAGE_WIDTH - 2 * MARGIN

    c.setFillColor(CYAN)
    c.rect(0, PAGE_HEIGHT - 14, PAGE_WIDTH, 14, stroke=0, fill=1)

    _wordmark(c, MARGIN, PAGE_HEIGHT - 50)
    _tracking_text(
        c,
        PAGE_WIDTH - MARGIN,
        PAGE_HEIGHT - 76,
        "Certificate of completion",
        size=11,
        spacing=1.8,
        color=INK,
        align="right",
    )
    c.setFont(SANS, 10)
    c.setFillColor(MUTED)
    c.drawRightString(PAGE_WIDTH - MARGIN, PAGE_HEIGHT - 94, "Cityzens Academy")

    c.setStrokeColor(RULE)
    c.setLineWidth(1)
    c.line(MARGIN, 455, PAGE_WIDTH - MARGIN, 455)

    c.setFont(SERIF_ITALIC, 15)
    c.setFillColor(MUTED)
    c.drawString(MARGIN, 408, "This certifies that")

    name_size = _fitted_font_size(recipient, content_width, 46, 22)
    c.setFont(SANS_BOLD, name_size)
    c.setFillColor(INK)
    c.drawString(MARGIN, 348, recipient)

    c.setFillColor(CYAN)
    c.rect(MARGIN, 328, 72, 4, stroke=0, fill=1)

    c.setFont(SANS, 13)
    c.setFillColor(TEXT)
    c.drawString(
        MARGIN,
        296,
        "has completed every lesson and knowledge check in the Cityzens Academy",
    )

    c.setFont(SANS_BOLD, 28)
    c.setFillColor(INK)
    c.drawString(MARGIN, 256, f"{track.credential} training track")

    lessons, quizzes = _curriculum_counts(track.track_id)
    c.setFont(SANS, 11.5)
    c.setFillColor(MUTED)
    c.drawString(
        MARGIN,
        230,
        f"{lessons} lessons · {quizzes} knowledge checks passed at 80% or above",
    )
    summary_y = 210
    for line in _wrapped(track.summary, SANS, 11.5, content_width):
        c.drawString(MARGIN, summary_y, line)
        summary_y -= 17

    c.setStrokeColor(RULE)
    c.line(MARGIN, 152, PAGE_WIDTH - MARGIN, 152)

    _meta_column(c, MARGIN, "Awarded on", f"{awarded_on:%d %B %Y}")
    _meta_column(c, MARGIN + 260, "Certificate ID", reference)
    _meta_column(
        c,
        MARGIN + 520,
        "Issued by",
        "The Cityzens Academy team",
        value_font=SERIF_ITALIC,
        value_size=14,
    )

    c.setFillColor(INK)
    c.rect(0, 0, PAGE_WIDTH, 52, stroke=0, fill=1)
    c.setFillColor(ORANGE)
    c.rect(0, 0, 10, 52, stroke=0, fill=1)
    c.setFont(SERIF_ITALIC, 16)
    c.setFillColor(WHITE)
    c.drawString(MARGIN - 26, 20, TAGLINE)
    if site_url:
        c.setFont(SANS, 11)
        c.setFillColor(HexColor("#BFC5CF"))
        c.drawRightString(PAGE_WIDTH - MARGIN, 20, site_url)

    c.showPage()
    c.save()
    return buffer.getvalue()
