"""
Create or update one hub's public page from a JSON file.

The JSON is the page content (the same shape the dashboard editor saves). It
is checked against HubPageContent before anything is written.

Usage:
    python scripts/seed_hub_page.py scripts/hub_pages/addis-ababa.json --city "Addis Ababa"
    python scripts/seed_hub_page.py page.json --hub-id 16 --slug addis-ababa --publish

Without --slug the slug is the JSON file's name ("addis-ababa"). Without
--publish an existing page keeps its published state and a new one starts
unpublished, so coordinators can review it in the dashboard first.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.db.session import AsyncSessionLocal
from app.models import Hub, HubPage
from app.modules.hubs.pages import slugify
from app.modules.hubs.schemas import HubPageContent


async def main(args: argparse.Namespace) -> None:
    path = Path(args.file)
    content = HubPageContent.model_validate(json.loads(path.read_text(encoding="utf-8")))
    slug = slugify(args.slug or path.stem)

    async with AsyncSessionLocal() as db:
        if args.hub_id is not None:
            hub = await db.get(Hub, args.hub_id)
        else:
            hubs = list(
                (
                    await db.execute(
                        select(Hub).where(
                            func.lower(func.trim(Hub.hub_city)) == args.city.strip().lower()
                        )
                    )
                ).scalars()
            )
            if len(hubs) > 1:
                ids = ", ".join(str(h.id) for h in hubs)
                raise SystemExit(f"More than one hub in {args.city} ({ids}); pass --hub-id.")
            hub = hubs[0] if hubs else None
        if hub is None:
            raise SystemExit("Hub not found.")

        page = await db.get(HubPage, hub.id)
        created = page is None
        if page is None:
            page = HubPage(hub_id=hub.id, slug=slug, is_published=False)
            db.add(page)
        page.slug = slug
        page.content = content.model_dump(mode="json")
        if args.publish:
            page.is_published = True
        await db.commit()
        state = "published" if page.is_published else "unpublished"
        verb = "Created" if created else "Updated"
        print(f"{verb} the page for {hub.hub_name} (hub {hub.id}) at /{slug}, {state}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--hub-id", type=int)
    target.add_argument("--city")
    parser.add_argument("--slug")
    parser.add_argument("--publish", action="store_true")
    asyncio.run(main(parser.parse_args()))
