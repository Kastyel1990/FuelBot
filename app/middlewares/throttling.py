"""Анти-флуд: ограничивает частоту действий одного пользователя.

Дешёвый барьер на входе: гасит шторм нажатий ДО обращения к БД. Реальную
гонку за окном дополнительно защищает per-user блокировка в хендлере.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject
from redis.asyncio import Redis

from app.cache import keys

log = logging.getLogger(__name__)


class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self, redis: Redis, period_ms: int) -> None:
        self.redis = redis
        self.period_ms = period_ms

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        try:
            allowed = await self.redis.set(
                keys.throttle(user.id), "1", nx=True, px=self.period_ms
            )
        except Exception:
            # Redis недоступен — не блокируем, пропускаем (деградация).
            return await handler(event, data)

        if allowed:
            return await handler(event, data)

        # Превышение частоты: мягко гасим, не уведомляя назойливо.
        if isinstance(event, CallbackQuery):
            try:
                await event.answer(cache_time=1)
            except Exception:
                pass
        return None
