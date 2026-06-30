"""Форматирование текстов (обратный отсчёт, даты, экранирование)."""
from __future__ import annotations

from datetime import datetime
from html import escape

from app.utils.timezone import now


def esc(text: str | None) -> str:
    """Экранирование для parse_mode=HTML."""
    return escape(text or "", quote=False)


def fmt_dt(dt: datetime) -> str:
    """21.06.26  10:32"""
    return dt.strftime("%d.%m.%y  %H:%M")


def fmt_time(dt: datetime) -> str:
    """10:32"""
    return dt.strftime("%H:%M")


def fmt_date(d) -> str:
    """21.06.2026"""
    return d.strftime("%d.%m.%Y")


def countdown(target: datetime) -> str:
    """«13 ч 11 мин 48 сек» до target; «уже наступило», если прошло."""
    delta = target - now()
    secs = int(delta.total_seconds())
    if secs <= 0:
        return "наступило"
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} ч")
    if m or h:
        parts.append(f"{m} мин")
    parts.append(f"{s} сек")
    return " ".join(parts)
