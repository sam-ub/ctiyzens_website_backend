"""
One-time local dev helper: load the WordPress hubs / runs / run_bookings
exports into the local Postgres database pointed at by .env.

What it does:
1. Connects to POSTGRES_* from .env (expects your local DB — see the
   safety check below).
2. Creates the `hubs`, `runs`, and `run_bookings` tables from the current
   models if they don't exist yet.
3. Reads hubs.csv, runs.csv, run_bookings.csv and inserts one row per
   record, keeping the original `_id` values:
   - literal "NULL" text and empty strings in nullable CSV fields become
     Python None
   - datetimes / dates / times / ints / floats are parsed from the CSV
     strings
4. Resets each table's `_id` sequence to MAX(_id) so future app-created
   rows don't collide with the seeded ids.
5. Backfills the new integer FK columns (coordinator_id, hub_ref_id,
   run_id, runner_id, user_profiles.hub_id, runs.organiser_id). Unmatched
   users get the hub whose hub_city is the text 'None' ("No Hub in my city").

Usage:
    python scripts/seed_hubs_runs.py
    python scripts/seed_hubs_runs.py path/to/hubs.csv path/to/runs.csv path/to/run_bookings.csv
"""
import csv
import sys
from datetime import date, datetime, time
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.fk_backfill import STATEMENTS as FK_BACKFILL  # noqa: E402
from app.models.hub import Hub  # noqa: E402
from app.models.run import Run, RunBooking  # noqa: E402
from app.models.user import User  # noqa: E402

ROOT = Path(__file__).parent.parent
DEFAULT_HUBS_CSV = ROOT / "hubs.csv"
DEFAULT_RUNS_CSV = ROOT / "runs.csv"
DEFAULT_BOOKINGS_CSV = ROOT / "run_bookings.csv"


def blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped == "" or stripped.upper() == "NULL":
        return None
    return value


def parse_int(value: str | None) -> int | None:
    text_value = blank_to_none(value)
    return int(text_value) if text_value is not None else None


def parse_float(value: str | None) -> float | None:
    text_value = blank_to_none(value)
    return float(text_value) if text_value is not None else None


def parse_datetime(value: str | None) -> datetime | None:
    text_value = blank_to_none(value)
    return datetime.fromisoformat(text_value) if text_value is not None else None


def parse_date(value: str | None) -> date | None:
    text_value = blank_to_none(value)
    return date.fromisoformat(text_value) if text_value is not None else None


def parse_time(value: str | None) -> time | None:
    text_value = blank_to_none(value)
    return time.fromisoformat(text_value) if text_value is not None else None


def parse_hub(row: dict) -> dict:
    return {
        "id": int(row["_id"]),
        "cct_status": blank_to_none(row["cct_status"]),
        "hub_city": blank_to_none(row["hub_city"]),
        "hub_address": blank_to_none(row["hub_address"]),
        "hub_name": blank_to_none(row["hub_name"]),
        "hub_coordinator_first_name": blank_to_none(row["hub_coordinator_first_name"]),
        "hub_coordinator_last_name": blank_to_none(row["hub_coordinator_last_name"]),
        "hub_coordinator_email_address": blank_to_none(row["hub_coordinator_email_address"]),
        "hub_coordinator_user_id": parse_int(row["hub_coordinator_user_id"]),
        "cct_author_id": parse_int(row["cct_author_id"]),
        "cct_created": parse_datetime(row["cct_created"]),
        "cct_modified": parse_datetime(row["cct_modified"]),
        "hub_image": blank_to_none(row["hub_image"]),
        "located_at": blank_to_none(row["located_at"]),
        "hosting_organisation_url": blank_to_none(row["hosting_organisation_url"]),
        "cct_slug": blank_to_none(row["cct_slug"]),
    }


