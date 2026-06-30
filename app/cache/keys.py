"""Соглашение об именах ключей Redis."""
from __future__ import annotations


def round_free(round_id: int) -> str:
    """SET свободных window_id раздачи."""
    return f"round:{round_id}:free"


def round_holders(round_id: int) -> str:
    """SET user_id, уже получивших талон в раздаче."""
    return f"round:{round_id}:holders"


def round_meta(round_id: int) -> str:
    """HASH с метаданными раздачи для кеша."""
    return f"round:{round_id}:meta"


def round_loaded(round_id: int) -> str:
    """Маркер: свободные окна раздачи залиты в Redis (для ленивого прогрева)."""
    return f"round:{round_id}:loaded"


def user_lock(user_id: int) -> str:
    """Per-user блокировка операции (anti-mashing)."""
    return f"lock:user:{user_id}"


def throttle(user_id: int) -> str:
    """Ключ анти-флуда."""
    return f"thr:{user_id}"


def admins_set() -> str:
    """Кеш множества admin user_id."""
    return "cache:admins"


def cache_stations(city_id: int) -> str:
    return f"cache:stations:{city_id}"
