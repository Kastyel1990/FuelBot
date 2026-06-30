"""Запись: выбор АЗС → раздачи (топливо/дата) → окна → атомарный захват талона."""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.locks import user_lock
from app.db import repo
from app.db.models import Round, User
from app.keyboards import user as kb
from app.services import booking as booking_svc
from app.services import flags
from app.services.booking import ClaimResult
from app.texts import ru
from app.utils.timezone import now, today

log = logging.getLogger(__name__)
router = Router(name="user-booking")

MAX_SLOT_BUTTONS = 30


def _date_label(d) -> str:
    t = today()
    if d == t:
        return "Сегодня"
    if (d - t).days == 1:
        return "Завтра"
    return d.strftime("%d.%m")


async def _round_label(session: AsyncSession, rnd: Round, multi_date: bool) -> str:
    parts = []
    if multi_date:
        parts.append(_date_label(rnd.date))
    if rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        if ft:
            parts.append(ft.name)
    return " · ".join(parts) or "Записаться"


async def _station_status(session: AsyncSession, station) -> tuple[str, bool]:
    """Возвращает (подпись статуса, есть_ли_места)."""
    if station.is_paused:
        return "⏸ Временно не работает", False
    rounds = await repo.get_open_rounds_for_station(session, station.id, today())
    if not rounds:
        return "Записи нет", False
    free = 0
    for r in rounds:
        free += await repo.count_free_windows(session, r.id)
    if free <= 0:
        return "Мест нет", False
    return f"Свободно мест: {free}", True


async def show_stations(
    message: Message, session: AsyncSession, redis: Redis, user: User
) -> None:
    """Отрисовать список АЗС города пользователя."""
    if not await flags.booking_enabled(session):
        await message.answer(ru.BOOKING_PAUSED, reply_markup=kb.back_to_menu())
        return
    if user.city_id is None:
        await message.answer(ru.NOT_REGISTERED, reply_markup=kb.back_to_menu())
        return

    stations = await repo.list_stations(session, user.city_id)
    if not stations:
        await message.answer(ru.NO_STATIONS, reply_markup=kb.back_to_menu())
        return

    lines = []
    items = []
    for st in stations:
        status, has = await _station_status(session, st)
        marker = "🟢" if has else "🔴"
        lines.append(f"{marker} <b>{st.name}</b>\n   {status}")
        items.append((st, status))
    await message.answer(ru.choose_station("\n".join(lines)), reply_markup=kb.stations(items))


@router.callback_query(F.data == "book_start")
async def book_start(
    cb: CallbackQuery, session: AsyncSession, redis: Redis, user: User
) -> None:
    await cb.answer()
    if not user.is_registered:
        await cb.message.answer(ru.NEED_CAR, reply_markup=kb.add_car())
        return
    # Сразу проверяем, можно ли записываться: есть активный талон или заморозка.
    block = await booking_svc.booking_block(session, user.telegram_id)
    if block is not None:
        kind, when = block
        text = ru.already_active(when) if kind == "active" else ru.cooldown(when)
        await cb.message.answer(text, reply_markup=kb.back_to_menu())
        return
    await show_stations(cb.message, session, redis, user)


@router.callback_query(F.data.startswith("st:"))
async def pick_station(
    cb: CallbackQuery, session: AsyncSession, redis: Redis, user: User
) -> None:
    station_id = int(cb.data.split(":")[1])
    station = await repo.get_station(session, station_id)
    if station is None or station.city_id != user.city_id or not station.is_active:
        await cb.answer("АЗС недоступна", show_alert=True)
        return
    if station.is_paused:
        await cb.answer(ru.STATION_PAUSED, show_alert=True)
        return

    rounds = await repo.get_open_rounds_for_station(session, station.id, today())
    if not rounds:
        await cb.answer(ru.SOLDOUT, show_alert=True)
        return

    if len(rounds) == 1:
        await cb.answer()
        await _render_slots(cb.message, session, redis, rounds[0])
        return

    # Несколько раздач — даём выбрать (топливо/дата).
    multi_date = len({r.date for r in rounds}) > 1
    items = [(r, await _round_label(session, r, multi_date)) for r in rounds]
    await cb.answer()
    await cb.message.edit_text(
        ru.choose_fuel(station.name), reply_markup=kb.rounds(items)
    )


