from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables or a local .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "RailConnect"
    secret_key: str = Field(min_length=32)  # required, no default on purpose
    algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=1)
    reset_token_expire_minutes: int = Field(default=15, ge=1)
    database_url: str = "sqlite:///./railconnect.db"
    bcrypt_rounds: int = Field(default=12, ge=4, le=15)
    cancellation_cutoff_hours: int = Field(default=2, ge=0)
    app_timezone: str = "Asia/Kolkata"  # local railway time for departures

    admin_name: str = "Railway Admin"
    admin_email: str | None = None
    admin_password: str | None = None

    @field_validator("secret_key")
    @classmethod
    def _reject_placeholder(cls, v: str) -> str:
        if "REPLACE_ME" in v:
            raise ValueError("SECRET_KEY is still the placeholder from .env.example")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
