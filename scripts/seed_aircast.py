"""
One-time local dev helper: load AirCast device / session / measurement
exports into the local Postgres database pointed at by .env.

What it does:
1. Connects to POSTGRES_* from .env (localhost only).
2. Creates the three aircast tables from the current models if missing.
3. Reads aircast_devices.csv, aircast_sessions.csv,
   aircast_session_measurements.csv and inserts rows, keeping original ids.
4. Skips sessions whose sensor_package_name is not in the devices file, and
   measurements whose session_id is not in the sessions that were inserted.
5. Resets aircast_sessions.id so later app-created rows don't collide.

5. Backfills devices.hub_id and sessions.run_id (city / date matches).
   Unmatched rows stay NULL. Does not link sessions.user_id to user_profiles.

Usage:
    python scripts/seed_aircast.py
    python scripts/seed_aircast.py path/to/devices.csv path/to/sessions.csv path/to/measurements.csv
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
from app.db.fk_backfill import AIRCAST_STATEMENTS  # noqa: E402
from app.models.aircast import (  # noqa: E402
    AircastDevice,
    AircastSession,
    AircastSessionMeasurement,
)

ROOT = Path(__file__).parent.parent
DEFAULT_DEVICES_CSV = ROOT / "aircast_devices.csv"
DEFAULT_SESSIONS_CSV = ROOT / "aircast_sessions.csv"
DEFAULT_MEASUREMENTS_CSV = ROOT / "aircast_session_measurements.csv"
INSERT_CHUNK = 1000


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


def parse_bool(value: str | None) -> bool | None:
    text_value = blank_to_none(value)
    if text_value is None:
        return None
    lowered = text_value.lower()
    if lowered in ("true", "t", "1", "yes"):
        return True
    if lowered in ("false", "f", "0", "no"):
        return False
    raise ValueError(f"Not a boolean: {value}")


def parse_datetime(value: str | None) -> datetime | None:
    text_value = blank_to_none(value)
    if text_value is None:
        return None
    return datetime.fromisoformat(text_value)


def parse_device(row: dict) -> dict:
    return {
        "id": int(row["id"]),
        "sensor_package_name": row["sensor_package_name"].strip(),
        "city": blank_to_none(row["city"]),
        "created_at": parse_datetime(row["created_at"]),
        "updated_at": parse_datetime(row["updated_at"]),
    }


def parse_session(row: dict) -> dict:
    return {
        "id": int(row["id"]),
        "title": blank_to_none(row["title"]),
        "start_time_local": parse_datetime(row["start_time_local"]),
        "end_time_local": parse_datetime(row["end_time_local"]),
        "contribute": parse_bool(row["contribute"]),
        "created_at": parse_datetime(row["created_at"]),
        "last_measurement_at": parse_datetime(row["last_measurement_at"]),
        "latitude": parse_float(row["latitude"]),
        "longitude": parse_float(row["longitude"]),
        "city": blank_to_none(row["city"]),
        "type": blank_to_none(row["type"]),
        "updated_at": parse_datetime(row["updated_at"]),
        "url_token": blank_to_none(row["url_token"]),
        "user_id": parse_int(row["user_id"]),
        "uuid": blank_to_none(row["uuid"]),
        "measurements_count": parse_int(row["measurements_count"]),
        "max_latitude": parse_float(row["max_latitude"]),
        "max_longitude": parse_float(row["max_longitude"]),
        "min_latitude": parse_float(row["min_latitude"]),
        "min_longitude": parse_float(row["min_longitude"]),
        "sensor_name": blank_to_none(row["sensor_name"]),
        "sensor_package_name": blank_to_none(row["sensor_package_name"]),
        "session_id": parse_int(row["session_id"]),
        "start_latitude": parse_float(row["start_latitude"]),
        "start_longitude": parse_float(row["start_longitude"]),
        "pm2_5_average_value": parse_float(row["pm2_5_average_value"]),
        "pm10_average_value": parse_float(row["pm10_average_value"]),
        "pm1_average_value": parse_float(row["pm1_average_value"]),
        "rh_average_value": parse_float(row["rh_average_value"]),
        "f_average_value": parse_float(row["f_average_value"]),
    }


def parse_measurement(row: dict) -> dict:
    return {
        "session_id": int(row["session_id"]),
        "latitude": parse_float(row["latitude"]),
        "longitude": parse_float(row["longitude"]),
        "time": parse_datetime(row["time"]),
        "pm2_5": parse_float(row["pm2_5"]),
        "pm10": parse_float(row["pm10"]),
        "pm1": parse_float(row["pm1"]),
        "rh": parse_float(row["rh"]),
        "f": parse_float(row["f"]),
        "pm2_5_airquality": blank_to_none(row["pm2_5_airquality"]),
    }


def load_csv(path: Path, parser) -> list[dict]:
    if not path.exists():
        sys.exit(f"CSV not found: {path}")
    with path.open(encoding="utf-8", newline="") as f:
        return [parser(row) for row in csv.DictReader(f)]


def insert_chunks(session: Session, table, rows: list[dict]) -> None:
    for start in range(0, len(rows), INSERT_CHUNK):
        session.execute(table.insert(), rows[start : start + INSERT_CHUNK])


def reset_id_sequence(session: Session, table: str, column: str = "id") -> None:
    session.execute(
        text(
            f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'), "
            f"(SELECT COALESCE(MAX({column}), 1) FROM {table}))"
        )
    )


def main() -> None:
    devices_csv = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DEVICES_CSV
    sessions_csv = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_SESSIONS_CSV
    measurements_csv = Path(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_MEASUREMENTS_CSV

    if settings.POSTGRES_HOST not in ("127.0.0.1", "localhost"):
        sys.exit(
            f"Refusing to seed — POSTGRES_HOST in .env is '{settings.POSTGRES_HOST}', "
            "not localhost. This script is for local dev only."
        )

    engine = create_engine(settings.database_url_sync)

    print(
        f"Creating aircast tables on {settings.POSTGRES_HOST}/{settings.POSTGRES_DB} if missing..."
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            AircastDevice.__table__,
            AircastSession.__table__,
            AircastSessionMeasurement.__table__,
        ],
    )

    devices = load_csv(devices_csv, parse_device)
    sessions = load_csv(sessions_csv, parse_session)
    measurements = load_csv(measurements_csv, parse_measurement)

    device_names = {device["sensor_package_name"] for device in devices}
    kept_sessions = [
        session
        for session in sessions
        if session["sensor_package_name"] is None or session["sensor_package_name"] in device_names
    ]
    skipped_sessions = len(sessions) - len(kept_sessions)
    session_ids = {session["id"] for session in kept_sessions}
    kept_measurements = [
        measurement
        for measurement in measurements
        if measurement["session_id"] in session_ids
    ]
    skipped_measurements = len(measurements) - len(kept_measurements)

    print(
        f"Parsed {len(devices)} devices, {len(sessions)} sessions, "
        f"{len(measurements)} measurements. Inserting "
        f"{len(kept_sessions)} sessions, {len(kept_measurements)} measurements "
        f"(skipped {skipped_sessions} sessions, {skipped_measurements} measurements)..."
    )

    with Session(engine) as db:
        if devices:
            insert_chunks(db, AircastDevice.__table__, devices)
        if kept_sessions:
            insert_chunks(db, AircastSession.__table__, kept_sessions)
        if kept_measurements:
            insert_chunks(db, AircastSessionMeasurement.__table__, kept_measurements)
        reset_id_sequence(db, "aircast_sessions")
        for stmt in AIRCAST_STATEMENTS:
            db.execute(stmt)
        db.commit()

    print(
        f"Done. Inserted {len(devices)} devices, {len(kept_sessions)} sessions, "
        f"{len(kept_measurements)} measurements."
    )


if __name__ == "__main__":
    main()
