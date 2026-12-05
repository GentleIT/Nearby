"""Настройки из переменных окружения (см. .env.example в корне репозитория)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv() -> None:
    """Подхватывает .env из корня репозитория, не перезаписывая уже заданные переменные."""
    for parent in Path(__file__).resolve().parents:
        env = parent / ".env"
        if env.is_file():
            for line in env.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())
            return


_load_dotenv()


def _list(name: str) -> list[str]:
    return [x.strip() for x in os.getenv(name, "").split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "postgres://nearby:nearby@localhost:5432/nearby")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    llm_model: str = os.getenv("LLM_MODEL", "claude-opus-5-5")
    llm_effort: str = os.getenv("LLM_EFFORT", "low")

    telegram_api_id: int = int(os.getenv("TELEGRAM_API_ID") or 0)
    telegram_api_hash: str = os.getenv("TELEGRAM_API_HASH", "")
    telegram_channels: list[str] = field(default_factory=lambda: [
        c.removeprefix("https://").removeprefix("t.me/").lstrip("@") for c in _list("TELEGRAM_CHANNELS")])
    telegram_session: str = os.getenv("TELEGRAM_SESSION", "data/nearby_telegram")

    threads_token: str = os.getenv("THREADS_ACCESS_TOKEN", "")
    threads_keywords: list[str] = field(default_factory=lambda: _list("THREADS_KEYWORDS"))

    instagram_token: str = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
    instagram_user_id: str = os.getenv("INSTAGRAM_USER_ID", "")
    instagram_hashtags: list[str] = field(default_factory=lambda: _list("INSTAGRAM_HASHTAGS"))

    site_listing_urls: list[str] = field(default_factory=lambda: _list("SITE_LISTING_URLS"))

    nominatim_url: str = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
    nominatim_user_agent: str = os.getenv("NOMINATIM_USER_AGENT", "nearby-diploma/0.1")
    photon_url: str = os.getenv("PHOTON_URL", "https://photon.komoot.io")

    timezone: str = "Asia/Almaty"


settings = Settings()
