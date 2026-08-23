from typing import Optional
import datetime
import decimal
import enum

from sqlalchemy import BigInteger, Boolean, Column, Date, DateTime, Double, Enum, ForeignKeyConstraint, Index, Integer, JSON, LargeBinary, Numeric, PrimaryKeyConstraint, REAL, String, Table, Text, Time, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

class Base(DeclarativeBase):
    pass


class PeriodClasses(str, enum.Enum):
    HOURLY = 'hourly'
    DAILY = 'daily'
    MONTHLY = 'monthly'
    YEARLY = 'yearly'


class AircastDevices(Base):
    __tablename__ = 'aircast_devices'
    __table_args__ = (
        PrimaryKeyConstraint('sensor_package_name', name='aircast_devices_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, nullable=False)
    sensor_package_name: Mapped[str] = mapped_column(String(255), primary_key=True)
    city: Mapped[Optional[str]] = mapped_column(String(255))
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, server_default=text('CURRENT_TIMESTAMP'))
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, server_default=text('CURRENT_TIMESTAMP'))

    aircast_sessions: Mapped[list['AircastSessions']] = relationship('AircastSessions', back_populates='aircast_devices')


class AirqoDevicesInfo(Base):
    __tablename__ = 'airqo_devices_info'
    __table_args__ = (
        PrimaryKeyConstraint('device_name', name='airqo_devices_info_pkey'),
    )

    device_name: Mapped[str] = mapped_column(String(255), primary_key=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    device_id: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float] = mapped_column(Double(53), nullable=False)
    longitude: Mapped[float] = mapped_column(Double(53), nullable=False)
    city: Mapped[str] = mapped_column(String(255), nullable=False)

    airqo_devices_measurements: Mapped[list['AirqoDevicesMeasurements']] = relationship('AirqoDevicesMeasurements', back_populates='airqo_devices_info')


t_airqo_sites_info = Table(
    'airqo_sites_info', Base.metadata,
    Column('_id', String(255), nullable=False),
    Column('formatted_name', Text),
    Column('location_name', String(255)),
    Column('search_name', String(255)),
    Column('region', String(255)),
    Column('country', String(255)),
    Column('name', String(255)),
    Column('city', String(255)),
    Column('approximate_latitude', Double(53)),
    Column('approximate_longitude', Double(53)),
    UniqueConstraint('_id', name='airqo_sites_info__id_key')
)


class ApiTokens(Base):
    __tablename__ = 'api_tokens'
    __table_args__ = (
        PrimaryKeyConstraint('service', name='api_tokens_pkey'),
    )

    service: Mapped[str] = mapped_column(String(50), primary_key=True)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False, server_default=text('now()'))


class AqiCategories(Base):
    __tablename__ = 'aqi_categories'
    __table_args__ = (
        PrimaryKeyConstraint('aqi_category', name='aqi_categories_pkey'),
    )

    aqi_color: Mapped[str] = mapped_column(Text, nullable=False)
    aqi_category: Mapped[str] = mapped_column(Text, primary_key=True)
    aqi_color_name: Mapped[str] = mapped_column(Text, nullable=False)

    airqo_devices_measurements: Mapped[list['AirqoDevicesMeasurements']] = relationship('AirqoDevicesMeasurements', back_populates='aqi_categories')
    airqo_sites_measurements: Mapped[list['AirqoSitesMeasurements']] = relationship('AirqoSitesMeasurements', back_populates='aqi_categories')
    device_data: Mapped[list['DeviceData']] = relationship('DeviceData', back_populates='aqi_categories')


class CoursesCompleted(Base):
    __tablename__ = 'courses_completed'
    __table_args__ = (
        PrimaryKeyConstraint('_id', name='courses_completed_pkey'),
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_email: Mapped[Optional[str]] = mapped_column(String(255))
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    course_title: Mapped[Optional[str]] = mapped_column(Text)
    number_of_times: Mapped[Optional[int]] = mapped_column(Integer)
    finished_date: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text("timezone('UTC'::text, CURRENT_TIMESTAMP)"))


class DevicesInfo(Base):
    __tablename__ = 'devices_info'
    __table_args__ = (
        PrimaryKeyConstraint('device_name', name='devices_info_pkey'),
    )

    device_name: Mapped[str] = mapped_column(String(255), primary_key=True)
    device_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[float] = mapped_column(Double(53), nullable=False)
    longitude: Mapped[float] = mapped_column(Double(53), nullable=False)
    city: Mapped[str] = mapped_column(String(255), nullable=False)

    device_data: Mapped[list['DeviceData']] = relationship('DeviceData', back_populates='devices_info')


