"""
One-time local dev helper: backfill User.password_hash on the already-seeded
user_profiles table from a WordPress user export (wp_users_with_pass.csv),
matched by email (case-insensitive).

Run scripts/seed_users.py first — this script only UPDATEs existing rows,
it doesn't insert new users.

Hash handling:
- user_pass is stored exactly as exported from WordPress — no
  transformation. This includes the "$wp$" prefix WordPress puts on its
  newer bcrypt hashes ("$wp$2y$10$...") and the older phpass format
  ("$P$..."). Any translation needed for app.core.security's passlib
  CryptContext to verify these (e.g. stripping "$wp$") should happen at
  verify-time in the auth module, not by mutating the stored value here.
- Rows with a blank user_email (e.g. WP's auto-generated "Temp User"
  placeholders) are skipped — there's nothing to match them to.
- If more than one user_profiles row shares the same email (case-
  insensitively) — a known pre-existing duplicate — the same hash is
  applied to all of them, rather than arbitrarily picking one.

Usage:
    python scripts/seed_user_passwords.py [path/to/wp_users_with_pass.csv]
"""
import csv
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings  # noqa: E402

DEFAULT_CSV_PATH = Path(__file__).parent.parent / "wp_users_with_pass.csv"


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV_PATH
    if not csv_path.exists():
        sys.exit(f"CSV not found: {csv_path}")

    if settings.POSTGRES_HOST not in ("127.0.0.1", "localhost"):
        sys.exit(
            f"Refusing to seed — POSTGRES_HOST in .env is '{settings.POSTGRES_HOST}', "
            "not localhost. This script is for local dev only."
        )

    with csv_path.open(encoding="utf-8", newline="") as f:
        wp_rows = list(csv.DictReader(f))

    updates: list[dict] = []
    skipped_blank_email = 0

    for row in wp_rows:
        email = row["user_email"].strip().lower()
        if not email:
            skipped_blank_email += 1
            continue

        updates.append({"email": email, "password_hash": row["user_pass"]})

    print(
        f"Parsed {len(wp_rows)} WP users -> {len(updates)} usable "
        f"(skipped {skipped_blank_email} blank email)"
    )

    engine = create_engine(settings.database_url_sync)
    matched = 0
    unmatched: list[str] = []

    with Session(engine) as session:
        for u in updates:
            result = session.execute(
                text(
                    "UPDATE user_profiles SET password_hash = :password_hash "
                    "WHERE lower(email) = :email"
                ),
                u,
            )
            if result.rowcount:
                matched += result.rowcount
            else:
                unmatched.append(u["email"])
        session.commit()

    print(f"Updated {matched} user_profiles rows with a password_hash.")
    if unmatched:
        print(f"{len(unmatched)} WP emails had no matching user_profiles row:")
        for e in unmatched[:20]:
            print(f"  - {e}")
        if len(unmatched) > 20:
            print(f"  ... and {len(unmatched) - 20} more")


if __name__ == "__main__":
    main()
