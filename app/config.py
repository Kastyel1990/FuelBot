"""Конфигурация приложения. Все значения берутся из переменных окружения (.env)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Telegram
    bot_token: str = Field(alias="BOT_TOKEN")
    # Храним «сырой» строкой и парсим в property — так не зависим от того, как
    # конкретная версия pydantic-settings декодирует list-поля из env.
    super_admin_ids_raw: str = Field("", alias="SUPER_ADMIN_IDS")

    # PostgreSQL
    postgres_host: str = Field("postgres", alias="POSTGRES_HOST")
    postgres_port: int = Field(5432, alias="POSTGRES_PORT")
    postgres_db: str = Field("fuelbot", alias="POSTGRES_DB")
    postgres_user: str = Field("fuelbot", alias="POSTGRES_USER")
    postgres_password: str = Field("fuelbot", alias="POSTGRES_PASSWORD")

    # Redis
    redis_host: str = Field("redis", alias="REDIS_HOST")
    redis_port: int = Field(6379, alias="REDIS_PORT")
    redis_db: int = Field(0, alias="REDIS_DB")
    redis_password: str | None = Field(None, alias="REDIS_PASSWORD")

    # Режим
    run_mode: str = Field("polling", alias="RUN_MODE")
    webhook_base_url: str = Field("", alias="WEBHOOK_BASE_URL")
    webhook_path: str = Field("/webhook", alias="WEBHOOK_PATH")
    webhook_secret: str = Field("", alias="WEBHOOK_SECRET")
    webapp_host: str = Field("0.0.0.0", alias="WEBAPP_HOST")
    webapp_port: int = Field(8080, alias="WEBAPP_PORT")

    # Telegram Mini App (веб-приложение)
    miniapp_enabled: bool = Field(False, alias="MINIAPP_ENABLED")
    miniapp_url: str = Field("", alias="MINIAPP_URL")  # публичный HTTPS-URL приложения

    # Бизнес-правила
    safe_cancel_hours: int = Field(2, alias="SAFE_CANCEL_HOURS")
    # Сколько часов после времени окна талон ещё считается «активным» (виден,
    # блокирует новую запись). После этого он архивируется и можно записаться
    # заново — например, на следующий день.
    talon_grace_hours: int = Field(3, alias="TALON_GRACE_HOURS")
    tz: str = Field("Europe/Simferopol", alias="TZ")
    privacy_contact: str = Field("@support", alias="PRIVACY_CONTACT")

    # Производительность
    max_concurrent_updates: int = Field(200, alias="MAX_CONCURRENT_UPDATES")
    throttle_ms: int = Field(400, alias="THROTTLE_MS")
    broadcast_rate: int = Field(25, alias="BROADCAST_RATE")

    @property
    def super_admin_ids(self) -> list[int]:
        raw = self.super_admin_ids_raw.replace(";", ",")
        return [int(x) for x in raw.split(",") if x.strip()]

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
