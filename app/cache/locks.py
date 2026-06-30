"""Распределённые блокировки в Redis (anti-mashing per-user)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from redis.asyncio import Redis

from app.cache import keys


@asynccontextmanager
async def user_lock(redis: Redis, user_id: int, ttl: int = 4):
    """Контекст: захватывает per-user блокировку.

    yield True  — блокировка получена, можно выполнять операцию.
    yield False — у пользователя уже есть операция в полёте (повторное нажатие).

    TTL гарантирует, что зависшая операция не заблокирует пользователя навсегда.
    """
    key = keys.user_lock(user_id)
    acquired = await redis.set(key, "1", nx=True, ex=ttl)
    try:
        yield bool(acquired)
    finally:
        if acquired:
            await redis.delete(key)
