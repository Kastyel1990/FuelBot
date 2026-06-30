"""Работа со временем в часовом поясе проекта."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings

TZ = ZoneInfo(settings.tz)


def now() -> datetime:
    """Текущее время в часовом поясе проекта (aware)."""
    return datetime.now(TZ)


def today():
    return now().date()
