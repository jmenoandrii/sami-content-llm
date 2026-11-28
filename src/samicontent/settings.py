"""Налаштування сервісу зі змінних оточення з префіксом SAMICONTENT_."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SAMICONTENT_", env_file=".env", extra="ignore")

    db_path: Path = Path("var/jobs.sqlite")
    backends_path: Path = Path("config/backends.yaml")
    style_examples_path: Path | None = None
    api_token: str | None = None
    catalog_dsn: str | None = None  # mysql://user:pass@host:port/db — лише читання
