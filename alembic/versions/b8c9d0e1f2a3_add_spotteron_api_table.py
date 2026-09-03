"""Create spotteron_api table

Revision ID: b8c9d0e1f2a3
Revises: f6a1b2c3d4e5
Create Date: 2026-09-01

Mirrors the live RDS `spotteron_api` columns. Local primary key is
root_id (the reflected table had none). No run_id / user FKs yet.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, None] = "f6a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "spotteron_api",
        sa.Column("root_id", sa.Integer(), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=True),
        sa.Column("extreme_weather_event", sa.String(length=255), nullable=True),
        sa.Column("other_extreme_weather_event", sa.String(length=255), nullable=True),
        sa.Column("positive_feelings", sa.String(length=255), nullable=True),
        sa.Column("happy_rate", sa.Integer(), nullable=True),
        sa.Column("energetic_rate", sa.Integer(), nullable=True),
        sa.Column("active_rate", sa.Integer(), nullable=True),
        sa.Column("healthy_rate", sa.Integer(), nullable=True),
        sa.Column("negative_feelings", sa.String(length=255), nullable=True),
        sa.Column("anxious_rate", sa.Integer(), nullable=True),
        sa.Column("frustrated_rate", sa.Integer(), nullable=True),
        sa.Column("unsafe_rate", sa.Integer(), nullable=True),
        sa.Column("tired_rate", sa.Integer(), nullable=True),
        sa.Column("interfered_with_sleeping_last_week", sa.Integer(), nullable=True),
        sa.Column("interfered_with_housework_last_week", sa.Integer(), nullable=True),
        sa.Column("reason_not_relevant_sleep", sa.String(length=255), nullable=True),
        sa.Column("days_missed_sleep", sa.Integer(), nullable=True),
        sa.Column("reason_not_relevant_housework", sa.String(length=255), nullable=True),
        sa.Column("days_missed_housework", sa.Integer(), nullable=True),
        sa.Column("interfered_with_daily_travel", sa.Integer(), nullable=True),
        sa.Column("reason_not_relevant_daily_travel", sa.String(length=255), nullable=True),
        sa.Column("interfered_with_work_school", sa.Integer(), nullable=True),
        sa.Column("reason_not_relevant_work_school", sa.String(length=255), nullable=True),
        sa.Column("days_missed_household_work_school", sa.Integer(), nullable=True),
        sa.Column("interefered_with_social_leisure", sa.Integer(), nullable=True),
        sa.Column("reason_not_relevant_social_leisure", sa.String(length=255), nullable=True),
        sa.Column("days_missed_social_leisure", sa.Integer(), nullable=True),
        sa.Column("interfered_with_exercise", sa.Integer(), nullable=True),
        sa.Column("reason_not_relevant_exercise", sa.String(length=255), nullable=True),
        sa.Column("days_missed_exercise", sa.Integer(), nullable=True),
        sa.Column("number_of_people_household", sa.Integer(), nullable=True),
        sa.Column("additional_questions", sa.String(length=255), nullable=True),
        sa.Column("healthcare_last_month", sa.Integer(), nullable=True),
        sa.Column("hospital_last_month", sa.Integer(), nullable=True),
        sa.Column("household_healthcare_last_month", sa.Integer(), nullable=True),
        sa.Column("household_hospital_last_month", sa.Integer(), nullable=True),
        sa.Column("actions_to_minimise_impact", sa.String(length=255), nullable=True),
        sa.Column("water_quality_is_distrupted", sa.Integer(), nullable=True),
        sa.Column("other_actions_to_minimise_impact", sa.String(length=255), nullable=True),
        sa.Column("description_how_this_event_affected_quality_of_life", sa.Text(), nullable=True),
        sa.Column("activities_change_last_24_hours", sa.String(length=255), nullable=True),
        sa.Column("change_walking_cycling", sa.Integer(), nullable=True),
        sa.Column("change_meeting_friends_family", sa.Integer(), nullable=True),
        sa.Column("change_helping_caring_for_someone", sa.Integer(), nullable=True),
        sa.Column("change_recreational_exercise", sa.Integer(), nullable=True),
        sa.Column("change_sleeping", sa.Integer(), nullable=True),
        sa.Column("change_working_outdoors", sa.Integer(), nullable=True),
        sa.Column("time_spent_cycling_to_school_work", sa.Integer(), nullable=True),
        sa.Column("time_spent_working_outdoors", sa.Integer(), nullable=True),
        sa.Column("time_spent_recreational_exercise", sa.Integer(), nullable=True),
        sa.Column("quality_of_sleep_last_night", sa.String(length=255), nullable=True),
        sa.Column("believe_in_healthier_more_resilient_city", sa.Integer(), nullable=True),
        sa.Column("observation_is_part_of_a_project", sa.Integer(), nullable=True),
        sa.Column("suggestion_to_make_city_more_healthier_sustainable", sa.Text(), nullable=True),
        sa.Column("observation_type_on_the_move", sa.String(length=255), nullable=True),
        sa.Column("positive_features_spot", sa.Text(), nullable=True),
        sa.Column("other_positive_feature", sa.String(length=255), nullable=True),
        sa.Column("positive_aspects_of_feature", sa.Text(), nullable=True),
        sa.Column("positive_feature_aspect_description_text", sa.Text(), nullable=True),
        sa.Column("positive_feature_aspect_description_audio", sa.String(length=255), nullable=True),
        sa.Column("negative_features_spot", sa.Text(), nullable=True),
        sa.Column("negative_aspects_feature", sa.Text(), nullable=True),
        sa.Column("negative_aspects_feature_description_audio", sa.String(length=255), nullable=True),
        sa.Column("negative_aspects_feature_description_text", sa.Text(), nullable=True),
        sa.Column("days_missed_daily_travel", sa.Integer(), nullable=True),
        sa.Column("imagegallery", sa.String(length=255), nullable=True),
        sa.Column("image_on_the_move", sa.String(length=255), nullable=True),
        sa.Column("other_reason_sleep", sa.String(length=255), nullable=True),
        sa.Column("days_missed_work_school", sa.Integer(), nullable=True),
        sa.Column("other_reason_housework", sa.String(length=255), nullable=True),
        sa.Column("other_reason_daily_travel", sa.String(length=255), nullable=True),
        sa.Column("other_reason_work_school", sa.String(length=255), nullable=True),
        sa.Column("other_reason_social_leisure", sa.String(length=255), nullable=True),
        sa.Column("other_reason_exercise", sa.String(length=255), nullable=True),
        sa.Column("map_location_correct", sa.Integer(), nullable=True),
        sa.Column("topic_role", sa.String(length=255), nullable=True),
        sa.Column("category", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image", sa.String(length=255), nullable=True),
        sa.Column("latitude", sa.Numeric(10, 6), nullable=True),
        sa.Column("longitude", sa.Numeric(10, 6), nullable=True),
        sa.Column("geo_hash", sa.String(length=255), nullable=True),
        sa.Column("event_id", sa.Integer(), nullable=True),
        sa.Column("like_count", sa.Integer(), nullable=True),
        sa.Column("like_state", sa.Integer(), nullable=True),
        sa.Column("comment_count", sa.Integer(), nullable=True),
        sa.Column("flag_count", sa.Integer(), nullable=True),
        sa.Column("flag_state", sa.Integer(), nullable=True),
        sa.Column("check_sum", sa.Integer(), nullable=True),
        sa.Column("check_state", sa.Integer(), nullable=True),
        sa.Column("blocking_state", sa.Integer(), nullable=True),
        sa.Column("is_featured", sa.Integer(), nullable=True),
        sa.Column("is_checked", sa.Integer(), nullable=True),
        sa.Column("privacy_type", sa.Integer(), nullable=True),
        sa.Column("state", sa.Integer(), nullable=True),
        sa.Column("spotted_at", sa.DateTime(), nullable=True),
        sa.Column("spotted_by", sa.Integer(), nullable=True),
        sa.Column("spotted_by_type", sa.Integer(), nullable=True),
        sa.Column("spotted_by_name", sa.String(length=255), nullable=True),
        sa.Column("spotted_by_image", sa.String(length=255), nullable=True),
        sa.Column("spotted_by_topic_role", sa.String(length=255), nullable=True),
        sa.Column("spotted_by_blocking_state", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("modified_at", sa.DateTime(), nullable=True),
        sa.Column("modified_by", sa.Integer(), nullable=True),
        sa.Column("cluster", sa.String(length=255), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("city", sa.String(length=255), nullable=True),
        sa.Column("images_path", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("audios_path", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("root_id", name="spotteron_api_pkey"),
    )


def downgrade() -> None:
    op.drop_table("spotteron_api")
