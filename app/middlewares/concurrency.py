"""Ограничение числа одновременно обрабатываемых апдейтов.

aiogram запускает каждый апдейт отдельной задачей без лимита. При пике в тысячи
нажатий это может перегрузить CPU и пул соединений к БД. Семафор ставит «ворота»:
сверх лимита обработчики ждут очереди (доли секунды), а не валят систему.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject


class ConcurrencyMiddleware(BaseMiddleware):
    def __init__(self, limit: int) -> None:
        self._sem = asyncio.Semaphore(max(1, limit))

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with self._sem:
            return await handler(event, data)
