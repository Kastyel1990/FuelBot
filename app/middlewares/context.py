"""Контекст-middleware: на каждый апдейт даёт сессию БД, объект пользователя,
проверяет бан и определяет, админ ли это."""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from redis.asyncio import Redis

from app.cache import keys
from app.db import repo
from app.db.engine import session_factory
from app.texts import ru

log = logging.getLogger(__name__)


async def is_admin_cached(redis: Redis, session, user_id: int) -> bool:
    """Проверка админа с кешем в Redis (set cache:admins)."""
    try:
        if await redis.exists(keys.admins_set()):
            return await redis.sismember(keys.admins_set(), str(user_id))
    except Exception:
        pass
    # Кеша нет / Redis недоступен — берём из БД и (по возможности) кешируем.
    ids = await repo.admin_ids(session)
    try:
        pipe = redis.pipeline()
        pipe.delete(keys.admins_set())
        if ids:
            pipe.sadd(keys.admins_set(), *[str(i) for i in ids])
        pipe.expire(keys.admins_set(), 300)
        await pipe.execute()
    except Exception:
        pass
    return user_id in ids


class ContextMiddleware(BaseMiddleware):
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)

        async with session_factory() as session:
            data["session"] = session
            data["redis"] = self.redis

            user = await repo.get_or_create_user(
                session, tg_user.id, tg_user.username, tg_user.first_name
            )
            data["user"] = user
            data["is_admin"] = await is_admin_cached(self.redis, session, tg_user.id)

            # Бан (админов не баним).
            if user.is_banned and not data["is_admin"]:
                await session.commit()
                if isinstance(event, CallbackQuery):
                    await event.answer(ru.BANNED, show_alert=True)
                elif isinstance(event, Message):
                    await event.answer(ru.BANNED)
                return None

            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise
