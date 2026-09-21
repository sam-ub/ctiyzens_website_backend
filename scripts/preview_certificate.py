"""Render a sample certificate PDF (and PNG preview) for design review."""

import datetime
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.modules.training.certificate import (
    build_certificate_pdf,
    certificate_id,
    track_certificate,
)

track = track_certificate(sys.argv[1] if len(sys.argv) > 1 else "run-leader")
awarded = datetime.date(2026, 9, 21)
pdf = build_certificate_pdf(
    recipient="Amara Okonkwo-Fernandes",
    track=track,
    awarded_on=awarded,
    reference=certificate_id(track, 42, awarded),
    site_url="cityzens.urbanbetter.science",
)

out = pathlib.Path(__file__).resolve().parent / "certificate-preview.pdf"
out.write_bytes(pdf)
print(out)

try:
    import fitz
except ImportError:
    sys.exit(0)

page = fitz.open(out)[0]
png = out.with_suffix(".png")
page.get_pixmap(dpi=110).save(png)
print(png)