class Hubs(Base):
    __tablename__ = 'hubs'
    __table_args__ = (
        PrimaryKeyConstraint('_id', name='hubs_pkey'),
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cct_status: Mapped[Optional[str]] = mapped_column(String(255))
    hub_city: Mapped[Optional[str]] = mapped_column(String(255))
    hub_address: Mapped[Optional[str]] = mapped_column(String(255))
    hub_name: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_first_name: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_last_name: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_email_address: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_user_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_author_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_created: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_modified: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    hub_image: Mapped[Optional[str]] = mapped_column(String(255))
    located_at: Mapped[Optional[str]] = mapped_column(String(255))
    hosting_organisation_url: Mapped[Optional[str]] = mapped_column(String(255))
    cct_slug: Mapped[Optional[str]] = mapped_column(String(255))


t_information_hub = Table(
    'information_hub', Base.metadata,
    Column('id', Text),
    Column('user', Text),
    Column('device', Text),
    Column('text', Text),
    Column('photos', Text),
    Column('videos', Text),
    Column('audio', Text),
    Column('category', Text),
    Column('latitude', Text),
    Column('longitude', Text),
    Column('created_at', Text),
    Column('risk_obstructions', Text),
    Column('risk_injury', Text),
    Column('risk_safety_security', Text),
    Column('risk_restricted_access', Text),
    Column('risk_noise', Text),
    Column('risk_dust', Text),
    Column('risk_traffic', Text),
    Column('risk_burning', Text),
    Column('risk_smell', Text),
    Column('risk_other', Text),
    Column('benefit_lighting', Text),
    Column('benefit_barrier_car_dedicated_path', Text),
    Column('benefit_inclusive', Text),
    Column('benefit_trees', Text),
    Column('benefit_nice_view', Text),
    Column('benefit_blue_space', Text),
    Column('benefit_other', Text),
    Column('bad_air_quality', Text),
    Column('bad_walkability', Text),
    Column('bad_heat', Text),
    Column('bad_aesthetics', Text),
    Column('bad_green_space', Text),
    Column('bad_other', Text),
    Column('good_air_quality', Text),
    Column('good_walkability', Text),
    Column('good_heat', Text),
    Column('good_aesthetics', Text),
    Column('good_green_space', Text),
    Column('good_other', Text),
    Column('bool_not_applicable', Text),
    Column('bool_start_run', Text),
    Column('bool_end_run', Text),
    Column('bool_good', Text),
    Column('bool_bad', Text),
    Column('city', Text)
)


class LessonsCompleted(Base):
    __tablename__ = 'lessons_completed'
    __table_args__ = (
        PrimaryKeyConstraint('_id', name='lessons_completed_pkey'),
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_email: Mapped[Optional[str]] = mapped_column(String(255))
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    lesson_title: Mapped[Optional[str]] = mapped_column(Text)
    course_title: Mapped[Optional[str]] = mapped_column(Text)
    number_of_times: Mapped[Optional[int]] = mapped_column(Integer)
    finished_date: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text("timezone('UTC'::text, CURRENT_TIMESTAMP)"))


class OpenaqCountries(Base):
    __tablename__ = 'openaq_countries'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_countries_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(4), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    openaq_locations: Mapped[list['OpenaqLocations']] = relationship('OpenaqLocations', back_populates='country')


class OpenaqDevicesLocations(Base):
    __tablename__ = 'openaq_devices_locations'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_devices_locations_pkey'),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    location: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str] = mapped_column(String(3), nullable=False)
    latitude: Mapped[decimal.Decimal] = mapped_column(Numeric, nullable=False)
    longitude: Mapped[decimal.Decimal] = mapped_column(Numeric, nullable=False)
    city: Mapped[Optional[str]] = mapped_column(String(100))

    openaq_devices_measurements: Mapped[list['OpenaqDevicesMeasurements']] = relationship('OpenaqDevicesMeasurements', back_populates='location')


class OpenaqLicenses(Base):
    __tablename__ = 'openaq_licenses'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_licenses_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    attribution_name: Mapped[Optional[str]] = mapped_column(Text)
    attribution_url: Mapped[Optional[str]] = mapped_column(Text)
    datefrom: Mapped[Optional[datetime.date]] = mapped_column(Date)
    dateto: Mapped[Optional[datetime.date]] = mapped_column(Date)

    openaq_locations: Mapped[list['OpenaqLocations']] = relationship('OpenaqLocations', back_populates='license')


class OpenaqManufacturers(Base):
    __tablename__ = 'openaq_manufacturers'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_manufacturers_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)

    openaq_instruments: Mapped[list['OpenaqInstruments']] = relationship('OpenaqInstruments', back_populates='manufacturer')


class OpenaqOwners(Base):
    __tablename__ = 'openaq_owners'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_owners_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)

    openaq_locations: Mapped[list['OpenaqLocations']] = relationship('OpenaqLocations', back_populates='owner')


class OpenaqParameters(Base):
    __tablename__ = 'openaq_parameters'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_parameters_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    units: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)

    openaq_sensors: Mapped[list['OpenaqSensors']] = relationship('OpenaqSensors', back_populates='parameter')


class OpenaqProviders(Base):
    __tablename__ = 'openaq_providers'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='openaq_providers_pkey'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)

    openaq_locations: Mapped[list['OpenaqLocations']] = relationship('OpenaqLocations', back_populates='provider')


class QuizzesCompleted(Base):
    __tablename__ = 'quizzes_completed'
    __table_args__ = (
        PrimaryKeyConstraint('_id', name='quizzes_completed_pkey'),
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_email: Mapped[Optional[str]] = mapped_column(String(255))
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    quiz_title: Mapped[Optional[str]] = mapped_column(Text)
    number_of_times: Mapped[Optional[int]] = mapped_column(Integer)
    finished_date: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text("timezone('UTC'::text, CURRENT_TIMESTAMP)"))


