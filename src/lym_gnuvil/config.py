from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables prefixed with GNUVIL_.

    A local `.env` file is also read (real environment variables win).
    See `.env.example` for the available keys.
    """

    model_config = SettingsConfigDict(env_prefix="GNUVIL_", env_file=".env", extra="ignore")

    # Relative paths resolve against the working directory:
    # ./data/gnuvil.db locally, /code/data/gnuvil.db in Docker (the volume).
    db_path: Path = Path("data/gnuvil.db")

    # Which Wikipedia to collect from: "ko" -> ko.wikipedia.org, "en" -> en.wikipedia.org
    wikipedia_language: str = Field(default="ko", pattern=r"^[a-z]{2,3}(-[a-z]+)?$")

    # How site operators can reach you: an email address or a URL (e.g. your
    # GitHub repo). Added to our User-Agent. Wikimedia allows 200 API requests
    # per minute with it, only 10 without. Optional, but recommended.
    contact: str | None = Field(default=None, max_length=200, pattern=r"^[^()\r\n;]+$")

    # Password for write endpoints. When unset, all writes are refused.
    admin_password: SecretStr | None = None

    @field_validator("contact", mode="before")
    @classmethod
    def _blank_contact_means_unset(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("admin_password", mode="before")
    @classmethod
    def _blank_password_means_unset(cls, value: object) -> object:
        # `GNUVIL_ADMIN_PASSWORD=` (left blank in .env) must not become an
        # empty password that anyone can "type".
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
