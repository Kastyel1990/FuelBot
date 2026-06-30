"""Регистрация автомобиля (один раз): согласие → марка → госномер → город → закрепление."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo
from app.db.models import User
from app.keyboards import user as kb
from app.states.fsm import Registration
from app.texts import ru
from app.utils.plate import is_valid_plate, normalize_plate
from app.utils.timezone import now

router = Router(name="user-registration")


@router.callback_query(F.data == "goto_add_car")
async def goto_add_car(cb: CallbackQuery, state: FSMContext, user: User) -> None:
    await cb.answer()
    if user.privacy_accepted_at is None:
        await state.set_state(Registration.privacy)
        await cb.message.answer(ru.PRIVACY, reply_markup=kb.privacy())
    else:
        await state.set_state(Registration.brand)
        await cb.message.answer(ru.ASK_BRAND)


@router.callback_query(F.data == "car_privacy_accept")
async def privacy_accept(
    cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User
) -> None:
    user.privacy_accepted_at = now()
    await state.set_state(Registration.brand)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(ru.ASK_BRAND)
    await cb.answer()


@router.callback_query(F.data == "car_privacy_decline")
async def privacy_decline(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(ru.PRIVACY_DECLINED, reply_markup=kb.back_to_menu())
    await cb.answer()


@router.message(Registration.brand, F.text)
async def got_brand(message: Message, state: FSMContext) -> None:
    brand = message.text.strip()[:80]
    if not brand:
        await message.answer(ru.ASK_BRAND)
        return
    await state.update_data(brand=brand)
    await state.set_state(Registration.plate)
    await message.answer(ru.ASK_PLATE)


@router.message(Registration.plate, F.text)
async def got_plate(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    plate = normalize_plate(message.text)
    if not is_valid_plate(plate):
        await message.answer(ru.BAD_PLATE)
        return
    await state.update_data(plate=plate)

    cities = await repo.list_cities(session)
    if not cities:
        await state.clear()
        await message.answer(ru.NO_CITIES, reply_markup=kb.back_to_menu())
        return
    await state.set_state(Registration.city)
    await message.answer(ru.ASK_CITY, reply_markup=kb.cities(cities))


@router.callback_query(Registration.city, F.data.startswith("carcity:"))
async def got_city(
    cb: CallbackQuery, state: FSMContext, session: AsyncSession
) -> None:
    city_id = int(cb.data.split(":")[1])
    city = await repo.get_city(session, city_id)
    if city is None:
        await cb.answer("Город недоступен", show_alert=True)
        return
    await state.update_data(city_id=city_id, city_name=city.name)
    data = await state.get_data()
    await state.set_state(Registration.confirm)
    await cb.message.edit_text(
        ru.confirm_car(data["brand"], data["plate"], city.name),
        reply_markup=kb.confirm_car(),
    )
    await cb.answer()


@router.callback_query(Registration.confirm, F.data == "car_lock")
async def car_lock(
    cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User, redis: Redis
) -> None:
    data = await state.get_data()
    # Город фиксируется навсегда (не перезаписываем, если уже был).
    if user.city_id is None:
        user.city_id = data["city_id"]
    user.car_brand = data["brand"]
    user.car_plate = data["plate"]
    await session.flush()
    await state.clear()
    await cb.message.edit_text(ru.CAR_LOCKED)
    await cb.answer("✅ Готово")

    # Сразу ведём к выбору АЗС.
    from app.handlers.user import booking

    await booking.show_stations(cb.message, session, redis, user)


@router.callback_query(F.data.in_({"car_cancel", "cancel_fsm"}))
async def car_cancel(cb: CallbackQuery, state: FSMContext, user: User) -> None:
    await state.clear()
    await cb.message.edit_text(ru.CAR_CANCELLED, reply_markup=kb.back_to_menu())
    await cb.answer()