class RunBookings(Base):
    __tablename__ = 'run_bookings'
    __table_args__ = (
        PrimaryKeyConstraint('_id', name='run_bookings_pkey'),
        UniqueConstraint('runner_user_id', 'run_post_id', name='unique_booking_combination')
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cct_status: Mapped[Optional[str]] = mapped_column(String(255))
    run_name: Mapped[Optional[str]] = mapped_column(String(255))
    runner_first_name: Mapped[Optional[str]] = mapped_column(String(255))
    runner_last_name: Mapped[Optional[str]] = mapped_column(String(255))
    runner_photo: Mapped[Optional[str]] = mapped_column(String(255))
    email_address: Mapped[Optional[str]] = mapped_column(String(255))
    whatsapp_number: Mapped[Optional[str]] = mapped_column(String(255))
    runner_user_id: Mapped[Optional[int]] = mapped_column(Integer)
    run_post_id: Mapped[Optional[int]] = mapped_column(Integer)
    run_leader_user_id: Mapped[Optional[int]] = mapped_column(Integer)
    run_leader_email_address: Mapped[Optional[str]] = mapped_column(String(255))
    run_url: Mapped[Optional[str]] = mapped_column(String(255))
    cct_author_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_created: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_modified: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    runner_shirt_size: Mapped[Optional[str]] = mapped_column(String(10))
    cct_slug: Mapped[Optional[str]] = mapped_column(String(255))


class Runs(Base):
    __tablename__ = 'runs'
    __table_args__ = (
        PrimaryKeyConstraint('_id', name='runs_pkey'),
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cct_status: Mapped[Optional[str]] = mapped_column(String(255))
    cct_author_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_created: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_modified: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    run_name: Mapped[Optional[str]] = mapped_column(Text)
    run_distance: Mapped[Optional[float]] = mapped_column(Double(53))
    city: Mapped[Optional[str]] = mapped_column(String(255))
    starting_location: Mapped[Optional[str]] = mapped_column(Text)
    date: Mapped[Optional[datetime.date]] = mapped_column(Date)
    starting_time: Mapped[Optional[datetime.time]] = mapped_column(Time)
    run_description: Mapped[Optional[str]] = mapped_column(Text)
    run_image: Mapped[Optional[str]] = mapped_column(Text)
    organiser_email_address: Mapped[Optional[str]] = mapped_column(String(255))
    whatsapp_group_chat_link: Mapped[Optional[str]] = mapped_column(Text)
    starting_address: Mapped[Optional[str]] = mapped_column(Text)
    route: Mapped[Optional[str]] = mapped_column(Text)
    cct_single_post_id: Mapped[Optional[int]] = mapped_column(Integer)
    country: Mapped[Optional[str]] = mapped_column(String(255))
    end_address: Mapped[Optional[str]] = mapped_column(Text)
    hub_id: Mapped[Optional[str]] = mapped_column(Text)
    run_app_info: Mapped[Optional[str]] = mapped_column(Text)
    cct_slug: Mapped[Optional[str]] = mapped_column(Text)


class SocialMediaMetrics(Base):
    __tablename__ = 'social_media_metrics'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='social_media_metrics_pkey'),
        UniqueConstraint('year', 'month', name='unique_year_month')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    total_posts: Mapped[int] = mapped_column(Integer, nullable=False)
    total_followers: Mapped[int] = mapped_column(Integer, nullable=False)
    unique_impressions: Mapped[int] = mapped_column(Integer, nullable=False)
    total_impressions: Mapped[int] = mapped_column(Integer, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, nullable=False)
    engagement_rate: Mapped[float] = mapped_column(Double(53), nullable=False)
    average_unique_impressions_per_post: Mapped[float] = mapped_column(Double(53), nullable=False)
    average_total_impressions_per_post: Mapped[float] = mapped_column(Double(53), nullable=False)
    average_shares_per_post: Mapped[float] = mapped_column(Double(53), nullable=False)
    average_clicks_per_post: Mapped[float] = mapped_column(Double(53), nullable=False)
    average_likes_per_post: Mapped[float] = mapped_column(Double(53), nullable=False)
    average_comments_per_post: Mapped[float] = mapped_column(Double(53), nullable=False)
    followers_by_geo_country: Mapped[dict] = mapped_column(JSON, nullable=False)
    social_media_platform: Mapped[str] = mapped_column(Text, nullable=False)


t_spotteron = Table(
    'spotteron', Base.metadata,
    Column('id', Text),
    Column('root_id', Text),
    Column('state', Text),
    Column('featured', Text),
    Column('checked', Text),
    Column('validation_score', Text),
    Column('flag_count', Text),
    Column('latitude', Text),
    Column('longitude', Text),
    Column('created_at', Text),
    Column('modified_at', Text),
    Column('user_id', Text),
    Column('user_role', Text),
    Column('category', Text),
    Column('map_location_correct', Text),
    Column('observation_type_on_the_move', Text),
    Column('extreme_weather_event', Text),
    Column('other_extreme_weather_event', Text),
    Column('imagegallery', Text),
    Column('image_on_the_move', Text),
    Column('image', Text),
    Column('positive_features_spot', Text),
    Column('other_positive_feature', Text),
    Column('positive_aspects_of_feature', Text),
    Column('positive_feature_aspect_description_text', Text),
    Column('positive_feature_aspect_description_audio', Text),
    Column('negative_features_spot', Text),
    Column('negative_aspects_feature', Text),
    Column('negative_aspects_feature_description_text', Text),
    Column('negative_aspects_feature_description_audio', Text),
    Column('positive_feelings', Text),
    Column('happy_rate', Text),
    Column('energetic_rate', Text),
    Column('active_rate', Text),
    Column('healthy_rate', Text),
    Column('negative_feelings', Text),
    Column('anxious_rate', Text),
    Column('frustrated_rate', Text),
    Column('unsafe_rate', Text),
    Column('tired_rate', Text),
    Column('interfered_with_sleeping_last_week', Text),
    Column('reason_not_relevant_sleep', Text),
    Column('days_missed_sleep', Text),
    Column('other_reason_sleep', Text),
    Column('interfered_with_housework_last_week', Text),
    Column('reason_not_relevant_housework', Text),
    Column('days_missed_housework', Text),
    Column('other_reason_housework', Text),
    Column('interfered_with_daily_travel', Text),
    Column('reason_not_relevant_daily_travel', Text),
    Column('days_missed_daily_travel', Text),
    Column('other_reason_daily_travel', Text),
    Column('interfered_with_work_school', Text),
    Column('reason_not_relevant_work_school', Text),
    Column('days_missed_work_school', Text),
    Column('other_reason_work_school', Text),
    Column('interefered_with_social_leisure', Text),
    Column('reason_not_relevant_social_leisure', Text),
    Column('days_missed_social_leisure', Text),
    Column('other_reason_social_leisure', Text),
    Column('interfered_with_exercise', Text),
    Column('reason_not_relevant_exercise', Text),
    Column('days_missed_exercise', Text),
    Column('other_reason_exercise', Text),
    Column('number_of_people_household', Text),
    Column('days_missed_household_work_school', Text),
    Column('additional_questions', Text),
    Column('healthcare_last_month', Text),
    Column('hospital_last_month', Text),
    Column('household_healthcare_last_month', Text),
    Column('household_hospital_last_month', Text),
    Column('actions_to_minimise_impact', Text),
    Column('water_quality_is_distrupted', Text),
    Column('other_actions_to_minimise_impact', Text),
    Column('description_how_this_event_affected_quality_of_lif', Text),
    Column('activities_change_last_24_hours', Text),
    Column('change_walking_cycling', Text),
    Column('change_meeting_friends_family', Text),
    Column('change_helping_caring_for_someone', Text),
    Column('change_recreational_exercise', Text),
    Column('change_sleeping', Text),
    Column('change_working_outdoors', Text),
    Column('time_spent_cycling_to_school_work', Text),
    Column('time_spent_working_outdoors', Text),
    Column('time_spent_recreational_exercise', Text),
    Column('quality_of_sleep_last_night', Text),
    Column('believe_in_healthier_more_resilient_city', Text),
    Column('suggestion_to_make_city_more_healthier_sustainable', Text),
    Column('observation_is_part_of_a_project', Text),
    Column('description', Text),
    Column('spotted_at', Text),
    Column('media_2312_0', Text),
    Column('media_2312_1', Text),
    Column('media_2312_2', Text),
    Column('media_2312_3', Text),
    Column('media_2312_4', Text),
    Column('media_2312_5', Text),
    Column('media_2313_0', Text),
    Column('media_2313_1', Text),
    Column('media_2313_2', Text),
    Column('media_2313_3', Text),
    Column('media_2313_4', Text),
    Column('media_2313_5', Text),
    Column('media_2306_0', Text),
    Column('media_2309_0', Text),
    Column('city', Text)
)


t_spotteron_api = Table(
    'spotteron_api', Base.metadata,
    Column('root_id', Integer),
    Column('topic_id', Integer),
    Column('extreme_weather_event', String(255)),
    Column('other_extreme_weather_event', String(255)),
    Column('positive_feelings', String(255)),
    Column('happy_rate', Integer),
    Column('energetic_rate', Integer),
    Column('active_rate', Integer),
    Column('healthy_rate', Integer),
    Column('negative_feelings', String(255)),
    Column('anxious_rate', Integer),
    Column('frustrated_rate', Integer),
    Column('unsafe_rate', Integer),
    Column('tired_rate', Integer),
    Column('interfered_with_sleeping_last_week', Integer),
    Column('interfered_with_housework_last_week', Integer),
    Column('reason_not_relevant_sleep', String(255)),
    Column('days_missed_sleep', Integer),
    Column('reason_not_relevant_housework', String(255)),
    Column('days_missed_housework', Integer),
    Column('interfered_with_daily_travel', Integer),
    Column('reason_not_relevant_daily_travel', String(255)),
    Column('interfered_with_work_school', Integer),
    Column('reason_not_relevant_work_school', String(255)),
    Column('days_missed_household_work_school', Integer),
    Column('interefered_with_social_leisure', Integer),
    Column('reason_not_relevant_social_leisure', String(255)),
    Column('days_missed_social_leisure', Integer),
    Column('interfered_with_exercise', Integer),
    Column('reason_not_relevant_exercise', String(255)),
    Column('days_missed_exercise', Integer),
    Column('number_of_people_household', Integer),
    Column('additional_questions', String(255)),
    Column('healthcare_last_month', Integer),
    Column('hospital_last_month', Integer),
    Column('household_healthcare_last_month', Integer),
    Column('household_hospital_last_month', Integer),
    Column('actions_to_minimise_impact', String(255)),
    Column('water_quality_is_distrupted', Integer),
    Column('other_actions_to_minimise_impact', String(255)),
    Column('description_how_this_event_affected_quality_of_life', Text),
    Column('activities_change_last_24_hours', String(255)),
    Column('change_walking_cycling', Integer),
    Column('change_meeting_friends_family', Integer),
    Column('change_helping_caring_for_someone', Integer),
    Column('change_recreational_exercise', Integer),
    Column('change_sleeping', Integer),
    Column('change_working_outdoors', Integer),
    Column('time_spent_cycling_to_school_work', Integer),
    Column('time_spent_working_outdoors', Integer),
    Column('time_spent_recreational_exercise', Integer),
    Column('quality_of_sleep_last_night', String(255)),
    Column('believe_in_healthier_more_resilient_city', Integer),
    Column('observation_is_part_of_a_project', Integer),
    Column('suggestion_to_make_city_more_healthier_sustainable', Text),
    Column('observation_type_on_the_move', String(255)),
    Column('positive_features_spot', Text),
    Column('other_positive_feature', String(255)),
    Column('positive_aspects_of_feature', Text),
    Column('positive_feature_aspect_description_text', Text),
    Column('positive_feature_aspect_description_audio', String(255)),
    Column('negative_features_spot', Text),
    Column('negative_aspects_feature', Text),
    Column('negative_aspects_feature_description_audio', String(255)),
    Column('negative_aspects_feature_description_text', Text),
    Column('days_missed_daily_travel', Integer),
    Column('imagegallery', String(255)),
    Column('image_on_the_move', String(255)),
    Column('other_reason_sleep', String(255)),
    Column('days_missed_work_school', Integer),
    Column('other_reason_housework', String(255)),
    Column('other_reason_daily_travel', String(255)),
    Column('other_reason_work_school', String(255)),
    Column('other_reason_social_leisure', String(255)),
    Column('other_reason_exercise', String(255)),
    Column('map_location_correct', Integer),
    Column('topic_role', String(255)),
    Column('category', Integer),
    Column('description', Text),
    Column('image', String(255)),
    Column('latitude', Numeric(10, 6)),
    Column('longitude', Numeric(10, 6)),
    Column('geo_hash', String(255)),
    Column('event_id', Integer),
    Column('like_count', Integer),
    Column('like_state', Integer),
    Column('comment_count', Integer),
    Column('flag_count', Integer),
    Column('flag_state', Integer),
    Column('check_sum', Integer),
    Column('check_state', Integer),
    Column('blocking_state', Integer),
    Column('is_featured', Integer),
    Column('is_checked', Integer),
    Column('privacy_type', Integer),
    Column('state', Integer),
    Column('spotted_at', DateTime),
    Column('spotted_by', Integer),
    Column('spotted_by_type', Integer),
    Column('spotted_by_name', String(255)),
    Column('spotted_by_image', String(255)),
    Column('spotted_by_topic_role', String(255)),
    Column('spotted_by_blocking_state', Integer),
    Column('created_at', DateTime),
    Column('created_by', Integer),
    Column('modified_at', DateTime),
    Column('modified_by', Integer),
    Column('cluster', String(255)),
    Column('quantity', Integer),
    Column('city', String(255)),
    Column('images_path', ARRAY(Text())),
    Column('audios_path', ARRAY(Text()))
)


class Tokens(Base):
    __tablename__ = 'tokens'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='tokens_pkey'),
        UniqueConstraint('token', name='tokens_token_key')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(Text, nullable=False)


