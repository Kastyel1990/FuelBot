"""Подключение к Redis (redis.asyncio) — единый клиент на всё приложение."""
from __future__ import annotations

from redis.asyncio import Redis, from_url

from app.config import settings

# decode_responses=True — работаем со строками, а не байтами.
# Один пул соединений шарится между всеми корутинами.
redis: Redis = from_url(
    settings.redis_url,
    encoding="utf-8",
    decode_responses=True,
    health_check_interval=30,
    socket_keepalive=True,
    retry_on_timeout=True,
    max_connections=100,
)


async def ping() -> bool:
    """Проверка доступности Redis (для деградации в PG-only режим)."""
    try:
        return await redis.ping()
    except Exception:
        return False
