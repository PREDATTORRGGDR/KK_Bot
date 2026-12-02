"""keykey configuration: values come only from environment variables / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    """Runtime settings of keykey. No secrets live in code."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: SecretStr
    owner_id: int
    cache_days: int = 30
    tz: str = "Europe/Kiev"
    max_spam: int = 0  # 0 = no limit

    db_path: Path = Path("data/keykey.db")
    media_dir: Path = Path("media")
    log_dir: Path = Path("logs")
    backup_dir: Path = Path("data/backups")
    log_level: str = "INFO"
    # Notify about the owner's own deleted/edited messages too (off by default: noise).
    notify_own: bool = False
    # Mini App: the web server inside the bot (0 = off) and its public https address for the buttons.
    web_port: int = 8080
    webapp_url: str = ""

    @field_validator("owner_id")
    @classmethod
    def _check_owner(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("OWNER_ID must be a positive numeric Telegram user id")
        return value

    @field_validator("tz")
    @classmethod
    def _check_tz(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown TZ: {value}") from exc
        return value

    @property
    def zone(self) -> ZoneInfo:
        """Owner's time zone."""
        return ZoneInfo(self.tz)


@lru_cache
def get_config() -> Config:
    """Load config once."""
    return Config()  # type: ignore[call-arg]
