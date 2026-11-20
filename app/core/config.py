"""
Central app settings, loaded from environment variables / .env.

Everything that varies between local, staging, and prod lives here — nothing
else in the codebase should call os.getenv() directly.
"""

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

# Public AWS RDS CA bundle, bundled with the project (not a secret — it's
# the same file `curl`'d from https://truststore.pki.rds.amazonaws.com).
# Ships inside the Docker image automatically since the Dockerfile COPYs
# the whole project directory.
CA_BUNDLE_PATH = Path(__file__).resolve().parent.parent.parent / "global-bundle.pem"

# Hosts treated as "a local Postgres on this machine" — anything else is
# assumed remote and gets TLS by default. See Settings.effective_sslmode.
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENVIRONMENT: str = "local"
    DEBUG: bool = True
    # Separate from DEBUG on purpose — dumps every SQL statement, which is
    # useful when actually debugging a query but too noisy to have on by
    # default just because DEBUG is on.
    SQL_ECHO: bool = False

    # --- Postgres ---
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    # RDS's pg_hba.conf is SSL-only, but asyncpg (unlike psycopg2) makes a
    # plain connection by default unless told otherwise. Leave this empty to
    # derive it from the host (see effective_sslmode) — only set it to force
    # a specific mode:
    #   disable     - plain local Postgres (127.0.0.1), no SSL involved
    #   verify-ca   - through the SSH tunnel: cert must be genuinely AWS-signed,
    #                 but hostname can't match since you're connecting to 127.0.0.1
    #   verify-full - direct to the real RDS hostname (EC2/prod inside the VPC):
    #                 full verification including hostname
    POSTGRES_SSLMODE: str = ""

    # --- Auth / JWT ---
    JWT_SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # --- Google OAuth ---
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""

    # --- AWS S3 ---
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_REGION: str = "us-east-1"
    S3_BUCKET_NAME: str = ""
    # Root object-key prefix for this deployment. For the current development
    # environment this is ``staging``; production can use its own isolated
    # prefix without changing application code.
    FOLDER: str = "staging"
    # Public CloudFront origin for the bucket, e.g. https://dxxxx.cloudfront.net.
    # When set, run images are served from it instead of short-lived S3 links.
    # The distribution must only expose public prefixes (hero/, <FOLDER>/runs/).
    MEDIA_CDN_URL: str = ""

    # Open air-quality networks for the data portal's Scoping view.
    OPENAQ_API: str = ""
    AIRQO_API: str = ""
    # Cities to load in the background at start-up, so the first visitor
    # does not wait (comma-separated hub keys, e.g. "lagos,addis-ababa").
    SCOPING_WARM_CITIES: str = "lagos"

    # --- AI assistant ---
    LLM_API_KEY: str = ""
    PINECONE_API_KEY: str = ""
    PINECONE_INDEX: str = ""
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.6-flash"

    # --- Email ---
    RESEND_API_KEY: str = ""
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    EMAIL_FROM: str = "noreply@urbanbetter.science"
    EMAIL_FROM_NAME: str = "Cityzens"
    # Absolute, publicly reachable image URL for the email header. Left empty,
    # the templates draw the wordmark in HTML instead — mail clients can't load
    # a localhost URL, and images are blocked by default in most of them.
    EMAIL_LOGO_URL: str = ""
    FRONTEND_URL: str = "https://cityzens.urbanbetter.science"
    WEBSOCKET_PUBLIC_URL: str = ""
    # Comma-separated extra inboxes for run-submitted emails (in addition to
    # that hub's coordinators). In-app notifications still go to supervisors
    # and admins; these addresses only receive email.
    SUPERVISOR_TO_RECEIVE_EMAIL: str = (
        "waziri@urbanbetter.science,coordinator@urbanbetter.science"
    )

    # --- AirCast sync (private sensor ingest) ---
    # The dashboard never calls this host. An admin pull is proxied from here
    # so the token stays on the server.
    AIRCAST_SYNC_URL: str = "http://10.0.14.28:8310/aircast/sync"
    AIRCAST_SYNC_TOKEN: str = ""

    # --- Spotteron (mobile app activity import) ---
    # Client secret used to mint a short-lived OAuth Bearer token.
    SPOTTERON_TOKEN: str = ""
    SPOTTERON_CLIENT_ID: str = "topic_67_api"

    # --- Pedestrian routing ---
    # OSRM-compatible endpoint used after extracting stops from a Google Maps
    # directions link. The default is a public OpenStreetMap walking router;
    # production can point this at a self-hosted OSRM instance.
    ROUTING_API_URL: str = (
        "https://routing.openstreetmap.de/routed-foot/route/v1/driving"
    )

    # --- Place search (data agent) ---
    # OpenStreetMap's public Nominatim: at most one request a second, and
    # results must be cached (the places table does that). Point this at a
    # self-hosted Nominatim if traffic ever outgrows the public one.
    NOMINATIM_URL: str = "https://nominatim.openstreetmap.org/search"

    # --- CORS ---
    # Comma-separated list of allowed origins, e.g.
    # "https://your-app.vercel.app,https://your-app-git-main-you.vercel.app"
    CORS_ORIGINS: str = "https://cityzens-website.vercel.app,http://127.0.0.1:3000,http://localhost:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [
            origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()
        ]

    @property
    def supervisor_to_receive_email_list(self) -> list[str]:
        return [
            email.strip()
            for email in self.SUPERVISOR_TO_RECEIVE_EMAIL.split(",")
            if email.strip()
        ]

    @property
    def effective_sslmode(self) -> str:
        """The SSL mode actually used to connect.

        Derived from the host unless POSTGRES_SSLMODE explicitly overrides it,
        so that forgetting to set the variable can never silently downgrade a
        production connection to plaintext — a remote host always gets TLS.

        The one case needing an explicit override is the SSH tunnel: the host
        is 127.0.0.1 (so this returns "disable") but RDS is on the other end
        and requires SSL, so set POSTGRES_SSLMODE=verify-ca for that.
        """
        if self.POSTGRES_SSLMODE:
            return self.POSTGRES_SSLMODE
        return "disable" if self.POSTGRES_HOST in LOCAL_HOSTS else "verify-full"

    @property
    def database_url(self) -> str:
        """Async URL (asyncpg) — used by the running app."""
        # user/password are URL-quoted since RDS-generated passwords routinely
        # contain '@', ':', '/', etc., which would otherwise be parsed as URL
        # delimiters instead of literal password characters.
        user = quote_plus(self.POSTGRES_USER)
        password = quote_plus(self.POSTGRES_PASSWORD)
        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def database_url_sync(self) -> str:
        """Sync URL (psycopg2) — used by Alembic only.

        Note: psycopg2 defaults to sslmode=prefer (tries SSL automatically),
        so this has worked even before POSTGRES_SSLMODE existed. Made
        explicit here anyway for consistency with database_url, where
        asyncpg's default (plain, no SSL) does NOT work against RDS.
        """
        user = quote_plus(self.POSTGRES_USER)
        password = quote_plus(self.POSTGRES_PASSWORD)
        url = (
            f"postgresql+psycopg2://{user}:{password}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )
        if self.effective_sslmode == "disable":
            return url
        return f"{url}?sslmode={self.effective_sslmode}&sslrootcert={quote_plus(str(CA_BUNDLE_PATH))}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
