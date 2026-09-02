"""
SQL that fills the new integer FK columns from leftover WordPress fields,
only where the referenced row exists. Safe to run more than once (it only
fills NULLs).

String matches are case-insensitive and trimmed. If more than one row
matches (duplicate emails, same city, same run name), the lowest id wins
so the result is deterministic.
"""
from sqlalchemy import text

# Run organiser: organiser_email_address -> user_profiles.email
ORGANISER_BACKFILL = text(
    """
    UPDATE runs r
    SET organiser_id = sub.id
    FROM (
        SELECT lower(btrim(email)) AS email_key, MIN(id) AS id
        FROM user_profiles
        WHERE email IS NOT NULL AND btrim(email) <> ''
        GROUP BY 1
    ) sub
    WHERE r.organiser_id IS NULL
      AND r.organiser_email_address IS NOT NULL
      AND btrim(r.organiser_email_address) <> ''
      AND lower(btrim(r.organiser_email_address)) = sub.email_key
    """
)

STATEMENTS = (
    # Hub coordinator: hub_coordinator_email_address -> user_profiles.email
    text(
        """
        UPDATE hubs h
        SET coordinator_id = sub.id
        FROM (
            SELECT lower(btrim(email)) AS email_key, MIN(id) AS id
            FROM user_profiles
            WHERE email IS NOT NULL AND btrim(email) <> ''
            GROUP BY 1
        ) sub
        WHERE h.coordinator_id IS NULL
          AND h.hub_coordinator_email_address IS NOT NULL
          AND btrim(h.hub_coordinator_email_address) <> ''
          AND lower(btrim(h.hub_coordinator_email_address)) = sub.email_key
        """
    ),
    # Run -> hub: runs.city -> hubs.hub_city
    text(
        """
        UPDATE runs r
        SET hub_ref_id = sub._id
        FROM (
            SELECT lower(btrim(hub_city)) AS city_key, MIN(_id) AS _id
            FROM hubs
            WHERE hub_city IS NOT NULL AND btrim(hub_city) <> ''
            GROUP BY 1
        ) sub
        WHERE r.hub_ref_id IS NULL
          AND r.city IS NOT NULL
          AND btrim(r.city) <> ''
          AND lower(btrim(r.city)) = sub.city_key
        """
    ),
    # Booking -> run: run_bookings.run_name -> runs.run_name
    text(
        """
        UPDATE run_bookings b
        SET run_id = sub._id
        FROM (
            SELECT lower(btrim(run_name)) AS name_key, MIN(_id) AS _id
            FROM runs
            WHERE run_name IS NOT NULL AND btrim(run_name) <> ''
            GROUP BY 1
        ) sub
        WHERE b.run_id IS NULL
          AND b.run_name IS NOT NULL
          AND btrim(b.run_name) <> ''
          AND lower(btrim(b.run_name)) = sub.name_key
        """
    ),
    # Booking -> runner: run_bookings.email_address -> user_profiles.email
    text(
        """
        UPDATE run_bookings b
        SET runner_id = sub.id
        FROM (
            SELECT lower(btrim(email)) AS email_key, MIN(id) AS id
            FROM user_profiles
            WHERE email IS NOT NULL AND btrim(email) <> ''
            GROUP BY 1
        ) sub
        WHERE b.runner_id IS NULL
          AND b.email_address IS NOT NULL
          AND btrim(b.email_address) <> ''
          AND lower(btrim(b.email_address)) = sub.email_key
        """
    ),
    # User -> hub: user_location_city -> hubs.hub_city
    text(
        """
        UPDATE user_profiles u
        SET hub_id = sub._id
        FROM (
            SELECT lower(btrim(hub_city)) AS city_key, MIN(_id) AS _id
            FROM hubs
            WHERE hub_city IS NOT NULL AND btrim(hub_city) <> ''
            GROUP BY 1
        ) sub
        WHERE u.hub_id IS NULL
          AND u.user_location_city IS NOT NULL
          AND btrim(u.user_location_city) <> ''
          AND lower(btrim(u.user_location_city)) = sub.city_key
        """
    ),
    # No city match (or blank city) -> "No Hub in my city" (hub_city text 'None')
    text(
        """
        UPDATE user_profiles u
        SET hub_id = fallback._id
        FROM (
            SELECT MIN(_id) AS _id
            FROM hubs
            WHERE lower(btrim(hub_city)) = 'none'
        ) fallback
        WHERE u.hub_id IS NULL
          AND fallback._id IS NOT NULL
        """
    ),
    ORGANISER_BACKFILL,
)

# Device -> hub: aircast_devices.city -> hubs.hub_city
DEVICE_HUB_BACKFILL = text(
    """
    UPDATE aircast_devices d
    SET hub_id = sub._id
    FROM (
        SELECT lower(btrim(hub_city)) AS city_key, MIN(_id) AS _id
        FROM hubs
        WHERE hub_city IS NOT NULL AND btrim(hub_city) <> ''
        GROUP BY 1
    ) sub
    WHERE d.hub_id IS NULL
      AND d.city IS NOT NULL
      AND btrim(d.city) <> ''
      AND lower(btrim(d.city)) = sub.city_key
    """
)

# Session -> run: session start date + city -> runs.date + runs.city
SESSION_RUN_BACKFILL = text(
    """
    UPDATE aircast_sessions s
    SET run_id = sub._id
    FROM (
        SELECT lower(btrim(city)) AS city_key, date AS run_date, MIN(_id) AS _id
        FROM runs
        WHERE date IS NOT NULL
          AND city IS NOT NULL
          AND btrim(city) <> ''
        GROUP BY 1, 2
    ) sub
    WHERE s.run_id IS NULL
      AND s.start_time_local IS NOT NULL
      AND s.city IS NOT NULL
      AND btrim(s.city) <> ''
      AND lower(btrim(s.city)) = sub.city_key
      AND (s.start_time_local)::date = sub.run_date
    """
)

AIRCAST_STATEMENTS = (
    DEVICE_HUB_BACKFILL,
    SESSION_RUN_BACKFILL,
)

# Observation -> run: spotted_at date + city -> runs.date + runs.city
SPOTTERON_RUN_BACKFILL = text(
    """
    UPDATE spotteron_api s
    SET run_id = sub._id
    FROM (
        SELECT lower(btrim(city)) AS city_key, date AS run_date, MIN(_id) AS _id
        FROM runs
        WHERE date IS NOT NULL
          AND city IS NOT NULL
          AND btrim(city) <> ''
        GROUP BY 1, 2
    ) sub
    WHERE s.run_id IS NULL
      AND s.spotted_at IS NOT NULL
      AND s.city IS NOT NULL
      AND btrim(s.city) <> ''
      AND lower(btrim(s.city)) = sub.city_key
      AND (s.spotted_at)::date = sub.run_date
    """
)

SPOTTERON_STATEMENTS = (SPOTTERON_RUN_BACKFILL,)
