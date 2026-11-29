"""
Spotteron observation ORM — maps to `spotteron_api` (mobile-app points
taken during / around runs).

Columns mirror the live RDS reflection. `root_id` is the Spotteron
observation id and the local primary key (the reflected table had none).
`spotted_by` / `created_by` are Spotteron's own integers, not
user_profiles.id — do not FK them to users.

`run_id` is a nullable FK to runs._id, filled by matching spotted_at::date
+ city to runs.date + city. Unmatched rows stay NULL.

Location stays in the plain latitude / longitude columns. A GiST index
built from them (ix_spotteron_api_point) makes spatial queries fast without
changing what the mobile app writes; use observation_point() so a query
matches the indexed expression.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    func,
    literal_column,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.run import Run


class SpotteronApi(Base):
    __tablename__ = "spotteron_api"
    __table_args__ = (
        PrimaryKeyConstraint("root_id", name="spotteron_api_pkey"),
        # Built from the existing lat/lon, so whatever writes this table is
        # unchanged. A query only uses it when it repeats this exact
        # expression: go through observation_point().
        Index(
            "ix_spotteron_api_point",
            text("ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)"),
            postgresql_using="gist",
        ),
    )

    root_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[Optional[int]] = mapped_column(Integer)
    extreme_weather_event: Mapped[Optional[str]] = mapped_column(String(255))
    other_extreme_weather_event: Mapped[Optional[str]] = mapped_column(String(255))
    positive_feelings: Mapped[Optional[str]] = mapped_column(String(255))
    happy_rate: Mapped[Optional[int]] = mapped_column(Integer)
    energetic_rate: Mapped[Optional[int]] = mapped_column(Integer)
    active_rate: Mapped[Optional[int]] = mapped_column(Integer)
    healthy_rate: Mapped[Optional[int]] = mapped_column(Integer)
    negative_feelings: Mapped[Optional[str]] = mapped_column(String(255))
    anxious_rate: Mapped[Optional[int]] = mapped_column(Integer)
    frustrated_rate: Mapped[Optional[int]] = mapped_column(Integer)
    unsafe_rate: Mapped[Optional[int]] = mapped_column(Integer)
    tired_rate: Mapped[Optional[int]] = mapped_column(Integer)
    interfered_with_sleeping_last_week: Mapped[Optional[int]] = mapped_column(Integer)
    interfered_with_housework_last_week: Mapped[Optional[int]] = mapped_column(Integer)
    reason_not_relevant_sleep: Mapped[Optional[str]] = mapped_column(String(255))
    days_missed_sleep: Mapped[Optional[int]] = mapped_column(Integer)
    reason_not_relevant_housework: Mapped[Optional[str]] = mapped_column(String(255))
    days_missed_housework: Mapped[Optional[int]] = mapped_column(Integer)
    interfered_with_daily_travel: Mapped[Optional[int]] = mapped_column(Integer)
    reason_not_relevant_daily_travel: Mapped[Optional[str]] = mapped_column(String(255))
    interfered_with_work_school: Mapped[Optional[int]] = mapped_column(Integer)
    reason_not_relevant_work_school: Mapped[Optional[str]] = mapped_column(String(255))
    days_missed_household_work_school: Mapped[Optional[int]] = mapped_column(Integer)
    interefered_with_social_leisure: Mapped[Optional[int]] = mapped_column(Integer)
    reason_not_relevant_social_leisure: Mapped[Optional[str]] = mapped_column(String(255))
    days_missed_social_leisure: Mapped[Optional[int]] = mapped_column(Integer)
    interfered_with_exercise: Mapped[Optional[int]] = mapped_column(Integer)
    reason_not_relevant_exercise: Mapped[Optional[str]] = mapped_column(String(255))
    days_missed_exercise: Mapped[Optional[int]] = mapped_column(Integer)
    number_of_people_household: Mapped[Optional[int]] = mapped_column(Integer)
    additional_questions: Mapped[Optional[str]] = mapped_column(String(255))
    healthcare_last_month: Mapped[Optional[int]] = mapped_column(Integer)
    hospital_last_month: Mapped[Optional[int]] = mapped_column(Integer)
    household_healthcare_last_month: Mapped[Optional[int]] = mapped_column(Integer)
    household_hospital_last_month: Mapped[Optional[int]] = mapped_column(Integer)
    actions_to_minimise_impact: Mapped[Optional[str]] = mapped_column(String(255))
    water_quality_is_distrupted: Mapped[Optional[int]] = mapped_column(Integer)
    other_actions_to_minimise_impact: Mapped[Optional[str]] = mapped_column(String(255))
    description_how_this_event_affected_quality_of_life: Mapped[Optional[str]] = mapped_column(Text)
    activities_change_last_24_hours: Mapped[Optional[str]] = mapped_column(String(255))
    change_walking_cycling: Mapped[Optional[int]] = mapped_column(Integer)
    change_meeting_friends_family: Mapped[Optional[int]] = mapped_column(Integer)
    change_helping_caring_for_someone: Mapped[Optional[int]] = mapped_column(Integer)
    change_recreational_exercise: Mapped[Optional[int]] = mapped_column(Integer)
    change_sleeping: Mapped[Optional[int]] = mapped_column(Integer)
    change_working_outdoors: Mapped[Optional[int]] = mapped_column(Integer)
    time_spent_cycling_to_school_work: Mapped[Optional[int]] = mapped_column(Integer)
    time_spent_working_outdoors: Mapped[Optional[int]] = mapped_column(Integer)
    time_spent_recreational_exercise: Mapped[Optional[int]] = mapped_column(Integer)
    quality_of_sleep_last_night: Mapped[Optional[str]] = mapped_column(String(255))
    believe_in_healthier_more_resilient_city: Mapped[Optional[int]] = mapped_column(Integer)
    observation_is_part_of_a_project: Mapped[Optional[int]] = mapped_column(Integer)
    suggestion_to_make_city_more_healthier_sustainable: Mapped[Optional[str]] = mapped_column(Text)
    observation_type_on_the_move: Mapped[Optional[str]] = mapped_column(String(255))
    positive_features_spot: Mapped[Optional[str]] = mapped_column(Text)
    other_positive_feature: Mapped[Optional[str]] = mapped_column(String(255))
    positive_aspects_of_feature: Mapped[Optional[str]] = mapped_column(Text)
    positive_feature_aspect_description_text: Mapped[Optional[str]] = mapped_column(Text)
    positive_feature_aspect_description_audio: Mapped[Optional[str]] = mapped_column(String(255))
    negative_features_spot: Mapped[Optional[str]] = mapped_column(Text)
    negative_aspects_feature: Mapped[Optional[str]] = mapped_column(Text)
    negative_aspects_feature_description_audio: Mapped[Optional[str]] = mapped_column(String(255))
    negative_aspects_feature_description_text: Mapped[Optional[str]] = mapped_column(Text)
    days_missed_daily_travel: Mapped[Optional[int]] = mapped_column(Integer)
    imagegallery: Mapped[Optional[str]] = mapped_column(String(255))
    image_on_the_move: Mapped[Optional[str]] = mapped_column(String(255))
    other_reason_sleep: Mapped[Optional[str]] = mapped_column(String(255))
    days_missed_work_school: Mapped[Optional[int]] = mapped_column(Integer)
    other_reason_housework: Mapped[Optional[str]] = mapped_column(String(255))
    other_reason_daily_travel: Mapped[Optional[str]] = mapped_column(String(255))
    other_reason_work_school: Mapped[Optional[str]] = mapped_column(String(255))
    other_reason_social_leisure: Mapped[Optional[str]] = mapped_column(String(255))
    other_reason_exercise: Mapped[Optional[str]] = mapped_column(String(255))
    map_location_correct: Mapped[Optional[int]] = mapped_column(Integer)
    topic_role: Mapped[Optional[str]] = mapped_column(String(255))
    category: Mapped[Optional[int]] = mapped_column(Integer)
    description: Mapped[Optional[str]] = mapped_column(Text)
    image: Mapped[Optional[str]] = mapped_column(String(255))
    latitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 6))
    longitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 6))
    geo_hash: Mapped[Optional[str]] = mapped_column(String(255))
    event_id: Mapped[Optional[int]] = mapped_column(Integer)
    like_count: Mapped[Optional[int]] = mapped_column(Integer)
    like_state: Mapped[Optional[int]] = mapped_column(Integer)
    comment_count: Mapped[Optional[int]] = mapped_column(Integer)
    flag_count: Mapped[Optional[int]] = mapped_column(Integer)
    flag_state: Mapped[Optional[int]] = mapped_column(Integer)
    check_sum: Mapped[Optional[int]] = mapped_column(Integer)
    check_state: Mapped[Optional[int]] = mapped_column(Integer)
    blocking_state: Mapped[Optional[int]] = mapped_column(Integer)
    is_featured: Mapped[Optional[int]] = mapped_column(Integer)
    is_checked: Mapped[Optional[int]] = mapped_column(Integer)
    privacy_type: Mapped[Optional[int]] = mapped_column(Integer)
    state: Mapped[Optional[int]] = mapped_column(Integer)
    spotted_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    spotted_by: Mapped[Optional[int]] = mapped_column(Integer)
    spotted_by_type: Mapped[Optional[int]] = mapped_column(Integer)
    spotted_by_name: Mapped[Optional[str]] = mapped_column(String(255))
    spotted_by_image: Mapped[Optional[str]] = mapped_column(String(255))
    spotted_by_topic_role: Mapped[Optional[str]] = mapped_column(String(255))
    spotted_by_blocking_state: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    created_by: Mapped[Optional[int]] = mapped_column(Integer)
    modified_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    modified_by: Mapped[Optional[int]] = mapped_column(Integer)
    cluster: Mapped[Optional[str]] = mapped_column(String(255))
    quantity: Mapped[Optional[int]] = mapped_column(Integer)
    city: Mapped[Optional[str]] = mapped_column(String(255))
    images_path: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    audios_path: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    run_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("runs._id"),
        nullable=True,
        index=True,
    )

    run: Mapped[Optional[Run]] = relationship(
        back_populates="spotteron_observations",
        foreign_keys=[run_id],
    )


def observation_point():
    """An observation's position, written exactly as ix_spotteron_api_point
    is built (SRID inline, not a bound parameter), so spatial queries use it.
    NULL when latitude or longitude is missing."""
    return func.ST_SetSRID(
        func.ST_MakePoint(SpotteronApi.longitude, SpotteronApi.latitude),
        literal_column("4326"),
    )
