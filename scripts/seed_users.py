"""
One-time local dev helper: load the WordPress `user_profiles` export
(user_profiles.csv) into the local Postgres database pointed at by .env.

What it does:
1. Connects to POSTGRES_* from .env (expects your local DB — see the
   safety check below).
2. Creates the `user_profiles` table from the current app.models.user.User
   model if it doesn't exist yet (local DB starts empty; no migration
   needed here, that's a separate concern for the real RDS table).
3. Reads user_profiles.csv and inserts one row per record:
   - columns present in the CSV are filled in as-is
   - profile_photo is always set to NULL (the CSV has no real image data,
     just a stray "binary data" placeholder string in one row)
   - literal "NULL" text in nullable CSV fields becomes Python None
   - new auth columns not in the CSV (password_hash, google_sub,
     last_login_at) are left NULL; is_active/is_verified use their column
     defaults
4. Resets the `user_profiles_id_seq` sequence to MAX(id)+1 so future
   app-created users don't collide with the seeded ids (we insert the
   original ids explicitly to keep them stable for other tables that
   reference user_id/etc.).

Usage:
    python scripts/seed_users.py [path/to/user_profiles.csv]
"""
import csv
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models.hub import Hub  # noqa: E402
from app.models.user import User  # noqa: E402

DEFAULT_CSV_PATH = Path(__file__).parent.parent / "user_profiles.csv"


def parse_row(row: dict) -> dict:
    def null_if(value: str) -> str | None:
        return None if value == "NULL" else value

    return {
        "id": int(row["id"]),
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "whatsapp_number": row["whatsapp_number"],
        "short_bio": row["short_bio"],
        "age_range": row["age_range"],
        "user_location_country": row["user_location_country"],
        "user_location_city": null_if(row["user_location_city"]),
        "chosen_cityzens_hub": row["chosen_cityzens_hub"],
        "profile_photo": None,  # see module docstring — no real image data in the CSV
        "user_id": int(row["user_id"]) if null_if(row["user_id"]) else None,
        "created_at": datetime.fromisoformat(row["created_at"]),
        "updated_at": datetime.fromisoformat(row["updated_at"]),
        "sex": row["sex"],
        "work_sector": row["work_sector"],
        "if_work_selected_other": null_if(row["if_work_selected_other"]),
        # Auth columns: not in the CSV, left unset -> NULL / column defaults.
    }


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV_PATH
    if not csv_path.exists():
        sys.exit(f"CSV not found: {csv_path}")

    if settings.POSTGRES_HOST not in ("127.0.0.1", "localhost"):
        sys.exit(
            f"Refusing to seed — POSTGRES_HOST in .env is '{settings.POSTGRES_HOST}', "
            "not localhost. This script is for local dev only."
        )

    engine = create_engine(settings.database_url_sync)

    print(f"Creating user_profiles table on {settings.POSTGRES_HOST}/{settings.POSTGRES_DB} if missing...")
    Base.metadata.create_all(bind=engine, tables=[User.__table__, Hub.__table__])

    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = [parse_row(r) for r in csv.DictReader(f)]

    print(f"Parsed {len(rows)} rows from {csv_path.name}. Inserting...")

    with Session(engine) as session:
        session.execute(User.__table__.insert(), rows)
        session.execute(
            text(
                "SELECT setval('user_profiles_id_seq', (SELECT MAX(id) FROM user_profiles))"
            )
        )
        session.commit()

    print(f"Done. Inserted {len(rows)} users into user_profiles.")


if __name__ == "__main__":
    main()
