"""Add the Addis Ababa hub page, published, so it is live right after migrating.

The content is what The Urban Center sent for its Cityzens webpage (the same as
scripts/hub_pages/addis-ababa.json). The hub is found by its city, not its id,
so this works on any copy of the database. If the hub already has a page, it is
left alone: coordinators' own edits are never overwritten.

Photos are served by the website from public/hubs/addis-ababa/.

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-11-20
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: str | None = "e6f7a8b9c0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SLUG = "addis-ababa"
CITY = "addis ababa"

CONTENT = json.loads(
    r"""
{
    "tagline": "For a better urbanity in Ethiopia.",
    "intro": "Hosted by The Urban Center (TUC), an independent urban research and dialogue platform near Meskel Square in Addis Ababa.",
    "hero_images": [
        "/hubs/addis-ababa/dialogue.jpg",
        "/hubs/addis-ababa/roundtable.jpg"
    ],
    "video_url": null,
    "stats": [
        {
            "value": "460+",
            "label": "Events hosted in 8 years"
        },
        {
            "value": "5,500+",
            "label": "Youth in skills programmes"
        },
        {
            "value": "18+ yrs",
            "label": "On air on Sheger FM 102.1"
        }
    ],
    "mission": "The Urban Center (TUC) works to advance inclusive, people-centered, and evidence-informed urban development in Ethiopia. Our mission is to generate and translate urban knowledge into action through research, public dialogue, documentation, and collaborative practice, supporting cities to become more equitable, accessible, healthy, and resilient.",
    "what_we_do": "The Urban Center (TUC) is an independent urban research and dialogue platform based in Addis Ababa, working at the intersection of architecture, urbanism and the built environment. We combine applied research, professional exchange, and public dialogue to catalyze practical, context-driven solutions for better urbanity in Ethiopia.",
    "scope": [
        "Urban Research & Spatial Intelligence",
        "Feasibility & Market Studies",
        "Capacity Building & Knowledge Exchange",
        "Policy Influence",
        "Event Convening & Cultural Programming"
    ],
    "themes": [
        {
            "title": "The ways we move",
            "body": null
        },
        {
            "title": "The air we breathe",
            "body": null
        }
    ],
    "sdgs": [],
    "activities": [
        {
            "title": "Building youth agency",
            "body": "Empowering youth through BRIDGES construction skills, Job Opportunity Gift fairs, UTA-DO African Cities Summer School, and creative economy programs — reaching 5,500+ participants."
        },
        {
            "title": "Generating citizen science evidence for influence",
            "body": "GIS spatial analysis, field surveys, participatory workshops, and mixed-method research generating evidence on mobility, gig economy, health infrastructure, and land use across 7+ Ethiopian cities."
        },
        {
            "title": "Policy influence",
            "body": "Informing national building codes, NMT plans (2024–2028), school zone safety frameworks, and urban governance policies through direct engagement with Addis Ababa Transport Bureau and UN-Habitat."
        },
        {
            "title": "Shaping global narratives and agenda-setting",
            "body": "Hosting Urban October, Urban Dialogue Series, Diaspora Knowledge Exchange forums, and international expert talks — connecting Addis Ababa to global urban networks and multilateral platforms."
        }
    ],
    "highlights": [
        {
            "title": "NMT Evaluation & Future Plan",
            "body": "A citywide audit of pedestrian and cycling infrastructure with the Addis Ababa Transport Bureau and ITDP.",
            "image_url": "/hubs/addis-ababa/nmt-plan.jpg",
            "link_url": null
        },
        {
            "title": "School Zone Safety Pilot",
            "body": "Crash data, behavioural observation and participatory workshops on children's safety around schools.",
            "image_url": "/hubs/addis-ababa/school-zone.jpg",
            "link_url": null
        },
        {
            "title": "COVID-19 health infrastructure mapping",
            "body": "Mapping hospitals and isolation centres, revealing gaps in emergency health coverage.",
            "image_url": "/hubs/addis-ababa/health-map.jpg",
            "link_url": null
        },
        {
            "title": "Mapping Ethiopia's emerging gig economy",
            "body": "5,000+ youth voices across 7 cities, informing skills pathways and youth employment strategies.",
            "image_url": "/hubs/addis-ababa/ethiopia-map.jpg",
            "link_url": null
        }
    ],
    "people_intro": "A multidisciplinary team of urban planners, architects, researchers, and communicators with 18+ years of public engagement through the Kebet Eske Ketema radio platform on Sheger FM 102.1.",
    "coordinators_fallback": [
        {
            "name": "Miheret",
            "role": "Hub coordinator · Data analyst & graphic designer, TUC",
            "bio": "An architect by training, Miheret supports the Director of The Urban Center with research coordination, content development and knowledge dissemination, and helps produce the Kebet Eske Ketema radio programme.",
            "photo_url": "/hubs/addis-ababa/miheret.jpg"
        },
        {
            "name": "Adey",
            "role": "Hub coordinator · Urban Planning student, Addis Ababa University",
            "bio": "An intern at The Urban Center, Adey collects spatial data, produces planning maps and manages social media. A volunteer and community organiser amplifying local voices on air quality and civic participation.",
            "photo_url": "/hubs/addis-ababa/adey.jpg"
        }
    ],
    "partners": [],
    "address_lines": [
        "Menelik II Ave., Meskel Square — in front of St. Estifanos Church",
        "Ethiopian Women's Federation Building, Ground Floor",
        "Addis Ababa, Ethiopia"
    ],
    "location_image": "/hubs/addis-ababa/the-urban-center.jpg",
    "map_url": null,
    "socials": [
        {
            "label": "Website",
            "url": "https://www.the-urban-center.com"
        },
        {
            "label": "Instagram @theurban.center",
            "url": "https://www.instagram.com/theurban.center"
        },
        {
            "label": "All links (Linktree)",
            "url": "https://linktr.ee/theurbancentereth"
        }
    ],
    "radio_note": "Listen to Kebet Eske Ketema on Sheger FM 102.1.",
    "cta_image": "/hubs/addis-ababa/city-tour.jpg"
}
"""
)


def upgrade() -> None:
    # Prefer a published hub row if there are several for the city.
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO hub_pages (hub_id, slug, content, is_published)
            SELECT h._id, :slug, CAST(:content AS jsonb), true
            FROM hubs h
            WHERE lower(trim(h.hub_city)) = :city
            ORDER BY (h.cct_status IN ('publish', 'published', 'approved')) DESC, h._id
            LIMIT 1
            ON CONFLICT DO NOTHING
            """
        ),
        {"slug": SLUG, "city": CITY, "content": json.dumps(CONTENT, ensure_ascii=False)},
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text("DELETE FROM hub_pages WHERE slug = :slug"), {"slug": SLUG}
    )
