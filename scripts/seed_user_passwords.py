"""
Backfill User.password_hash on user_profiles from a WordPress user export
(wp_users_with_pass.csv), matched by email (case-insensitive).

Run scripts/seed_users.py first for a fresh DB — this script only UPDATEs
existing rows, it doesn't insert new users.

Hash handling:
- user_pass is stored exactly as exported from WordPress — no
  transformation. This includes the "$wp$" prefix WordPress puts on its
  newer bcrypt hashes ("$wp$2y$10$...") and the older phpass format
  ("$P$..."). Any translation needed for app.core.security's passlib
  CryptContext to verify these (e.g. stripping "$wp$") happens at
  verify-time in the auth module, not by mutating the stored value here.
- Rows with a blank user_email (e.g. WP's auto-generated "Temp User"
  placeholders) are skipped — there's nothing to match them to.
- If more than one user_profiles row shares the same email (case-
  insensitively) — a known pre-existing duplicate — the same hash is
  applied to all of them, rather than arbitrarily picking one.

Connecting to RDS:
When POSTGRES_HOST in .env is localhost, this connects directly with no
SSL, same as always. When it's the real RDS host, RDS isn't publicly
accessible, so by default this assumes an SSH tunnel is already open (the
same one used for alembic / generate_models.py):

    ssh -i ub-data-sshkey.pem -N -L 15432:<rds-host>:5432 ubuntu@<bastion>

and connects to 127.0.0.1:15432 with sslmode=verify-ca (validates the cert
is genuinely AWS-signed, but skips hostname matching, since the hostname
you connect to through the tunnel is 127.0.0.1, not the name in the cert).
--direct connects straight to POSTGRES_HOST/PORT with the stricter
verify-full instead (only works from inside the VPC).

Usage:
    python scripts/seed_user_passwords.py                    # local DB, or via tunnel if .env points at RDS
    python scripts/seed_user_passwords.py --host X --port Y  # override the tunnel port
    python scripts/seed_user_passwords.py --direct           # connect straight to POSTGRES_HOST from .env
    python scripts/seed_user_passwords.py path/to/other.csv  # different CSV path
"""
import argparse
import csv
import sys
from pathlib import Path
from urllib.parse import quote_plus

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings  # noqa: E402

DEFAULT_CSV_PATH = Path(__file__).parent.parent / "wp_users_with_pass.csv"
CA_BUNDLE_PATH = Path(__file__).parent.parent / "global-bundle.pem"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def build_engine(args: argparse.Namespace) -> Engine:
    if settings.POSTGRES_HOST in LOCAL_HOSTS:
        print(f"Connecting to local {settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}...")
        return create_engine(settings.database_url_sync)

    if not CA_BUNDLE_PATH.exists():
        sys.exit(f"Could not find {CA_BUNDLE_PATH} (needed for sslmode=verify-ca/verify-full)")

    host = settings.POSTGRES_HOST if args.direct else args.host
    port = settings.POSTGRES_PORT if args.direct else args.port
    sslmode = "verify-full" if args.direct else "verify-ca"

    url = (
        f"postgresql+psycopg2://{quote_plus(settings.POSTGRES_USER)}:{quote_plus(settings.POSTGRES_PASSWORD)}"
        f"@{host}:{port}/{settings.POSTGRES_DB}"
        f"?sslmode={sslmode}&sslrootcert={quote_plus(str(CA_BUNDLE_PATH))}"
    )
    print(f"Connecting via {host}:{port}/{settings.POSTGRES_DB} (sslmode={sslmode})...")
    return create_engine(url)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path", nargs="?", default=str(DEFAULT_CSV_PATH))
    parser.add_argument("--host", default="127.0.0.1", help="Tunnel host (default: 127.0.0.1)")
    parser.add_argument("--port", default="15432", help="Tunnel port (default: 15432)")
    parser.add_argument(
        "--direct", action="store_true",
        help="Connect straight to POSTGRES_HOST/PORT from .env instead of the tunnel (only works from inside the VPC)",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv_path)
    if not csv_path.exists():
        sys.exit(f"CSV not found: {csv_path}")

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

    engine = build_engine(args)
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