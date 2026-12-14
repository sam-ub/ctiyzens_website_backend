"""
Upload the first hub insight briefs (Accra, Lagos, Nairobi) to S3 and the database.

The folder holds one sub-folder per hub, named after the hub's city:

    Insight briefs/
        Accra/    1st Quarter AIB (1).pdf, ...
        Lagos/    1st Quarter Activation Insight Brief.docx.pdf, ...
        Nairobi/  Activation 1 - Insights Brief For Hewa Safi Maisha Bora.pdf, ...

BRIEFS below gives each file its title and the order it is shown in (oldest
first). Briefs are added one by one in that order, so their upload times keep
it. A brief whose title the hub already has is skipped, so the script can be
run again safely.

It writes to the S3 bucket and database in .env. Without --apply it only shows
what it would do.

Usage:
    python scripts/upload_insight_briefs.py "C:/Users/me/Downloads/Insight briefs"
    python scripts/upload_insight_briefs.py "C:/Users/me/Downloads/Insight briefs" --apply
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models import Hub, InsightBrief
from app.modules.insight_briefs.service import hub_id_for_slug
from app.modules.media import s3
from app.modules.media.schemas import MAX_INSIGHT_BRIEF_BYTES

#: Hub folder -> (file name, title), oldest first.
BRIEFS: dict[str, list[tuple[str, str]]] = {
    "Accra": [
        ("1st Quarter AIB (1).pdf", "1st Quarter Activation Insight Brief"),
        ("2nd Quarter Activation Insight Brief  (1).pdf", "2nd Quarter Activation Insight Brief"),
        ("3rd Quarter Activation Insight Brief .pdf", "3rd Quarter Activation Insight Brief"),
    ],
    "Lagos": [
        ("1st Quarter Activation Insight Brief.docx.pdf", "1st Quarter Activation Insight Brief"),
        ("2nd Quarter Activation Insight Brief.docx.pdf", "2nd Quarter Activation Insight Brief"),
        ("3rd Quarter Activation Insight Brief.docx.pdf", "3rd Quarter Activation Insight Brief"),
    ],
    "Nairobi": [
        (
            "Activation 1 - Insights Brief For Hewa Safi Maisha Bora.pdf",
            "Activation 1: Hewa Safi Maisha Bora",
        ),
        (
            "AIB 2 - Pumzi ya Jiji - Kamukunji Activation Insights Brief (1).pdf",
            "Activation 2: Pumzi ya Jiji, Kamukunji",
        ),
        ("AIB 3 - Ng'ando walk Insights Brief.pdf", "Activation 3: Ng'ando Walk"),
    ],
}


def _read_pdf(path: Path) -> bytes:
    content = path.read_bytes()
    if not content.startswith(s3.PDF_MAGIC):
        raise SystemExit(f"{path} is not a PDF.")
    if len(content) > MAX_INSIGHT_BRIEF_BYTES:
        raise SystemExit(f"{path} is larger than {MAX_INSIGHT_BRIEF_BYTES // (1024 * 1024)} MB.")
    return content


async def main(args: argparse.Namespace) -> None:
    root = Path(args.folder)
    # Check every file first, so a typo does not leave a hub half uploaded.
    files = {
        hub: [(root / hub / name, title, _read_pdf(root / hub / name)) for name, title in briefs]
        for hub, briefs in BRIEFS.items()
    }

    mode = "Uploading" if args.apply else "Dry run (pass --apply to upload)"
    print(f"{mode}: bucket {settings.S3_BUCKET_NAME!r}, folder {settings.FOLDER!r}, "
          f"database {settings.POSTGRES_HOST}/{settings.POSTGRES_DB}")

    async with AsyncSessionLocal() as db:
        for hub_folder, briefs in files.items():
            hub_id = await hub_id_for_slug(db, hub_folder)
            if hub_id is None:
                raise SystemExit(f"No hub found for {hub_folder!r}.")
            hub = await db.get(Hub, hub_id)
            existing = set(
                (await db.scalars(select(InsightBrief.title).where(InsightBrief.hub_id == hub_id))).all()
            )
            print(f"\n{hub.hub_name} (hub {hub_id})")
            for path, title, content in briefs:
                if title in existing:
                    print(f"  skip   {title} (already there)")
                    continue
                if not args.apply:
                    print(f"  add    {title}  <- {path.name} ({len(content):,} bytes)")
                    continue
                key = s3.build_insight_brief_key(hub_id, path.name)
                await asyncio.to_thread(
                    s3.get_s3_client().put_object,
                    Bucket=settings.S3_BUCKET_NAME,
                    Key=key,
                    Body=content,
                    ContentType="application/pdf",
                    CacheControl=s3.PROJECT_MEDIA_CACHE_CONTROL,
                )
                db.add(
                    InsightBrief(
                        hub_id=hub_id,
                        title=title,
                        file_key=key,
                        file_name=path.name,
                        file_size=len(content),
                    )
                )
                # One commit per brief, so each gets its own upload time.
                await db.commit()
                print(f"  added  {title}  -> {key}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", help="Folder with one sub-folder per hub (Accra, Lagos, Nairobi).")
    parser.add_argument("--apply", action="store_true", help="Upload and save. Without it, only print the plan.")
    asyncio.run(main(parser.parse_args()))