@router.callback_query(F.data.startswith("rnd:"))
async def pick_round(
    cb: CallbackQuery, session: AsyncSession, redis: Redis
) -> None:
    round_id = int(cb.data.split(":")[1])
    rnd = await repo.get_round(session, round_id)
    if rnd is None:
        await cb.answer("Раздача недоступна", show_alert=True)
        return
    await cb.answer()
    await _render_slots(cb.message, session, redis, rnd)


@router.callback_query(F.data.startswith("refresh:"))
async def refresh_slots(
    cb: CallbackQuery, session: AsyncSession, redis: Redis
) -> None:
    round_id = int(cb.data.split(":")[1])
    rnd = await repo.get_round(session, round_id)
    if rnd is None:
        await cb.answer("Раздача недоступна", show_alert=True)
        return
    await cb.answer("Обновлено")
    await _render_slots(cb.message, session, redis, rnd)


async def _render_slots(
    message: Message, session: AsyncSession, redis: Redis, rnd: Round
) -> None:
    from app.db.models import RoundStatus

    if rnd.status != RoundStatus.open:
        await message.edit_text(ru.SOLDOUT, reply_markup=kb.back_to_menu())
        return

    windows = [
        w for w in await repo.free_windows(session, rnd.id) if w.start_at > now()
    ][:MAX_SLOT_BUTTONS]
    if not windows:
        await message.edit_text(ru.SOLDOUT, reply_markup=kb.back_to_menu())
        return

    fuel = None
    if rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = ft.name if ft else None
    header = ru.choose_slot(_date_label(rnd.date), fuel)
    try:
        await message.edit_text(header, reply_markup=kb.slots(windows, rnd.id))
    except TelegramBadRequest:
        await message.answer(header, reply_markup=kb.slots(windows, rnd.id))


@router.callback_query(F.data.startswith("sl:"))
async def grab_slot(
    cb: CallbackQuery, session: AsyncSession, redis: Redis, user: User
) -> None:
    """Атомарный захват окна — горячий путь."""
    window_id = int(cb.data.split(":")[1])

    # Anti-mashing: одна операция захвата на пользователя.
    async with user_lock(redis, user.telegram_id) as acquired:
        if not acquired:
            await cb.answer(ru.PROCESSING)
            return

        if not user.is_registered:
            await cb.answer(ru.NOT_REGISTERED, show_alert=True)
            return

        window = await repo.get_window(session, window_id)
        if window is None:
            await cb.answer(ru.SLOT_TAKEN, show_alert=True)
            return
        rnd = await repo.get_round(session, window.round_id)
        if rnd is None:
            await cb.answer(ru.ERROR, show_alert=True)
            return

        result, talon = await booking_svc.claim_window(redis, session, user, rnd, window_id)

    if result == ClaimResult.ok:
        await cb.answer(ru.SUCCESS_POPUP, show_alert=True)
        from app.handlers.user.talon import build_talon_text

        text = await build_talon_text(session, talon)
        try:
            await cb.message.edit_text(text, reply_markup=kb.talon_actions())
        except TelegramBadRequest:
            await cb.message.answer(text, reply_markup=kb.talon_actions())
        return

    if result == ClaimResult.already:
        await cb.answer(ru.ALREADY_HAS, show_alert=True)
        return
    if result == ClaimResult.soldout:
        await cb.answer(ru.SOLDOUT, show_alert=True)
        await _render_slots(cb.message, session, redis, rnd)
        return
    if result == ClaimResult.taken:
        await cb.answer(ru.SLOT_TAKEN, show_alert=True)
        await _render_slots(cb.message, session, redis, rnd)
        return
    if result == ClaimResult.expired:
        await cb.answer("⏰ Это окно уже прошло.", show_alert=True)
        await _render_slots(cb.message, session, redis, rnd)
        return
    if result == ClaimResult.closed:
        await cb.answer(ru.SOLDOUT, show_alert=True)
        await cb.message.edit_text(ru.SOLDOUT, reply_markup=kb.back_to_menu())
        return
    await cb.answer(ru.ERROR, show_alert=True)
