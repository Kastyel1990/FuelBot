"""Троттлинг-рассылка по всем пользователям."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from app.db import repo
from app.db.engine import session_factory

log = logging.getLogger(__name__)


async def run_broadcast(bot: Bot, text: str, rate: int, admin_id: int) -> tuple[int, int]:
    """Разослать text всем не забаненным пользователям, КРОМЕ админов,
    с ограничением rate msg/s.

    Возвращает (доставлено, не доставлено).
    """
    async with session_factory() as session:
        user_ids = await repo.all_user_ids(session)
        admins = await repo.admin_ids(session)
    # Админам рассылка не уходит.
    user_ids = [uid for uid in user_ids if uid not in admins]

    delay = 1.0 / max(1, rate)
    sent = 0
    failed = 0
    for uid in user_ids:
        try:
            await bot.send_message(uid, text)
            sent += 1
        except TelegramRetryAfter as e:
            # Telegram попросил подождать — ждём и повторяем этого пользователя.
            await asyncio.sleep(e.retry_after)
            try:
                await bot.send_message(uid, text)
                sent += 1
            except Exception:
                failed += 1
        except TelegramForbiddenError:
            # Пользователь заблокировал бота.
            failed += 1
        except Exception:
            failed += 1
        await asyncio.sleep(delay)

    try:
        async with session_factory() as session:
            await repo.add_audit(
                session, admin_id, "broadcast", f"sent={sent} failed={failed}"
            )
            await session.commit()
    except Exception:
        log.warning("broadcast: failed to write audit")

    log.info("broadcast done: sent=%s failed=%s", sent, failed)
    return sent, failed
