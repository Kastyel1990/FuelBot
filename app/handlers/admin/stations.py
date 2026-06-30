"""Админ: справочники — города, виды топлива (с ценой), АЗС."""
from __future__ import annotations

from datetime import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo
from app.db.models import City, Station
from app.keyboards import admin as kb
from app.services import rounds as rounds_svc
from app.states.fsm import CityForm, FuelEdit, FuelForm, StationEdit, StationForm
from app.utils.format import esc

router = Router(name="admin-stations")


def _parse_time(s: str) -> time:
    h, m = s.strip().split(":")
    return time(int(h), int(m))


def _parse_hours(s: str) -> tuple[str, str]:
    a, b = s.replace(" ", "").split("-")
    _parse_time(a), _parse_time(b)  # валидация
    return a, b


# ========== Города ==========

async def _render_cities(message: Message, session: AsyncSession) -> None:
    cities = await repo.list_cities(session, only_active=False)
    await message.edit_text(
        "🏙 <b>Города</b>\n\n"
        "🟢 — активен (виден пользователям), 🔴 — выключен.\n"
        "Нажмите на город, чтобы включить/выключить.",
        reply_markup=kb.cities_menu(cities),
    )


@router.callback_query(F.data == "adm:cities")
async def cities_menu(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await _render_cities(cb.message, session)
    await cb.answer()


@router.callback_query(F.data == "admc:add")
async def city_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CityForm.name)
    await cb.message.edit_text(
        "🏙 <b>Новый город</b>\n\nПришлите название города одним сообщением, "
        "например <b>Симферополь</b>.",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(CityForm.name, F.text)
async def city_save(message: Message, state: FSMContext, session: AsyncSession) -> None:
    name = message.text.strip()[:100]
    if not name:
        await message.answer("❗ Название не может быть пустым. Пришлите ещё раз.")
        return
    await repo.create_city(session, name)
    await session.commit()
    await state.clear()
    cities = await repo.list_cities(session, only_active=False)
    await message.answer(
        f"✅ Город «{esc(name)}» добавлен.", reply_markup=kb.cities_menu(cities)
    )


@router.callback_query(F.data.startswith("admc:toggle:"))
async def city_toggle(cb: CallbackQuery, session: AsyncSession) -> None:
    cid = int(cb.data.split(":")[2])
    city = await repo.get_city(session, cid)
    if city:
        await session.execute(
            update(City).where(City.id == cid).values(is_active=not city.is_active)
        )
        await session.commit()
    await _render_cities(cb.message, session)
    await cb.answer("Переключено")


# ========== Виды топлива (с ценой) ==========

async def _render_fuels(message: Message, session: AsyncSession) -> None:
    fuels = await repo.list_fuel_types(session, only_active=False)
    await message.edit_text(
        "🛢 <b>Виды топлива</b>\n\n"
        "Здесь задаётся <b>цена за вид топлива</b> — она подставится в раздачи и "
        "в талон. Нажмите на топливо, чтобы изменить цену/название, включить, "
        "выключить или удалить.",
        reply_markup=kb.fuels_menu(fuels),
    )


@router.callback_query(F.data == "adm:fuels")
async def fuels_menu(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await _render_fuels(cb.message, session)
    await cb.answer()


async def _render_fuel_view(message: Message, session: AsyncSession, fid: int) -> bool:
    f = await repo.get_fuel_type(session, fid)
    if f is None:
        return False
    price = f"{f.price}₽" if f.price else "не задана"
    status = "🟢 активно" if f.is_active else "🔴 выключено"
    text = (
        f"🛢 <b>{esc(f.name)}</b>\n\n"
        f"💰 Цена: <b>{price}</b>\n"
        f"Статус: {status}"
    )
    await message.edit_text(text, reply_markup=kb.fuel_view(f))
    return True


@router.callback_query(F.data.startswith("admf:view:"))
async def fuel_view(cb: CallbackQuery, session: AsyncSession) -> None:
    fid = int(cb.data.split(":")[2])
    if not await _render_fuel_view(cb.message, session, fid):
        await cb.answer("Не найдено", show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data == "admf:add")
async def fuel_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(FuelForm.name)
    await cb.message.edit_text(
        "🛢 <b>Новый вид топлива</b>\n\nШаг 1/2. Пришлите название, например "
        "<b>АИ-92</b>, <b>АИ-95</b> или <b>ДТ</b>.",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(FuelForm.name, F.text)
async def fuel_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()[:50]
    if not name:
        await message.answer("❗ Название не может быть пустым.")
        return
    await state.update_data(name=name)
    await state.set_state(FuelForm.price)
    await message.answer(
        "Шаг 2/2. Пришлите <b>цену за этот вид топлива в рублях</b> — целое число, "
        "например <b>2500</b>.\nЕсли цену показывать не нужно, отправьте <b>0</b>.",
        reply_markup=kb.cancel_only(),
    )


@router.message(FuelForm.price, F.text)
async def fuel_price(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if not message.text.strip().isdigit():
        await message.answer("❗ Введите цену числом, например 2500 (или 0 — без цены).")
        return
    price = int(message.text.strip()) or None
    data = await state.get_data()
    await repo.create_fuel_type(session, data["name"], price)
    await session.commit()
    await state.clear()
    fuels = await repo.list_fuel_types(session, only_active=False)
    await message.answer(
        f"✅ Топливo «{esc(data['name'])}» добавлено "
        f"({'цена ' + str(price) + '₽' if price else 'без цены'}).",
        reply_markup=kb.fuels_menu(fuels),
    )


@router.callback_query(F.data.startswith("admf:editname:"))
async def fuel_editname(cb: CallbackQuery, state: FSMContext) -> None:
    fid = int(cb.data.split(":")[2])
    await state.set_state(FuelEdit.name)
    await state.update_data(fuel_id=fid)
    await cb.message.edit_text(
        "✏️ Пришлите новое название вида топлива (например, <b>АИ-95</b>):",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(FuelEdit.name, F.text)
async def fuel_editname_save(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    name = message.text.strip()[:50]
    if not name:
        await message.answer("❗ Название не может быть пустым.")
        return
    data = await state.get_data()
    await repo.update_fuel_type(session, data["fuel_id"], name=name)
    await session.commit()
    await state.clear()
    fuels = await repo.list_fuel_types(session, only_active=False)
    await message.answer("✅ Название изменено.", reply_markup=kb.fuels_menu(fuels))


@router.callback_query(F.data.startswith("admf:editprice:"))
async def fuel_editprice(cb: CallbackQuery, state: FSMContext) -> None:
    fid = int(cb.data.split(":")[2])
    await state.set_state(FuelEdit.price)
    await state.update_data(fuel_id=fid)
    await cb.message.edit_text(
        "💰 Пришлите новую цену в рублях целым числом, например <b>2500</b>.\n"
        "Отправьте <b>0</b>, чтобы убрать цену.",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(FuelEdit.price, F.text)
async def fuel_editprice_save(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    if not message.text.strip().isdigit():
        await message.answer("❗ Введите цену числом, например 2500 (или 0 — без цены).")
        return
    price = int(message.text.strip()) or None
    data = await state.get_data()
    await repo.update_fuel_type(session, data["fuel_id"], price=price)
    await session.commit()
    await state.clear()
    fuels = await repo.list_fuel_types(session, only_active=False)
    await message.answer(
        f"✅ Цена обновлена: {str(price) + '₽' if price else 'без цены'}.",
        reply_markup=kb.fuels_menu(fuels),
    )


@router.callback_query(F.data.startswith("admf:toggle:"))
async def fuel_toggle(cb: CallbackQuery, session: AsyncSession) -> None:
    fid = int(cb.data.split(":")[2])
    f = await repo.get_fuel_type(session, fid)
    if f:
        await repo.update_fuel_type(session, fid, is_active=not f.is_active)
        await session.commit()
    await _render_fuel_view(cb.message, session, fid)
    await cb.answer("Переключено")


@router.callback_query(F.data.startswith("admf:delask:"))
async def fuel_delask(cb: CallbackQuery, session: AsyncSession) -> None:
    fid = int(cb.data.split(":")[2])
    used = await repo.fuel_in_use(session, fid)
    if used:
        await cb.answer(
            f"Нельзя удалить: топливо используется в раздачах ({used}). "
            "Сначала удалите эти раздачи или просто выключите топливо.",
            show_alert=True,
        )
        return
    f = await repo.get_fuel_type(session, fid)
    await cb.message.edit_text(
        f"🗑 Удалить вид топлива «{esc(f.name) if f else '?'}»? Действие необратимо.",
        reply_markup=kb.confirm_delete_fuel(fid),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("admf:del:"))
async def fuel_del(cb: CallbackQuery, session: AsyncSession) -> None:
    fid = int(cb.data.split(":")[2])
    await repo.delete_fuel_type(session, fid)
    await session.commit()
    await _render_fuels(cb.message, session)
    await cb.answer("🗑 Удалено")


# ========== АЗС ==========

@router.callback_query(F.data == "adm:stations")
async def stations_city(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    cities = await repo.list_cities(session, only_active=False)
    if not cities:
        await cb.answer("Сначала добавьте город в разделе «🏙 Города»", show_alert=True)
        return
    await cb.message.edit_text(
        "⛽ <b>АЗС</b>\n\nВыберите город, чтобы посмотреть и настроить его заправки:",
        reply_markup=kb.stations_city(cities),
    )
    await cb.answer()


async def _render_stations(message: Message, session: AsyncSession, city_id: int) -> None:
    stations = await repo.list_stations(session, city_id, only_active=False)
    await message.edit_text(
        "⛽ <b>АЗС города</b>\n\n"
        "⏸ — на паузе, 🟢 — активна, 🔴 — выключена.\n"
        "Нажмите на АЗС, чтобы открыть карточку (редактирование, пауза, удаление).",
        reply_markup=kb.stations_list(stations, city_id),
    )


@router.callback_query(F.data.startswith("adms:city:"))
async def stations_list(cb: CallbackQuery, session: AsyncSession) -> None:
    cid = int(cb.data.split(":")[2])
    await _render_stations(cb.message, session, cid)
    await cb.answer()


async def _render_station_view(message: Message, session: AsyncSession, sid: int) -> bool:
    s = await repo.get_station(session, sid)
    if s is None:
        return False
    status = "⏸ на паузе" if s.is_paused else ("🟢 активна" if s.is_active else "🔴 выключена")
    text = (
        f"⛽ <b>{esc(s.name)}</b>\n"
        f"📍 Адрес: {esc(s.address) if s.address else '— не указан'}\n"
        f"🕐 Часы работы окон: {s.work_start.strftime('%H:%M')}–{s.work_end.strftime('%H:%M')}\n"
        f"⏱ Интервал между окнами: {s.interval_min} мин\n"
        f"Статус: {status}\n\n"
        "<i>Цена топлива задаётся в разделе «🛢 Топливо», а не здесь.</i>"
    )
    await message.edit_text(text, reply_markup=kb.station_view(s))
    return True


@router.callback_query(F.data.startswith("adms:view:"))
async def station_view(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    sid = int(cb.data.split(":")[2])
    if not await _render_station_view(cb.message, session, sid):
        await cb.answer("Не найдено", show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("adms:pause:"))
async def station_pause(cb: CallbackQuery, session: AsyncSession) -> None:
    sid = int(cb.data.split(":")[2])
    s = await repo.get_station(session, sid)
    if s:
        await repo.update_station(session, sid, is_paused=not s.is_paused)
        await session.commit()
    await _render_station_view(cb.message, session, sid)
    await cb.answer("Переключено")


@router.callback_query(F.data.startswith("adms:active:"))
async def station_active(cb: CallbackQuery, session: AsyncSession) -> None:
    sid = int(cb.data.split(":")[2])
    s = await repo.get_station(session, sid)
    if s:
        await repo.update_station(session, sid, is_active=not s.is_active)
        await session.commit()
    await _render_station_view(cb.message, session, sid)
    await cb.answer("Переключено")


# ---------- Редактирование АЗС ----------

@router.callback_query(F.data.startswith("adms:edit:"))
async def station_edit_menu(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    sid = int(cb.data.split(":")[2])
    s = await repo.get_station(session, sid)
    if s is None:
        await cb.answer("Не найдено", show_alert=True)
        return
    await cb.message.edit_text(
        f"✏️ <b>Редактирование АЗС «{esc(s.name)}»</b>\n\nЧто изменить?",
        reply_markup=kb.station_edit(s),
    )
    await cb.answer()


_EDIT_FIELDS = {
    "name": (
        StationEdit.name,
        "✏️ Пришлите новое название АЗС:",
    ),
    "address": (
        StationEdit.address,
        "📍 Пришлите новый адрес АЗС (или «-», чтобы убрать адрес):",
    ),
    "hours": (
        StationEdit.work_hours,
        "🕐 Пришлите часы работы окон в формате <b>ЧЧ:ММ-ЧЧ:ММ</b>, "
        "например <b>08:00-20:00</b>:",
    ),
    "interval": (
        StationEdit.interval,
        "⏱ Пришлите интервал между окнами в минутах, например <b>30</b>:",
    ),
}


@router.callback_query(F.data.startswith("adms:set:"))
async def station_set_field(cb: CallbackQuery, state: FSMContext) -> None:
    _, _, field, sid = cb.data.split(":")
    if field not in _EDIT_FIELDS:
        await cb.answer("Неизвестное поле", show_alert=True)
        return
    target_state, prompt = _EDIT_FIELDS[field]
    await state.set_state(target_state)
    await state.update_data(station_id=int(sid))
    await cb.message.edit_text(prompt, reply_markup=kb.cancel_only())
    await cb.answer()


async def _after_station_edit(
    message: Message, state: FSMContext, session: AsyncSession, sid: int
) -> None:
    await session.commit()
    await state.clear()
    await message.answer("✅ Изменено.")
    # Покажем обновлённую карточку отдельным сообщением.
    s = await repo.get_station(session, sid)
    if s:
        status = "⏸ на паузе" if s.is_paused else ("🟢 активна" if s.is_active else "🔴 выключена")
        text = (
            f"⛽ <b>{esc(s.name)}</b>\n"
            f"📍 Адрес: {esc(s.address) if s.address else '— не указан'}\n"
            f"🕐 Часы: {s.work_start.strftime('%H:%M')}–{s.work_end.strftime('%H:%M')}\n"
            f"⏱ Интервал: {s.interval_min} мин\n"
            f"Статус: {status}"
        )
        await message.answer(text, reply_markup=kb.station_view(s))


@router.message(StationEdit.name, F.text)
async def station_edit_name(message: Message, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    await repo.update_station(session, data["station_id"], name=message.text.strip()[:120])
    await _after_station_edit(message, state, session, data["station_id"])


@router.message(StationEdit.address, F.text)
async def station_edit_address(message: Message, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    addr = message.text.strip()
    await repo.update_station(
        session, data["station_id"], address=None if addr == "-" else addr[:255]
    )
    await _after_station_edit(message, state, session, data["station_id"])


@router.message(StationEdit.work_hours, F.text)
async def station_edit_hours(message: Message, state: FSMContext, session: AsyncSession) -> None:
    try:
        a, b = _parse_hours(message.text)
    except Exception:
        await message.answer("❗ Формат: <b>08:00-20:00</b>. Пришлите ещё раз.")
        return
    data = await state.get_data()
    await repo.update_station(
        session, data["station_id"], work_start=_parse_time(a), work_end=_parse_time(b)
    )
    await _after_station_edit(message, state, session, data["station_id"])


@router.message(StationEdit.interval, F.text)
async def station_edit_interval(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if not message.text.strip().isdigit() or int(message.text.strip()) <= 0:
        await message.answer("❗ Введите число минут больше нуля, например 30.")
        return
    data = await state.get_data()
    await repo.update_station(session, data["station_id"], interval_min=int(message.text.strip()))
    await _after_station_edit(message, state, session, data["station_id"])


# ---------- Удаление АЗС ----------

@router.callback_query(F.data.startswith("adms:delask:"))
async def station_delask(cb: CallbackQuery, session: AsyncSession) -> None:
    sid = int(cb.data.split(":")[2])
    s = await repo.get_station(session, sid)
    if s is None:
        await cb.answer("Не найдено", show_alert=True)
        return
    rounds = await repo.station_round_ids(session, sid)
    warn = (
        f"\n\n⚠️ Вместе с АЗС удалятся её раздачи ({len(rounds)}) и все выданные по "
        "ним талоны!"
        if rounds
        else ""
    )
    await cb.message.edit_text(
        f"🗑 Удалить АЗС «{esc(s.name)}»? Действие необратимо.{warn}",
        reply_markup=kb.confirm_delete_station(s),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("adms:del:"))
async def station_del(cb: CallbackQuery, session: AsyncSession, redis: Redis) -> None:
    sid = int(cb.data.split(":")[2])
    s = await repo.get_station(session, sid)
    if s is None:
        await cb.answer("Не найдено", show_alert=True)
        return
    city_id = s.city_id
    # Чистим кеш раздач этой АЗС в Redis, затем каскадно удаляем АЗС.
    for rid in await repo.station_round_ids(session, sid):
        await rounds_svc.clear_round_cache(redis, rid)
    await repo.delete_station(session, sid)
    await session.commit()
    await _render_stations(cb.message, session, city_id)
    await cb.answer("🗑 АЗС удалена")


# ---------- Создание АЗС (FSM) ----------

@router.callback_query(F.data.startswith("adms:add:"))
async def station_add(cb: CallbackQuery, state: FSMContext) -> None:
    cid = int(cb.data.split(":")[2])
    await state.set_state(StationForm.name)
    await state.update_data(city_id=cid)
    await cb.message.edit_text(
        "⛽ <b>Новая АЗС</b>\n\nШаг 1/4. Пришлите название АЗС, например "
        "<b>АЗС №1 на Киевской</b>.",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(StationForm.name, F.text)
async def station_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()[:120]
    if not name:
        await message.answer("❗ Название не может быть пустым.")
        return
    await state.update_data(name=name)
    await state.set_state(StationForm.address)
    await message.answer(
        "Шаг 2/4. Пришлите адрес АЗС (например, <b>ул. Нижнегорская, 117</b>).\n"
        "Если адрес не нужен — отправьте <b>-</b>.",
        reply_markup=kb.cancel_only(),
    )


@router.message(StationForm.address, F.text)
async def station_address(message: Message, state: FSMContext) -> None:
    addr = message.text.strip()
    await state.update_data(address=None if addr == "-" else addr[:255])
    await state.set_state(StationForm.work_hours)
    await message.answer(
        "Шаг 3/4. Часы работы окон в формате <b>ЧЧ:ММ-ЧЧ:ММ</b>, например "
        "<b>08:00-20:00</b>.",
        reply_markup=kb.use_default("stdef:hours", label="↩️ Стандарт 08:00-20:00"),
    )


@router.callback_query(StationForm.work_hours, F.data == "stdef:hours")
async def station_hours_def(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(work_start="08:00", work_end="20:00")
    await state.set_state(StationForm.interval)
    await cb.message.edit_text(
        "Шаг 4/4. Интервал между окнами в минутах, например <b>30</b>.",
        reply_markup=kb.use_default("stdef:interval", label="↩️ Стандарт 30 мин"),
    )
    await cb.answer()


@router.message(StationForm.work_hours, F.text)
async def station_hours_text(message: Message, state: FSMContext) -> None:
    try:
        a, b = _parse_hours(message.text)
    except Exception:
        await message.answer("❗ Формат: <b>08:00-20:00</b>. Пришлите ещё раз.")
        return
    await state.update_data(work_start=a, work_end=b)
    await state.set_state(StationForm.interval)
    await message.answer(
        "Шаг 4/4. Интервал между окнами в минутах, например <b>30</b>.",
        reply_markup=kb.use_default("stdef:interval", label="↩️ Стандарт 30 мин"),
    )


@router.callback_query(StationForm.interval, F.data == "stdef:interval")
async def station_interval_def(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.update_data(interval_min=30)
    await _finish_station(cb.message, state, session)
    await cb.answer("✅ АЗС создана")


@router.message(StationForm.interval, F.text)
async def station_interval_text(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if not message.text.strip().isdigit() or int(message.text.strip()) <= 0:
        await message.answer("❗ Введите число минут больше нуля, например 30.")
        return
    await state.update_data(interval_min=int(message.text.strip()))
    await _finish_station(message, state, session)


async def _finish_station(
    message: Message, state: FSMContext, session: AsyncSession
) -> None:
    data = await state.get_data()
    s = Station(
        city_id=data["city_id"],
        name=data["name"],
        address=data.get("address"),
        work_start=_parse_time(data["work_start"]),
        work_end=_parse_time(data["work_end"]),
        interval_min=data["interval_min"],
    )
    session.add(s)
    await session.commit()
    await state.clear()
    stations = await repo.list_stations(session, data["city_id"], only_active=False)
    await message.answer(
        f"✅ АЗС «{esc(data['name'])}» добавлена.",
        reply_markup=kb.stations_list(stations, data["city_id"]),
    )
