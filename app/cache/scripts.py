"""Lua-скрипты Redis для атомарных операций.

Redis однопоточный, поэтому Lua-скрипт выполняется целиком без вытеснения —
это даёт нам атомарный захват окна без гонок даже при тысячах параллельных
запросов.
"""
from __future__ import annotations

from redis.asyncio import Redis
from redis.commands.core import AsyncScript

# Захват конкретного окна.
# KEYS[1] = round:{id}:free   (SET свободных window_id)
# KEYS[2] = round:{id}:holders(SET user_id, кто уже взял талон)
# ARGV[1] = user_id
# ARGV[2] = window_id
# Результат: OK | ALREADY (у юзера уже есть талон) | TAKEN (окно занято) | SOLDOUT
_CLAIM_WINDOW = """
if redis.call('SISMEMBER', KEYS[2], ARGV[1]) == 1 then
    return 'ALREADY'
end
if redis.call('SREM', KEYS[1], ARGV[2]) == 0 then
    if redis.call('SCARD', KEYS[1]) == 0 then
        return 'SOLDOUT'
    end
    return 'TAKEN'
end
redis.call('SADD', KEYS[2], ARGV[1])
return 'OK'
"""

# Захват любого (самого раннего по сортировке вызывающего) свободного окна.
# Используется, если хотим раздавать «что осталось». В нашем UX пользователь
# выбирает конкретное окно, поэтому основной — _CLAIM_WINDOW. Этот оставлен
# как утилита/для burst-режима.
# KEYS[1]=free SET, KEYS[2]=holders SET; ARGV[1]=user_id
# Результат: window_id | ALREADY | SOLDOUT
_CLAIM_ANY = """
if redis.call('SISMEMBER', KEYS[2], ARGV[1]) == 1 then
    return 'ALREADY'
end
local w = redis.call('SPOP', KEYS[1])
if not w then
    return 'SOLDOUT'
end
redis.call('SADD', KEYS[2], ARGV[1])
return w
"""

# Компенсация: вернуть окно в свободные и снять отметку holder (если PG-insert
# не прошёл, или при отмене талона).
# KEYS[1]=free SET, KEYS[2]=holders SET; ARGV[1]=user_id, ARGV[2]=window_id
_RELEASE = """
redis.call('SADD', KEYS[1], ARGV[2])
redis.call('SREM', KEYS[2], ARGV[1])
return 'OK'
"""

# Снять holder без возврата окна (при отмене талона окно НЕ возвращаем в продажу,
# чтобы исключить перепродажу прошедшего времени; админ может пересоздать).
# KEYS[1]=holders SET; ARGV[1]=user_id
_DROP_HOLDER = """
redis.call('SREM', KEYS[1], ARGV[1])
return 'OK'
"""


class Scripts:
    """Зарегистрированные скрипты (EVALSHA под капотом)."""

    def __init__(self, redis: Redis) -> None:
        self.claim_window: AsyncScript = redis.register_script(_CLAIM_WINDOW)
        self.claim_any: AsyncScript = redis.register_script(_CLAIM_ANY)
        self.release: AsyncScript = redis.register_script(_RELEASE)
        self.drop_holder: AsyncScript = redis.register_script(_DROP_HOLDER)


_scripts: Scripts | None = None


def get_scripts(redis: Redis) -> Scripts:
    global _scripts
    if _scripts is None:
        _scripts = Scripts(redis)
    return _scripts
