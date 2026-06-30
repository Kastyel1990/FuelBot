"""Глобальные флаги-настройки (тумблеры) поверх таблицы settings."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo

BOOKING_ENABLED = "booking_enabled"
FREEZE_DAYS = "freeze_days"  # период «заморозки» после получения талона, в днях


async def booking_enabled(session: AsyncSession) -> bool:
    val = await repo.get_setting(session, BOOKING_ENABLED, "1")
    return val == "1"


async def set_booking_enabled(session: AsyncSession, enabled: bool) -> None:
    await repo.set_setting(session, BOOKING_ENABLED, "1" if enabled else "0")


async def get_freeze_days(session: AsyncSession) -> int:
    val = await repo.get_setting(session, FREEZE_DAYS, "0")
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return 0


async def set_freeze_days(session: AsyncSession, days: int) -> None:
    await repo.set_setting(session, FREEZE_DAYS, str(max(0, days)))
