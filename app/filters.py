"""Кастомные фильтры."""
from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject


class IsAdmin(BaseFilter):
    """True, если ContextMiddleware пометил пользователя админом."""

    async def __call__(self, event: TelegramObject, is_admin: bool = False) -> bool:
        return is_admin