def parse_run(row: dict) -> dict:
    return {
        "id": int(row["_id"]),
        "cct_status": blank_to_none(row["cct_status"]),
        "cct_author_id": parse_int(row["cct_author_id"]),
        "cct_created": parse_datetime(row["cct_created"]),
        "cct_modified": parse_datetime(row["cct_modified"]),
        "run_name": blank_to_none(row["run_name"]),
        "run_distance": parse_float(row["run_distance"]),
        "city": blank_to_none(row["city"]),
        "starting_location": blank_to_none(row["starting_location"]),
        "date": parse_date(row["date"]),
        "starting_time": parse_time(row["starting_time"]),
        "run_description": blank_to_none(row["run_description"]),
        "run_image": blank_to_none(row["run_image"]),
        "organiser_email_address": blank_to_none(row["organiser_email_address"]),
        "whatsapp_group_chat_link": blank_to_none(row["whatsapp_group_chat_link"]),
        "starting_address": blank_to_none(row["starting_address"]),
        "route": blank_to_none(row["route"]),
        "cct_single_post_id": parse_int(row["cct_single_post_id"]),
        "country": blank_to_none(row["country"]),
        "end_address": blank_to_none(row["end_address"]),
        "hub_id": blank_to_none(row["hub_id"]),
        "run_app_info": blank_to_none(row["run_app_info"]),
        "cct_slug": blank_to_none(row["cct_slug"]),
    }


def parse_booking(row: dict) -> dict:
    return {
        "id": int(row["_id"]),
        "cct_status": blank_to_none(row["cct_status"]),
        "run_name": blank_to_none(row["run_name"]),
        "runner_first_name": blank_to_none(row["runner_first_name"]),
        "runner_last_name": blank_to_none(row["runner_last_name"]),
        "runner_photo": blank_to_none(row["runner_photo"]),
        "email_address": blank_to_none(row["email_address"]),
        "whatsapp_number": blank_to_none(row["whatsapp_number"]),
        "runner_user_id": parse_int(row["runner_user_id"]),
        "run_post_id": parse_int(row["run_post_id"]),
        "run_leader_user_id": parse_int(row["run_leader_user_id"]),
        "run_leader_email_address": blank_to_none(row["run_leader_email_address"]),
        "run_url": blank_to_none(row["run_url"]),
        "cct_author_id": parse_int(row["cct_author_id"]),
        "cct_created": parse_datetime(row["cct_created"]),
        "cct_modified": parse_datetime(row["cct_modified"]),
        "runner_shirt_size": blank_to_none(row["runner_shirt_size"]),
        "cct_slug": blank_to_none(row["cct_slug"]),
    }


def load_csv(path: Path, parser) -> list[dict]:
    if not path.exists():
        sys.exit(f"CSV not found: {path}")
    with path.open(encoding="utf-8", newline="") as f:
        return [parser(row) for row in csv.DictReader(f)]


def reset_id_sequence(session: Session, table: str) -> None:
    session.execute(
        text(
            f"SELECT setval(pg_get_serial_sequence('{table}', '_id'), "
            f'(SELECT COALESCE(MAX("_id"), 1) FROM {table}))'
        )
    )


def main() -> None:
    hubs_csv = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_HUBS_CSV
    runs_csv = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_RUNS_CSV
    bookings_csv = Path(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_BOOKINGS_CSV

    if settings.POSTGRES_HOST not in ("127.0.0.1", "localhost"):
        sys.exit(
            f"Refusing to seed — POSTGRES_HOST in .env is '{settings.POSTGRES_HOST}', "
            "not localhost. This script is for local dev only."
        )

    engine = create_engine(settings.database_url_sync)

    print(f"Creating hubs/runs/run_bookings on {settings.POSTGRES_HOST}/{settings.POSTGRES_DB} if missing...")
    Base.metadata.create_all(
        bind=engine,
        tables=[User.__table__, Hub.__table__, Run.__table__, RunBooking.__table__],
    )

    hubs = load_csv(hubs_csv, parse_hub)
    runs = load_csv(runs_csv, parse_run)
    bookings = load_csv(bookings_csv, parse_booking)
    print(
        f"Parsed {len(hubs)} hubs, {len(runs)} runs, {len(bookings)} bookings. Inserting..."
    )

    with Session(engine) as session:
        if hubs:
            session.execute(Hub.__table__.insert(), hubs)
        if runs:
            session.execute(Run.__table__.insert(), runs)
        if bookings:
            session.execute(RunBooking.__table__.insert(), bookings)
        reset_id_sequence(session, "hubs")
        reset_id_sequence(session, "runs")
        reset_id_sequence(session, "run_bookings")
        for stmt in FK_BACKFILL:
            session.execute(stmt)
        session.commit()

    print(
        f"Done. Inserted {len(hubs)} hubs, {len(runs)} runs, "
        f"{len(bookings)} run_bookings."
    )


if __name__ == "__main__":
    main()
