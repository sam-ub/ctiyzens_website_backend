"""The Cityzens slide template the insight-brief PowerPoint is built on.

The template is the team's own deck (`assets/cityzens-brief-template.pptx`,
exported from Google Slides). Its slides are samples: each kind of brief page
starts as a copy of one of them, so the brand pattern, logo, stripe and
"Thank you" slide come straight from the file. To restyle the brief, replace
the file; keep the sample order in SAMPLES (or update it).

The brief is laid out on a 13.333 × 7.5 in page. A template saved at another
16:9 size (Google Slides uses 10 × 5.625 in) is scaled up when it is opened.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches

TEMPLATE_PATH = Path(__file__).with_name("assets") / "cityzens-brief-template.pptx"
SLIDE_W = 13.333
SLIDE_H = 7.5


@dataclass(frozen=True)
class Sample:
    """Which template slide a kind of page copies, and what it keeps from it."""

    slide: int  # 1-based position in the template file
    shapes: str = "none"  # "none", "all", or "pictures" (pictures only)


# 1 cover (pattern, logo) · 3 full cyan · 5 white with the bottom stripe ·
# 6 white panel framed by the pattern · 8 "Thank you" with QR code and socials.
SAMPLES: dict[str, Sample] = {
    "cover": Sample(1, "pictures"),
    "glance": Sample(3),
    "content": Sample(5),
    "framed": Sample(6),
    "thanks": Sample(8, "all"),
}
# Pages too full for the stripe use the template's plain white title layout.
PLAIN_LAYOUT = "TITLE_ONLY"

_REL_ATTRS = (qn("r:embed"), qn("r:link"), qn("r:id"))
_SIZE_TAGS = {qn("a:rPr"), qn("a:defRPr"), qn("a:endParaRPr")}


@dataclass
class Deck:
    presentation: Presentation
    samples: list = field(default_factory=list)

    def page(self, kind: str):
        """A new slide styled as `kind` ("plain" or a key of SAMPLES)."""
        if kind == "plain":
            return _new_slide(self.presentation, _plain_layout(self.presentation, self.samples))
        sample = SAMPLES[kind]
        source = self.samples[sample.slide - 1]
        slide = _new_slide(self.presentation, source.slide_layout)
        _copy_background(source, slide)
        for shape in source.shapes:
            if sample.shapes == "all" or (
                sample.shapes == "pictures" and shape.shape_type == MSO_SHAPE_TYPE.PICTURE
            ):
                _copy_shape(source, slide, shape)
        return slide

    def finish(self) -> None:
        """Remove the template's own sample slides, leaving only the brief."""
        id_list = self.presentation.slides._sldIdLst
        for slide_id in list(id_list)[: len(self.samples)]:
            self.presentation.part.drop_rel(slide_id.rId)
            id_list.remove(slide_id)


def open_deck(path: Path = TEMPLATE_PATH) -> Deck:
    presentation = Presentation(str(path))
    _scale(presentation, Inches(SLIDE_W) / presentation.slide_width)
    return Deck(presentation, list(presentation.slides))


def _new_slide(presentation, layout):
    slide = presentation.slides.add_slide(layout)
    # Layout placeholders would show "Click to add title" while editing.
    for placeholder in list(slide.placeholders):
        placeholder._element.getparent().remove(placeholder._element)
    return slide


def _plain_layout(presentation, samples):
    master = samples[SAMPLES["content"].slide - 1].slide_layout.slide_master
    for layout in master.slide_layouts:
        if layout.name == PLAIN_LAYOUT:
            return layout
    return master.slide_layouts[0]


def _copy_background(source, slide) -> None:
    background = source._element.cSld.find(qn("p:bg"))
    if background is None:
        return
    clone = copy.deepcopy(background)
    _relink(source, slide, clone)
    slide._element.cSld.insert(0, clone)


def _copy_shape(source, slide, shape) -> None:
    clone = copy.deepcopy(shape._element)
    _relink(source, slide, clone)
    slide.shapes._spTree.append(clone)


def _relink(source, slide, element) -> None:
    """Point images (and links) in a copied element at the new slide's parts."""
    for node in element.iter():
        for attr in _REL_ATTRS:
            rid = node.get(attr)
            if not rid or rid not in source.part.rels:
                continue
            rel = source.part.rels[rid]
            if rel.is_external:
                new_rid = slide.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
            else:
                new_rid = slide.part.relate_to(rel.target_part, rel.reltype)
            node.set(attr, new_rid)


def _scale(presentation, factor: float) -> None:
    """Scale every master, layout and slide (positions, sizes, font sizes)."""
    if abs(factor - 1) < 1e-3:
        return
    width = presentation.slide_width
    height = presentation.slide_height
    presentation.slide_width = Emu(round(width * factor))
    presentation.slide_height = Emu(round(height * factor))
    parts = []
    for master in presentation.slide_masters:
        parts.append(master._element)
        parts.extend(layout._element for layout in master.slide_layouts)
    parts.extend(slide._element for slide in presentation.slides)
    for element in parts:
        for node in element.iter(qn("a:off"), qn("a:chOff")):
            for attr in ("x", "y"):
                if node.get(attr) is not None:
                    node.set(attr, str(round(int(node.get(attr)) * factor)))
        for node in element.iter(qn("a:ext"), qn("a:chExt")):
            for attr in ("cx", "cy"):
                if node.get(attr) is not None:
                    node.set(attr, str(round(int(node.get(attr)) * factor)))
        for node in element.iter():
            if node.tag in _SIZE_TAGS and node.get("sz") is not None:
                node.set("sz", str(round(int(node.get("sz")) * factor)))
