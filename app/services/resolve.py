"""Разрешение введённого админом значения (@ник или числовой ID) в пользователя.

Bot API не умеет надёжно превращать произвольный @ник в ID. Но все пользователи
бота уже есть в нашей БД с сохранённым username — поэтому @ник разрешаем из базы.
Для добавления админа, которого ещё нет в базе, есть запасной вызов get_chat
(сработает только если ник публичный и известен боту).
"""
from __future__ import annotations

from dataclasses import dataclass

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo

NOT_FOUND_HINT = (
    "Пользователь с таким ником не найден среди пользователей бота. "
    "Попросите его сначала запустить бота командой /start, либо укажите его "
    "числовой ID."
)


@dataclass
class Resolved:
    user_id: int | None
    username: str | None
    in_db: bool          # найден в нашей базе (пользователь бота)
    note: str = ""       # пояснение при неудаче


async def resolve_user(
    session: AsyncSession,
    bot: Bot,
    raw: str,
    allow_telegram_lookup: bool = True,
) -> Resolved:
    raw = (raw or "").strip()
    if not raw:
        return Resolved(None, None, False, "Пустое значение.")

    # Числовой ID.
    if raw.lstrip("-").isdigit():
        uid = int(raw)
        u = await repo.get_user(session, uid)
        return Resolved(uid, u.username if u else None, u is not None)

    # Ник (@name или name).
    uname = raw.lstrip("@")
    u = await repo.get_user_by_username(session, uname)
    if u:
        return Resolved(u.telegram_id, u.username, True)

    # Запасной вариант — спросить Telegram (редко срабатывает для приватных).
    if allow_telegram_lookup:
        try:
            chat = await bot.get_chat("@" + uname)
            if chat.type == "private":
                return Resolved(chat.id, chat.username, False)
        except Exception:
            pass

    return Resolved(None, None, False, NOT_FOUND_HINT)