class UserProfiles(Base):
    __tablename__ = 'user_profiles'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='user_profiles_pkey'),
        UniqueConstraint('email', name='user_profiles_email_key'),
        Index('user_profiles_email_idx', 'email', unique=True)
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    whatsapp_number: Mapped[str] = mapped_column(String(20), nullable=False)
    short_bio: Mapped[str] = mapped_column(Text, nullable=False)
    age_range: Mapped[str] = mapped_column(String(50), nullable=False)
    user_location_country: Mapped[str] = mapped_column(String(100), nullable=False)
    chosen_cityzens_hub: Mapped[str] = mapped_column(String(100), nullable=False)
    sex: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'::text"))
    work_sector: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unspecified'::text"))
    user_location_city: Mapped[Optional[str]] = mapped_column(String(100))
    profile_photo: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text('CURRENT_TIMESTAMP'))
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text('CURRENT_TIMESTAMP'))
    if_work_selected_other: Mapped[Optional[str]] = mapped_column(Text)


class UserRoles(Base):
    __tablename__ = 'user_roles'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='user_roles_pkey'),
        UniqueConstraint('email', name='user_roles_email_key')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text("timezone('UTC'::text, CURRENT_TIMESTAMP)"))
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text("timezone('UTC'::text, CURRENT_TIMESTAMP)"))


