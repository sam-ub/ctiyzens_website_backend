"""
Central app settings, loaded from environment variables / .env.

Everything that varies between local, staging, and prod lives here — nothing
else in the codebase should call os.getenv() directly.
"""
from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # --- AI assistant ---
    LLM_API_KEY: str = ""
    PINECONE_API_KEY: str = ""
    PINECONE_INDEX: str = ""

    # --- Email ---
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    EMAIL_FROM: str = "noreply@urbanbetter.science"

    # --- CORS ---
    # Comma-separated list of allowed origins, e.g.
    # "https://your-app.vercel.app,https://your-app-git-main-you.vercel.app"
    CORS_ORIGINS: str = "https://cityzens-website.vercel.app,http://127.0.0.1:3000,http://localhost:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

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
        """Sync URL (psycopg2) — used by Alembic only."""
        user = quote_plus(self.POSTGRES_USER)
        password = quote_plus(self.POSTGRES_PASSWORD)
        return (
            f"postgresql+psycopg2://{user}:{password}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
