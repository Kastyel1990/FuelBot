"""Управление раздачами: генерация окон, открытие/закрытие, изменение мест,
прогрев и сверка с Redis."""
from __future__ import annotations

import logging
from datetime import date as date_cls
from datetime import datetime, time, timedelta

from redis.asyncio import Redis
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import keys
from app.db import repo
from app.db.models import Round, RoundStatus, Talon, TalonStatus, Window, WindowStatus
from app.utils.timezone import TZ

log = logging.getLogger(__name__)


def grid_times(d: date_cls, work_start: time, work_end: time, interval_min: int) -> list[datetime]:
    """Полная сетка времён рабочего дня (aware datetime)."""
    if interval_min <= 0:
        interval_min = 30
    start = datetime.combine(d, work_start, tzinfo=TZ)
    end = datetime.combine(d, work_end, tzinfo=TZ)
    out: list[datetime] = []
    cur = start
    step = timedelta(minutes=interval_min)
    while cur <= end:
        out.append(cur)
        cur += step
    return out


async def create_round(
    session: AsyncSession,
    *,
    station_id: int,
    fuel_type_id: int | None,
    d: date_cls,
    places: int,
    work_start: time,
    work_end: time,
    interval_min: int,
    price: int | None,
    canisters_allowed: bool,
    created_by: int,
) -> tuple[Round, int]:
    """Создать раздачу (status=draft) и сгенерировать окна.

    Возвращает (раздача, фактическое число созданных окон). Число окон
    ограничено вместимостью сетки рабочего дня.
    """
    grid = grid_times(d, work_start, work_end, interval_min)
    count = max(0, min(places, len(grid)))

    rnd = Round(
        station_id=station_id,
        fuel_type_id=fuel_type_id,
        date=d,
        places_total=count,
        work_start=work_start,
        work_end=work_end,
        interval_min=interval_min,
        price=price,
        canisters_allowed=canisters_allowed,
        status=RoundStatus.draft,
        created_by=created_by,
    )
    session.add(rnd)
    await session.flush()

    session.add_all(
        [Window(round_id=rnd.id, start_at=t, status=WindowStatus.free) for t in grid[:count]]
    )
    await session.commit()
    return rnd, count


async def warm_round(redis: Redis, session: AsyncSession, round_id: int) -> None:
    """Принудительно (пере)залить свободные окна и holders раздачи в Redis."""
    free_ids = await repo.free_window_ids(session, round_id)
    rows = await session.execute(
        select(Talon.user_id).where(
            Talon.round_id == round_id, Talon.status == TalonStatus.issued
        )
    )
    holder_ids = [r[0] for r in rows.all()]

    pipe = redis.pipeline()
    pipe.delete(keys.round_free(round_id), keys.round_holders(round_id))
    if free_ids:
        pipe.sadd(keys.round_free(round_id), *free_ids)
    if holder_ids:
        pipe.sadd(keys.round_holders(round_id), *holder_ids)
    pipe.set(keys.round_loaded(round_id), "1")
    await pipe.execute()


async def clear_round_cache(redis: Redis, round_id: int) -> None:
    await redis.delete(
        keys.round_free(round_id),
        keys.round_holders(round_id),
        keys.round_loaded(round_id),
    )


async def open_round(redis: Redis, session: AsyncSession, round_id: int) -> None:
    await repo.set_round_status(session, round_id, RoundStatus.open)
    await session.commit()
    await warm_round(redis, session, round_id)


async def close_round(redis: Redis, session: AsyncSession, round_id: int) -> None:
    await repo.set_round_status(session, round_id, RoundStatus.closed)
    await session.commit()
    # Чистим кеш доступности; выданные талоны остаются в PG.
    await clear_round_cache(redis, round_id)


async def change_places(
    redis: Redis, session: AsyncSession, round_id: int, new_places: int
) -> tuple[int, str]:
    """Изменить кол-во мест «на лету».

    Возвращает (итоговое_число_мест, примечание). Выданные талоны не трогаем:
    нижняя граница = число занятых окон; верхняя = вместимость сетки дня.
    """
    rnd = await repo.get_round(session, round_id)
    if rnd is None:
        return 0, "Раздача не найдена"

    windows = list(
        (
            await session.execute(
                select(Window).where(Window.round_id == round_id).order_by(Window.start_at)
            )
        )
        .scalars()
        .all()
    )
    taken = [w for w in windows if w.status == WindowStatus.taken]
    free = [w for w in windows if w.status == WindowStatus.free]
    used_times = {w.start_at for w in windows}

    grid = grid_times(rnd.date, rnd.work_start, rnd.work_end, rnd.interval_min)
    capacity = len(grid)
    note = ""

    target = new_places
    if target < len(taken):
        target = len(taken)
        note = f"Нельзя меньше выданных талонов ({len(taken)})."
    if target > capacity:
        target = capacity
        note = f"Ограничено вместимостью дня ({capacity})."

    need_free = target - len(taken)

    if need_free < len(free):
        # Уменьшаем: удаляем самые поздние свободные окна.
        to_remove = sorted(free, key=lambda w: w.start_at, reverse=True)[: len(free) - need_free]
        remove_ids = [w.id for w in to_remove]
        if remove_ids:
            await session.execute(delete(Window).where(Window.id.in_(remove_ids)))
            if redis is not None:
                await redis.srem(keys.round_free(round_id), *remove_ids)
    elif need_free > len(free):
        # Увеличиваем: добавляем окна из неиспользованных времён сетки (ранние).
        deficit = need_free - len(free)
        candidates = [t for t in grid if t not in used_times][:deficit]
        new_windows = [
            Window(round_id=round_id, start_at=t, status=WindowStatus.free) for t in candidates
        ]
        session.add_all(new_windows)
        await session.flush()
        if redis is not None and new_windows:
            await redis.sadd(keys.round_free(round_id), *[w.id for w in new_windows])

    await session.execute(
        update(Round).where(Round.id == round_id).values(places_total=target)
    )
    await session.commit()
    return target, note


async def warm_all_open(redis: Redis, session: AsyncSession) -> int:
    """Прогрев всех открытых раздач при старте бота. Возвращает их число."""
    rows = await session.execute(
        select(Round.id).where(Round.status == RoundStatus.open)
    )
    ids = [r[0] for r in rows.all()]
    for rid in ids:
        await warm_round(redis, session, rid)
    return len(ids)
