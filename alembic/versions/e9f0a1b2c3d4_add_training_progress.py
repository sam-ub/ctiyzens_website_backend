"""Add persistent training progress and backfill legacy course completions.

The legacy completions come from a dump of the WordPress-era
`courses_completed` table rather than the live table, so this import stays
reproducible even once that table is retired. The dump is gitignored
(`*.csv`), so it has to be present at the repository root when this
migration runs.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-09-21
"""

import csv
import datetime
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa

from alembic import op

revision: str = "e9f0a1b2c3d4"
down_revision: str | None = "d8e9f0a1b2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CSV_PATH = Path(__file__).resolve().parents[2] / "courses_completed.csv"

TRACKER_TITLE = "Run Trackers | Contributing to data collection"
LEADER_TITLE = (
    "Run Leaders | Organising campaigns and mobilising other Cityzens "
    "to join #Cityzens4CleanAir"
)

MODULE_SIZES = {
    "tracker-01": 1,
    "tracker-02": 8,
    "tracker-03": 9,
    "tracker-04": 10,
    "leader-01": 12,
    "leader-02": 13,
    "leader-03": 15,
    "leader-04": 13,
    "leader-05": 17,
    "leader-06": 15,
    "leader-07": 18,
    "leader-08": 6,
}
QUIZ_ITEM_IDS = {
    "tracker-02-08",
    "tracker-03-09",
    "tracker-04-10",
    "leader-02-13",
    "leader-03-15",
    "leader-04-13",
    "leader-05-17",
    "leader-06-15",
    "leader-07-18",
}


def _parse_finished_date(value: str) -> datetime.datetime | None:
    value = value.strip()
    if not value:
        return None
    return datetime.datetime.fromisoformat(value)


def _load_legacy_completions() -> list[tuple[str, str, datetime.datetime | None]]:
    if not CSV_PATH.exists():
        raise RuntimeError(
            f"{CSV_PATH.name} is required to backfill training progress but was "
            f"not found at {CSV_PATH}."
        )

    rows: list[tuple[str, str, datetime.datetime | None]] = []
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            title = (row.get("course_title") or "").strip()
            if title not in (TRACKER_TITLE, LEADER_TITLE):
                continue
            email = (row.get("user_email") or "").strip().lower()
            if not email:
                continue
            rows.append(
                (email, title, _parse_finished_date(row.get("finished_date") or ""))
            )
    return rows


def _track_items(track: str) -> list[tuple[str, str]]:
    prefix = "tracker-" if track == "run-tracker" else "leader-"
    return [
        (
            item_id,
            "quiz" if item_id in QUIZ_ITEM_IDS else "lesson",
        )
        for module_id, size in MODULE_SIZES.items()
        if module_id.startswith(prefix)
        for number in range(1, size + 1)
        for item_id in (f"{module_id}-{number:02d}",)
    ]


def upgrade() -> None:
    op.create_table(
        "training_progress",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.String(length=64), nullable=False),
        sa.Column("item_kind", sa.String(length=16), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("total", sa.Integer(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "item_kind IN ('lesson', 'quiz')",
            name="ck_training_progress_item_kind",
        ),
        sa.CheckConstraint(
            "score IS NULL OR score >= 0",
            name="ck_training_progress_score_nonnegative",
        ),
        sa.CheckConstraint(
            "total IS NULL OR total > 0",
            name="ck_training_progress_total_positive",
        ),
        sa.CheckConstraint(
            "score IS NULL OR total IS NULL OR score <= total",
            name="ck_training_progress_score_lte_total",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_profiles.id"],
            name="fk_training_progress_user_id_user_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_training_progress"),
        sa.UniqueConstraint(
            "user_id",
            "item_id",
            name="uq_training_progress_user_item",
        ),
    )
    op.create_index(
        "ix_training_progress_user_id",
        "training_progress",
        ["user_id"],
    )

    bind = op.get_bind()
    users = sa.table(
        "user_profiles",
        sa.column("id", sa.Integer()),
        sa.column("email", sa.String()),
        sa.column("run_tracker", sa.Boolean()),
        sa.column("run_leader", sa.Boolean()),
    )
    progress = sa.table(
        "training_progress",
        sa.column("user_id", sa.Integer()),
        sa.column("item_id", sa.String()),
        sa.column("item_kind", sa.String()),
        sa.column("passed", sa.Boolean()),
        sa.column("completed_at", sa.DateTime(timezone=True)),
    )

    user_rows = bind.execute(sa.select(users.c.id, users.c.email)).all()
    user_ids_by_email = {
        row.email.strip().lower(): row.id
        for row in user_rows
        if row.email and row.email.strip()
    }
    rows_by_key: dict[tuple[int, str], dict[str, object]] = {}
    tracker_user_ids: set[int] = set()
    leader_user_ids: set[int] = set()
    for email, course_title, finished_date in _load_legacy_completions():
        user_id = user_ids_by_email.get(email)
        if user_id is None:
            continue
        track = "run-tracker" if course_title == TRACKER_TITLE else "run-leader"
        if track == "run-tracker":
            tracker_user_ids.add(user_id)
        else:
            leader_user_ids.add(user_id)
        for item_id, item_kind in _track_items(track):
            key = (user_id, item_id)
            existing = rows_by_key.get(key)
            if existing is None or (
                finished_date
                and (
                    existing["completed_at"] is None
                    or finished_date < existing["completed_at"]
                )
            ):
                rows_by_key[key] = {
                    "user_id": user_id,
                    "item_id": item_id,
                    "item_kind": item_kind,
                    "passed": True if item_kind == "quiz" else None,
                    "completed_at": finished_date,
                }

    backfill_rows = list(rows_by_key.values())
    for offset in range(0, len(backfill_rows), 1_000):
        op.bulk_insert(progress, backfill_rows[offset : offset + 1_000])

    if tracker_user_ids:
        bind.execute(
            sa.update(users)
            .where(users.c.id.in_(tracker_user_ids))
            .values(run_tracker=True)
        )
    if leader_user_ids:
        bind.execute(
            sa.update(users)
            .where(users.c.id.in_(leader_user_ids))
            .values(run_leader=True)
        )


def downgrade() -> None:
    op.drop_index("ix_training_progress_user_id", table_name="training_progress")
    op.drop_table("training_progress")
