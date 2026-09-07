from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Configuration, read from the environment or a local .env file.

    supabase_url and supabase_service_key have no defaults on purpose —
    the app should fail loudly at startup rather than serve requests
    against a database that isn't there.
    """

    supabase_url: str
    supabase_service_key: str

    secret_key: str = "change-in-production"

    # Optional: without it, /anomalies/analyze is disabled but the rest
    # of the API works normally.
    groq_api_key: str = ""

    # Comma-separated allowlist, or "*" for any origin.
    cors_origins: str = "*"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
