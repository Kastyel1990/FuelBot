"""Ядро записи: атомарный захват окна и выдача талона.

Поток (горячий путь):
  1. per-user блокировка (в хендлере) гасит мультиклики.
  2. Lua-скрипт в Redis атомарно «снимает» окно из свободных и метит holder.
  3. Победитель пишет талон в PostgreSQL (UNIQUE-ограничения — финальный барьер).
  4. При сбое PG — компенсация (возврат окна в Redis).

Если Redis недоступен — деградация в PG-only режим
(SELECT ... FOR UPDATE) — медленнее, но корректно.
"""
from __future__ import annotations

import enum
import logging
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import keys
from app.cache.scripts import get_scripts
from app.db import repo
from app.db.models import Round, RoundStatus, Talon, TalonStatus, User, Window, WindowStatus
from app.services import flags
from app.utils.codegen import gen_code
from app.utils.timezone import now

log = logging.getLogger(__name__)


async def booking_block(
    session: AsyncSession, user_id: int
) -> tuple[str, datetime] | None:
    """Можно ли пользователю записываться?

    Возвращает None, если можно. Иначе ('active', время_окна) — есть действующий
    талон (нужно сначала отменить), либо ('cooldown', доступно_с) — действует
    период заморозки после полученного талона.
    """
    talon = await repo.latest_effective_talon(session, user_id)
    if talon is None:
        return None
    n = now()
    if talon.active_from > n:
        # Талон ещё впереди — это действующая запись.
        return ("active", talon.active_from)
    freeze_days = await flags.get_freeze_days(session)
    if freeze_days > 0:
        until = talon.active_from + timedelta(days=freeze_days)
        if until > n:
            return ("cooldown", until)
    return None


class ClaimResult(str, enum.Enum):
    ok = "ok"
    already = "already"      # у пользователя уже есть талон в этой раздаче
    taken = "taken"          # конкретное окно занято
    soldout = "soldout"      # свободных окон не осталось
    closed = "closed"        # раздача не открыта
    expired = "expired"      # окно уже в прошлом
    not_found = "not_found"  # окна нет / не та раздача
    error = "error"          # внутренняя ошибка


async def ensure_round_loaded(
    redis: Redis, session: AsyncSession, round_id: int
) -> None:
    """Ленивый прогрев: если свободные окна раздачи ещё не в Redis — залить из PG.

    Идемпотентно благодаря маркеру round:{id}:loaded.
    """
    loaded_key = keys.round_loaded(round_id)
    # SET NX как «захват права на прогрев», чтобы параллельные корутины не
    # заливали дважды.
    got = await redis.set(loaded_key, "1", nx=True)
    if not got:
        return
    try:
        free_ids = await repo.free_window_ids(session, round_id)
        # holders — пользователи с активными талонами в раздаче.
        rows = await session.execute(
            select(Talon.user_id).where(
                Talon.round_id == round_id, Talon.status == TalonStatus.issued
            )
        )
        holder_ids = [r[0] for r in rows.all()]

        pipe = redis.pipeline()
        if free_ids:
            pipe.sadd(keys.round_free(round_id), *free_ids)
        if holder_ids:
            pipe.sadd(keys.round_holders(round_id), *holder_ids)
        await pipe.execute()
    except Exception:
        # Откатываем маркер, чтобы следующий запрос повторил прогрев.
        await redis.delete(loaded_key)
        raise


async def get_free_windows_cached(
    redis: Redis, session: AsyncSession, round_id: int
) -> set[str]:
    """Множество свободных window_id (как строки) из Redis (с прогревом)."""
    try:
        await ensure_round_loaded(redis, session, round_id)
        return await redis.smembers(keys.round_free(round_id))
    except Exception:
        # Деградация: читаем из PG.
        return {str(i) for i in await repo.free_window_ids(session, round_id)}


async def claim_window(
    redis: Redis | None,
    session: AsyncSession,
    user: User,
    rnd: Round,
    window_id: int,
) -> tuple[ClaimResult, Talon | None]:
    """Захватить конкретное окно и выдать талон."""
    if rnd.status != RoundStatus.open:
        return ClaimResult.closed, None

    window = await repo.get_window(session, window_id)
    if window is None or window.round_id != rnd.id:
        return ClaimResult.not_found, None
    if window.start_at <= now():
        return ClaimResult.expired, None

    # Один активный талон + период заморозки. Вызывается под per-user
    # блокировкой, поэтому без гонок.
    if await booking_block(session, user.telegram_id) is not None:
        return ClaimResult.already, None

    if redis is not None:
        try:
            return await _claim_via_redis(redis, session, user, rnd, window)
        except Exception:
            log.exception("Redis claim failed, fallback to PG")
            await session.rollback()

    return await _claim_via_pg(session, user, rnd, window)


