"""
One-time local dev helper: load Spotteron observation exports into the
local Postgres database pointed at by .env.

What it does:
1. Connects to POSTGRES_* from .env (localhost only).
2. Creates spotteron_api from the current model if missing.
3. Reads spotteron_api.csv and inserts rows, keeping original root_id
   values. Postgres array literals in images_path / audios_path become
   Python lists. Literal "NULL" and empty strings become None.
4. Backfills run_id (spotted_at::date + city -> runs.date + city).
   Unmatched rows stay NULL. Does not link spotted_by / created_by to
   user_profiles.

Usage:
    python scripts/seed_spotteron.py
    python scripts/seed_spotteron.py path/to/spotteron_api.csv
"""
import csv
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.fk_backfill import SPOTTERON_STATEMENTS  # noqa: E402
from app.models.spotteron import SpotteronApi  # noqa: E402

ROOT = Path(__file__).parent.parent
DEFAULT_CSV = ROOT / "spotteron_api.csv"
INSERT_CHUNK = 500

INT_FIELDS = frozenset(
    {
        "root_id",
        "topic_id",
        "happy_rate",
        "energetic_rate",
        "active_rate",
        "healthy_rate",
        "anxious_rate",
        "frustrated_rate",
        "unsafe_rate",
        "tired_rate",
        "interfered_with_sleeping_last_week",
        "interfered_with_housework_last_week",
        "days_missed_sleep",
        "days_missed_housework",
        "interfered_with_daily_travel",
        "interfered_with_work_school",
        "days_missed_household_work_school",
        "interefered_with_social_leisure",
        "days_missed_social_leisure",
        "interfered_with_exercise",
        "days_missed_exercise",
        "number_of_people_household",
        "healthcare_last_month",
        "hospital_last_month",
        "household_healthcare_last_month",
        "household_hospital_last_month",
        "water_quality_is_distrupted",
        "change_walking_cycling",
        "change_meeting_friends_family",
        "change_helping_caring_for_someone",
        "change_recreational_exercise",
        "change_sleeping",
        "change_working_outdoors",
        "time_spent_cycling_to_school_work",
        "time_spent_working_outdoors",
        "time_spent_recreational_exercise",
        "believe_in_healthier_more_resilient_city",
        "observation_is_part_of_a_project",
        "days_missed_daily_travel",
        "days_missed_work_school",
        "map_location_correct",
        "category",
        "event_id",
        "like_count",
        "like_state",
        "comment_count",
        "flag_count",
        "flag_state",
        "check_sum",
        "check_state",
        "blocking_state",
        "is_featured",
        "is_checked",
        "privacy_type",
        "state",
        "spotted_by",
        "spotted_by_type",
        "spotted_by_blocking_state",
        "created_by",
        "modified_by",
        "quantity",
    }
)
DATETIME_FIELDS = frozenset({"spotted_at", "created_at", "modified_at"})
NUMERIC_FIELDS = frozenset({"latitude", "longitude"})
ARRAY_FIELDS = frozenset({"images_path", "audios_path"})
MODEL_COLUMNS = {column.name for column in SpotteronApi.__table__.columns}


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


def parse_numeric(value: str | None) -> Decimal | None:
    text_value = blank_to_none(value)
    return Decimal(text_value) if text_value is not None else None


def parse_datetime(value: str | None) -> datetime | None:
    text_value = blank_to_none(value)
    if text_value is None:
        return None
    return datetime.fromisoformat(text_value)


def parse_pg_text_array(value: str | None) -> list[str] | None:
    text_value = blank_to_none(value)
    if text_value is None:
        return None
    inner = text_value
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1]
    if inner == "":
        return []
    return [part.strip() for part in inner.split(",") if part.strip() != ""]


def parse_row(row: dict) -> dict:
    parsed: dict = {}
    for key, value in row.items():
        if key not in MODEL_COLUMNS:
            continue
        if key in INT_FIELDS:
            parsed[key] = parse_int(value)
        elif key in DATETIME_FIELDS:
            parsed[key] = parse_datetime(value)
        elif key in NUMERIC_FIELDS:
            parsed[key] = parse_numeric(value)
        elif key in ARRAY_FIELDS:
            parsed[key] = parse_pg_text_array(value)
        else:
            parsed[key] = blank_to_none(value)
    return parsed


def load_csv(path: Path) -> list[dict]:
    if not path.exists():
        sys.exit(f"CSV not found: {path}")
    with path.open(encoding="utf-8", newline="") as f:
        rows = [parse_row(row) for row in csv.DictReader(f)]
    missing = [i for i, row in enumerate(rows) if row.get("root_id") is None]
    if missing:
        sys.exit(f"CSV rows missing root_id (first at line {missing[0] + 2})")
    return rows


def insert_chunks(session: Session, table, rows: list[dict]) -> None:
    for start in range(0, len(rows), INSERT_CHUNK):
        session.execute(table.insert(), rows[start : start + INSERT_CHUNK])


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV

    if settings.POSTGRES_HOST not in ("127.0.0.1", "localhost"):
        sys.exit(
            f"Refusing to seed — POSTGRES_HOST in .env is '{settings.POSTGRES_HOST}', "
            "not localhost. This script is for local dev only."
        )

    engine = create_engine(settings.database_url_sync)

    print(
        f"Creating spotteron_api on {settings.POSTGRES_HOST}/{settings.POSTGRES_DB} if missing..."
    )
    Base.metadata.create_all(bind=engine, tables=[SpotteronApi.__table__])

    rows = load_csv(csv_path)
    print(f"Parsed {len(rows)} observations from {csv_path.name}. Inserting...")

    with Session(engine) as db:
        if rows:
            insert_chunks(db, SpotteronApi.__table__, rows)
        for stmt in SPOTTERON_STATEMENTS:
            db.execute(stmt)
        db.commit()

    print(f"Done. Inserted {len(rows)} spotteron_api rows (run_id backfilled where date+city matched).")


if __name__ == "__main__":
    main()
