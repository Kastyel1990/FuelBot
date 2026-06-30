"""Просмотр / обновление / отмена талона."""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import repo
from app.db.models import Talon, User
from app.keyboards import user as kb
from app.services import booking
from app.texts import ru

log = logging.getLogger(__name__)
router = Router(name="user-talon")


async def build_talon_text(session: AsyncSession, talon: Talon) -> str:
    rnd = await repo.get_round(session, talon.round_id)
    station = await repo.get_station(session, rnd.station_id) if rnd else None
    fuel = None
    if rnd and rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = ft.name if ft else None
    return ru.talon_card(
        code=talon.code,
        active_from=talon.active_from,
        station=station.name if station else "—",
        address=station.address if station else None,
        fuel=fuel,
        brand=talon.car_brand,
        plate=talon.car_plate,
        price=rnd.price if rnd else None,
        canisters=rnd.canisters_allowed if rnd else False,
    )


@router.callback_query(F.data.in_({"show_pass", "refresh_pass"}))
async def show_pass(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    talon = await repo.get_active_talon(session, user.telegram_id)
    if talon is None:
        await cb.answer(ru.NO_ACTIVE_TALON, show_alert=True)
        return
    text = await build_talon_text(session, talon)
    try:
        await cb.message.edit_text(text, reply_markup=kb.talon_actions())
    except TelegramBadRequest:
        # «message is not modified» (обновили в ту же секунду) — игнорируем.
        await cb.message.answer(text, reply_markup=kb.talon_actions())
    await cb.answer("Обновлено" if cb.data == "refresh_pass" else None)


@router.callback_query(F.data == "cancel_booking_inline")
async def cancel_booking(
    cb: CallbackQuery, session: AsyncSession, user: User, redis: Redis
) -> None:
    talon = await repo.get_active_talon(session, user.telegram_id)
    if talon is None:
        await cb.answer(ru.NO_ACTIVE_TALON, show_alert=True)
        return
    result = await booking.cancel_talon(redis, session, talon, settings.safe_cancel_hours)
    if result == "too_late":
        await cb.answer(ru.CANCEL_TOO_LATE, show_alert=True)
        return
    await cb.answer(ru.CANCELLED_OK, show_alert=True)
    await cb.message.edit_text(ru.MENU, reply_markup=kb.main_menu(has_talon=False))