async def _claim_via_redis(
    redis: Redis,
    session: AsyncSession,
    user: User,
    rnd: Round,
    window: Window,
) -> tuple[ClaimResult, Talon | None]:
    await ensure_round_loaded(redis, session, rnd.id)
    scripts = get_scripts(redis)
    res = await scripts.claim_window(
        keys=[keys.round_free(rnd.id), keys.round_holders(rnd.id)],
        args=[user.telegram_id, window.id],
    )
    if res == "ALREADY":
        return ClaimResult.already, None
    if res == "SOLDOUT":
        return ClaimResult.soldout, None
    if res == "TAKEN":
        return ClaimResult.taken, None
    # res == OK — окно наше, фиксируем в PG.
    try:
        talon = await _persist_talon(session, user, rnd, window)
        await session.commit()
        return ClaimResult.ok, talon
    except IntegrityError:
        # Барьер БД сработал (двойная выдача невозможна) — компенсируем Redis.
        await session.rollback()
        await scripts.release(
            keys=[keys.round_free(rnd.id), keys.round_holders(rnd.id)],
            args=[user.telegram_id, window.id],
        )
        # Если конфликт по (round,user) — у юзера уже есть талон.
        existing = await repo.get_active_talon(session, user.telegram_id)
        if existing and existing.round_id == rnd.id:
            return ClaimResult.already, None
        return ClaimResult.taken, None


async def _claim_via_pg(
    session: AsyncSession,
    user: User,
    rnd: Round,
    window: Window,
) -> tuple[ClaimResult, Talon | None]:
    """Фолбэк без Redis: захват окна через блокировку строки."""
    try:
        # Блокируем строку окна; SKIP LOCKED не нужен — окно конкретное.
        row = await session.execute(
            select(Window)
            .where(Window.id == window.id, Window.status == WindowStatus.free)
            .with_for_update()
        )
        locked = row.scalar_one_or_none()
        if locked is None:
            return ClaimResult.taken, None
        # Проверка «один талон на раздачу».
        existing = await repo.get_active_talon(session, user.telegram_id)
        if existing and existing.round_id == rnd.id:
            await session.rollback()
            return ClaimResult.already, None
        talon = await _persist_talon(session, user, rnd, locked)
        await session.commit()
        return ClaimResult.ok, talon
    except IntegrityError:
        await session.rollback()
        return ClaimResult.taken, None


async def _persist_talon(
    session: AsyncSession, user: User, rnd: Round, window: Window
) -> Talon:
    """Записать талон и пометить окно занятым (внутри текущей транзакции)."""
    await session.execute(
        update(Window)
        .where(Window.id == window.id)
        .values(
            status=WindowStatus.taken,
            taken_by=user.telegram_id,
            taken_at=now(),
        )
    )
    talon = Talon(
        round_id=rnd.id,
        window_id=window.id,
        user_id=user.telegram_id,
        code=gen_code(),
        car_brand=user.car_brand or "",
        car_plate=user.car_plate or "",
        active_from=window.start_at,
        status=TalonStatus.issued,
    )
    session.add(talon)
    await session.flush()
    return talon


async def cancel_talon(
    redis: Redis | None,
    session: AsyncSession,
    talon: Talon,
    safe_cancel_hours: int,
) -> str:
    """Отмена талона.

    Возвращает: 'safe' — отменён в срок (окно возвращается в продажу);
                'too_late' — поздно (за < N часов), отмена не выполнена.
    """
    from datetime import timedelta

    deadline = talon.active_from - timedelta(hours=safe_cancel_hours)
    if now() > deadline:
        return "too_late"

    await session.execute(
        update(Talon)
        .where(Talon.id == talon.id)
        .values(status=TalonStatus.cancelled, cancelled_at=now())
    )
    await session.execute(
        update(Window)
        .where(Window.id == talon.window_id)
        .values(status=WindowStatus.free, taken_by=None, taken_at=None)
    )
    await session.commit()

    # Возвращаем окно в свободные и снимаем holder — окно снова доступно другим.
    if redis is not None:
        try:
            scripts = get_scripts(redis)
            await scripts.release(
                keys=[keys.round_free(talon.round_id), keys.round_holders(talon.round_id)],
                args=[talon.user_id, talon.window_id],
            )
        except Exception:
            log.warning("cancel: redis release failed (recover on warm-up)")
    return "safe"