class UserSubscriptions(Base):
    __tablename__ = 'user_subscriptions'
    __table_args__ = (
        PrimaryKeyConstraint('id', name='user_subscriptions_pkey'),
        UniqueConstraint('email', name='user_subscriptions_email_key')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text('CURRENT_TIMESTAMP'))
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True), server_default=text('CURRENT_TIMESTAMP'))


class AircastSessions(Base):
    __tablename__ = 'aircast_sessions'
    __table_args__ = (
        ForeignKeyConstraint(['sensor_package_name'], ['aircast_devices.sensor_package_name'], name='aircast_sessions_sensor_package_name_fkey'),
        PrimaryKeyConstraint('id', name='aircast_sessions_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[Optional[str]] = mapped_column(String(255))
    start_time_local: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    end_time_local: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    contribute: Mapped[Optional[bool]] = mapped_column(Boolean)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    last_measurement_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    latitude: Mapped[Optional[float]] = mapped_column(REAL)
    longitude: Mapped[Optional[float]] = mapped_column(REAL)
    city: Mapped[Optional[str]] = mapped_column(String(255))
    type: Mapped[Optional[str]] = mapped_column(String(255))
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    url_token: Mapped[Optional[str]] = mapped_column(String(255))
    user_id: Mapped[Optional[int]] = mapped_column(Integer)
    uuid: Mapped[Optional[str]] = mapped_column(String(255))
    measurements_count: Mapped[Optional[int]] = mapped_column(Integer)
    max_latitude: Mapped[Optional[float]] = mapped_column(REAL)
    max_longitude: Mapped[Optional[float]] = mapped_column(REAL)
    min_latitude: Mapped[Optional[float]] = mapped_column(REAL)
    min_longitude: Mapped[Optional[float]] = mapped_column(REAL)
    sensor_name: Mapped[Optional[str]] = mapped_column(String(255))
    sensor_package_name: Mapped[Optional[str]] = mapped_column(String(255))
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    start_latitude: Mapped[Optional[float]] = mapped_column(REAL)
    start_longitude: Mapped[Optional[float]] = mapped_column(REAL)
    pm2_5_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    pm10_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    pm1_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    rh_average_value: Mapped[Optional[float]] = mapped_column(REAL)
    f_average_value: Mapped[Optional[float]] = mapped_column(REAL)

    aircast_devices: Mapped[Optional['AircastDevices']] = relationship('AircastDevices', back_populates='aircast_sessions')
    aircast_measurement_metadata_humidity: Mapped[list['AircastMeasurementMetadataHumidity']] = relationship('AircastMeasurementMetadataHumidity', back_populates='session')
    aircast_measurement_metadata_pm1: Mapped[list['AircastMeasurementMetadataPm1']] = relationship('AircastMeasurementMetadataPm1', back_populates='session')
    aircast_measurement_metadata_pm10: Mapped[list['AircastMeasurementMetadataPm10']] = relationship('AircastMeasurementMetadataPm10', back_populates='session')
    aircast_measurement_metadata_pm2_5: Mapped[list['AircastMeasurementMetadataPm25']] = relationship('AircastMeasurementMetadataPm25', back_populates='session')
    aircast_measurement_metadata_temperature: Mapped[list['AircastMeasurementMetadataTemperature']] = relationship('AircastMeasurementMetadataTemperature', back_populates='session')
    aircast_session_measurements: Mapped[list['AircastSessionMeasurements']] = relationship('AircastSessionMeasurements', back_populates='session')


class AirqoDevicesMeasurements(Base):
    __tablename__ = 'airqo_devices_measurements'
    __table_args__ = (
        ForeignKeyConstraint(['aqi_category'], ['aqi_categories.aqi_category'], name='airqo_devices_measurements_aqi_category_fkey'),
        ForeignKeyConstraint(['device_name'], ['airqo_devices_info.device_name'], name='airqo_devices_measurements_device_name_fkey'),
        PrimaryKeyConstraint('_id', name='airqo_devices_measurements_pkey')
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_name: Mapped[str] = mapped_column(Text, nullable=False)
    aqi_category: Mapped[str] = mapped_column(Text, nullable=False)
    time_diff_hours: Mapped[float] = mapped_column(Double(53), nullable=False)
    start_date: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    end_date: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    pm2_5_value: Mapped[float] = mapped_column(Double(53), nullable=False)
    pm10_value: Mapped[float] = mapped_column(Double(53), nullable=False)

    aqi_categories: Mapped['AqiCategories'] = relationship('AqiCategories', back_populates='airqo_devices_measurements')
    airqo_devices_info: Mapped['AirqoDevicesInfo'] = relationship('AirqoDevicesInfo', back_populates='airqo_devices_measurements')


class AirqoSitesMeasurements(Base):
    __tablename__ = 'airqo_sites_measurements'
    __table_args__ = (
        ForeignKeyConstraint(['aqi_category'], ['aqi_categories.aqi_category'], name='airqo_sites_measurements_aqi_category_fkey'),
        ForeignKeyConstraint(['site_id'], ['airqo_sites_info._id'], name='airqo_sites_measurements_site_id_fkey'),
        PrimaryKeyConstraint('_id', name='airqo_sites_measurements_pkey')
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_id: Mapped[str] = mapped_column(Text, nullable=False)
    aqi_category: Mapped[str] = mapped_column(Text, nullable=False)
    time_diff_hours: Mapped[float] = mapped_column(Double(53), nullable=False)
    start_date: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    end_date: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    pm2_5_value: Mapped[float] = mapped_column(Double(53), nullable=False)
    pm10_value: Mapped[float] = mapped_column(Double(53), nullable=False)

    aqi_categories: Mapped['AqiCategories'] = relationship('AqiCategories', back_populates='airqo_sites_measurements')


class DeviceData(Base):
    __tablename__ = 'device_data'
    __table_args__ = (
        ForeignKeyConstraint(['aqi_category'], ['aqi_categories.aqi_category'], name='device_data_aqi_category_fkey'),
        ForeignKeyConstraint(['device_name'], ['devices_info.device_name'], name='device_data_device_name_fkey'),
        PrimaryKeyConstraint('_id', name='device_data_pkey')
    )

    _id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_name: Mapped[str] = mapped_column(Text, nullable=False)
    aqi_category: Mapped[str] = mapped_column(Text, nullable=False)
    time_diff_hours: Mapped[float] = mapped_column(Double(53), nullable=False)
    start_date: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    end_date: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    pm2_5_value: Mapped[float] = mapped_column(Double(53), nullable=False)
    pm10_value: Mapped[float] = mapped_column(Double(53), nullable=False)

    aqi_categories: Mapped['AqiCategories'] = relationship('AqiCategories', back_populates='device_data')
    devices_info: Mapped['DevicesInfo'] = relationship('DevicesInfo', back_populates='device_data')


class OpenaqDevicesMeasurements(Base):
    __tablename__ = 'openaq_devices_measurements'
    __table_args__ = (
        ForeignKeyConstraint(['location_id'], ['openaq_devices_locations.id'], ondelete='CASCADE', name='openaq_devices_measurements_location_id_fkey'),
        PrimaryKeyConstraint('id', name='openaq_devices_measurements_pkey'),
        UniqueConstraint('location_id', 'parameter', 'last_updated', name='unique_measurement')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parameter: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[decimal.Decimal] = mapped_column(Numeric, nullable=False)
    last_updated: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    location_id: Mapped[Optional[int]] = mapped_column(Integer)

    location: Mapped[Optional['OpenaqDevicesLocations']] = relationship('OpenaqDevicesLocations', back_populates='openaq_devices_measurements')


class OpenaqInstruments(Base):
    __tablename__ = 'openaq_instruments'
    __table_args__ = (
        ForeignKeyConstraint(['manufacturer_id'], ['openaq_manufacturers.id'], name='openaq_instruments_manufacturer_id_fkey'),
        PrimaryKeyConstraint('id', name='openaq_instruments_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    is_monitor: Mapped[Optional[bool]] = mapped_column(Boolean)
    manufacturer_id: Mapped[Optional[int]] = mapped_column(Integer)

    manufacturer: Mapped[Optional['OpenaqManufacturers']] = relationship('OpenaqManufacturers', back_populates='openaq_instruments')
    openaq_locations: Mapped[list['OpenaqLocations']] = relationship('OpenaqLocations', back_populates='instrument')


class AircastMeasurementMetadataHumidity(Base):
    __tablename__ = 'aircast_measurement_metadata_humidity'
    __table_args__ = (
        ForeignKeyConstraint(['session_id'], ['aircast_sessions.id'], name='aircast_measurement_metadata_humidity_session_id_fkey'),
        PrimaryKeyConstraint('id', name='aircast_measurement_metadata_humidity_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    stream_id: Mapped[Optional[int]] = mapped_column(Integer)
    measurement_short_type: Mapped[Optional[str]] = mapped_column(String(255))
    measurement_type: Mapped[Optional[str]] = mapped_column(String(255))
    threshold_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_low: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_medium: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_low: Mapped[Optional[float]] = mapped_column(REAL)
    unit_name: Mapped[Optional[str]] = mapped_column(String(255))
    unit_symbol: Mapped[Optional[str]] = mapped_column(String(10))

    session: Mapped[Optional['AircastSessions']] = relationship('AircastSessions', back_populates='aircast_measurement_metadata_humidity')


class AircastMeasurementMetadataPm1(Base):
    __tablename__ = 'aircast_measurement_metadata_pm1'
    __table_args__ = (
        ForeignKeyConstraint(['session_id'], ['aircast_sessions.id'], name='aircast_measurement_metadata_pm1_session_id_fkey'),
        PrimaryKeyConstraint('id', name='aircast_measurement_metadata_pm1_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    stream_id: Mapped[Optional[int]] = mapped_column(Integer)
    measurement_short_type: Mapped[Optional[str]] = mapped_column(String(255))
    measurement_type: Mapped[Optional[str]] = mapped_column(String(255))
    threshold_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_low: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_medium: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_low: Mapped[Optional[float]] = mapped_column(REAL)
    unit_name: Mapped[Optional[str]] = mapped_column(String(255))
    unit_symbol: Mapped[Optional[str]] = mapped_column(String(10))

    session: Mapped[Optional['AircastSessions']] = relationship('AircastSessions', back_populates='aircast_measurement_metadata_pm1')


class AircastMeasurementMetadataPm10(Base):
    __tablename__ = 'aircast_measurement_metadata_pm10'
    __table_args__ = (
        ForeignKeyConstraint(['session_id'], ['aircast_sessions.id'], name='aircast_measurement_metadata_pm10_session_id_fkey'),
        PrimaryKeyConstraint('id', name='aircast_measurement_metadata_pm10_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    stream_id: Mapped[Optional[int]] = mapped_column(Integer)
    measurement_short_type: Mapped[Optional[str]] = mapped_column(String(255))
    measurement_type: Mapped[Optional[str]] = mapped_column(String(255))
    threshold_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_low: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_medium: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_low: Mapped[Optional[float]] = mapped_column(REAL)
    unit_name: Mapped[Optional[str]] = mapped_column(String(255))
    unit_symbol: Mapped[Optional[str]] = mapped_column(String(10))

    session: Mapped[Optional['AircastSessions']] = relationship('AircastSessions', back_populates='aircast_measurement_metadata_pm10')


class AircastMeasurementMetadataPm25(Base):
    __tablename__ = 'aircast_measurement_metadata_pm2_5'
    __table_args__ = (
        ForeignKeyConstraint(['session_id'], ['aircast_sessions.id'], name='aircast_measurement_metadata_pm2_5_session_id_fkey'),
        PrimaryKeyConstraint('id', name='aircast_measurement_metadata_pm2_5_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    stream_id: Mapped[Optional[int]] = mapped_column(Integer)
    measurement_short_type: Mapped[Optional[str]] = mapped_column(String(255))
    measurement_type: Mapped[Optional[str]] = mapped_column(String(255))
    threshold_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_low: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_medium: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_low: Mapped[Optional[float]] = mapped_column(REAL)
    unit_name: Mapped[Optional[str]] = mapped_column(String(255))
    unit_symbol: Mapped[Optional[str]] = mapped_column(String(10))

    session: Mapped[Optional['AircastSessions']] = relationship('AircastSessions', back_populates='aircast_measurement_metadata_pm2_5')


class AircastMeasurementMetadataTemperature(Base):
    __tablename__ = 'aircast_measurement_metadata_temperature'
    __table_args__ = (
        ForeignKeyConstraint(['session_id'], ['aircast_sessions.id'], name='aircast_measurement_metadata_temperature_session_id_fkey'),
        PrimaryKeyConstraint('id', name='aircast_measurement_metadata_temperature_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer)
    stream_id: Mapped[Optional[int]] = mapped_column(Integer)
    measurement_short_type: Mapped[Optional[str]] = mapped_column(String(255))
    measurement_type: Mapped[Optional[str]] = mapped_column(String(255))
    threshold_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_low: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_medium: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_high: Mapped[Optional[float]] = mapped_column(REAL)
    threshold_very_low: Mapped[Optional[float]] = mapped_column(REAL)
    unit_name: Mapped[Optional[str]] = mapped_column(String(255))
    unit_symbol: Mapped[Optional[str]] = mapped_column(String(10))

    session: Mapped[Optional['AircastSessions']] = relationship('AircastSessions', back_populates='aircast_measurement_metadata_temperature')


class AircastSessionMeasurements(Base):
    __tablename__ = 'aircast_session_measurements'
    __table_args__ = (
        ForeignKeyConstraint(['session_id'], ['aircast_sessions.id'], name='aircast_session_measurements_session_id_fkey'),
        PrimaryKeyConstraint('session_id', 'time', name='aircast_session_measurements_pkey')
    )

    session_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    time: Mapped[datetime.datetime] = mapped_column(DateTime, primary_key=True)
    latitude: Mapped[Optional[float]] = mapped_column(REAL)
    longitude: Mapped[Optional[float]] = mapped_column(REAL)
    pm2_5: Mapped[Optional[float]] = mapped_column(REAL)
    pm10: Mapped[Optional[float]] = mapped_column(REAL)
    pm1: Mapped[Optional[float]] = mapped_column(REAL)
    rh: Mapped[Optional[float]] = mapped_column(REAL)
    f: Mapped[Optional[float]] = mapped_column(REAL)
    pm2_5_airquality: Mapped[Optional[str]] = mapped_column(String(255))

    session: Mapped['AircastSessions'] = relationship('AircastSessions', back_populates='aircast_session_measurements')


class OpenaqLocations(Base):
    __tablename__ = 'openaq_locations'
    __table_args__ = (
        ForeignKeyConstraint(['country_id'], ['openaq_countries.id'], name='openaq_locations_country_id_fkey'),
        ForeignKeyConstraint(['instrument_id'], ['openaq_instruments.id'], name='openaq_locations_instrument_id_fkey'),
        ForeignKeyConstraint(['license_id'], ['openaq_licenses.id'], name='openaq_locations_license_id_fkey'),
        ForeignKeyConstraint(['owner_id'], ['openaq_owners.id'], name='openaq_locations_owner_id_fkey'),
        ForeignKeyConstraint(['provider_id'], ['openaq_providers.id'], name='openaq_locations_provider_id_fkey'),
        PrimaryKeyConstraint('id', name='openaq_locations_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    locality: Mapped[str] = mapped_column(String(255), nullable=False)
    timezone: Mapped[Optional[str]] = mapped_column(String(255))
    country_id: Mapped[Optional[int]] = mapped_column(Integer)
    owner_id: Mapped[Optional[int]] = mapped_column(Integer)
    provider_id: Mapped[Optional[int]] = mapped_column(Integer)
    ismobile: Mapped[Optional[bool]] = mapped_column(Boolean)
    ismonitor: Mapped[Optional[bool]] = mapped_column(Boolean)
    instrument_id: Mapped[Optional[int]] = mapped_column(Integer)
    latitude: Mapped[Optional[decimal.Decimal]] = mapped_column(Numeric(10, 6))
    longitude: Mapped[Optional[decimal.Decimal]] = mapped_column(Numeric(10, 6))
    license_id: Mapped[Optional[int]] = mapped_column(Integer)

    country: Mapped[Optional['OpenaqCountries']] = relationship('OpenaqCountries', back_populates='openaq_locations')
    instrument: Mapped[Optional['OpenaqInstruments']] = relationship('OpenaqInstruments', back_populates='openaq_locations')
    license: Mapped[Optional['OpenaqLicenses']] = relationship('OpenaqLicenses', back_populates='openaq_locations')
    owner: Mapped[Optional['OpenaqOwners']] = relationship('OpenaqOwners', back_populates='openaq_locations')
    provider: Mapped[Optional['OpenaqProviders']] = relationship('OpenaqProviders', back_populates='openaq_locations')
    openaq_sensors: Mapped[list['OpenaqSensors']] = relationship('OpenaqSensors', back_populates='location')


class OpenaqSensors(Base):
    __tablename__ = 'openaq_sensors'
    __table_args__ = (
        ForeignKeyConstraint(['location_id'], ['openaq_locations.id'], name='openaq_sensors_location_id_fkey'),
        ForeignKeyConstraint(['parameter_id'], ['openaq_parameters.id'], name='openaq_sensors_parameter_id_fkey'),
        PrimaryKeyConstraint('id', name='openaq_sensors_pkey')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parameter_id: Mapped[Optional[int]] = mapped_column(Integer)
    location_id: Mapped[Optional[int]] = mapped_column(Integer)

    location: Mapped[Optional['OpenaqLocations']] = relationship('OpenaqLocations', back_populates='openaq_sensors')
    parameter: Mapped[Optional['OpenaqParameters']] = relationship('OpenaqParameters', back_populates='openaq_sensors')
    openaq_datavalues: Mapped[list['OpenaqDatavalues']] = relationship('OpenaqDatavalues', back_populates='sensor')


class OpenaqDatavalues(Base):
    __tablename__ = 'openaq_datavalues'
    __table_args__ = (
        ForeignKeyConstraint(['sensor_id'], ['openaq_sensors.id'], name='openaq_datavalues_sensor_id_fkey'),
        PrimaryKeyConstraint('id', name='openaq_datavalues_pkey'),
        UniqueConstraint('sensor_id', 'datetimefrom_utc', 'datetimeto_utc', name='unique_sensor_datetime')
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    value: Mapped[decimal.Decimal] = mapped_column(Numeric(15, 6), nullable=False)
    datetimefrom_utc: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    datetimeto_utc: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    sensor_id: Mapped[Optional[int]] = mapped_column(Integer)
    datetimefrom_local: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    datetimeto_local: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    period_label: Mapped[Optional[str]] = mapped_column(String(255))
    summary: Mapped[Optional[dict]] = mapped_column(JSONB)
    coverage: Mapped[Optional[dict]] = mapped_column(JSONB)
    period: Mapped[Optional[PeriodClasses]] = mapped_column(Enum(PeriodClasses, values_callable=lambda cls: [member.value for member in cls], name='period_classes'))

    sensor: Mapped[Optional['OpenaqSensors']] = relationship('OpenaqSensors', back_populates='openaq_datavalues')
