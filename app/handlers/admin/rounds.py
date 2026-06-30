"""Админ: создание и управление раздачами."""
from __future__ import annotations

import logging
from datetime import date as date_cls
from datetime import datetime, time, timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo
from app.db.models import RoundStatus
from app.keyboards import admin as kb
from app.services import rounds as rounds_svc
from app.states.fsm import ChangePlaces, CreateRound
from app.utils.format import esc, fmt_date
from app.utils.timezone import today

log = logging.getLogger(__name__)
router = Router(name="admin-rounds")


def _parse_time(s: str) -> time:
    h, m = s.strip().split(":")
    return time(int(h), int(m))


def _parse_hours(s: str) -> tuple[time, time]:
    a, b = s.replace(" ", "").split("-")
    return _parse_time(a), _parse_time(b)


async def _round_label(session: AsyncSession, rnd) -> str:
    station = await repo.get_station(session, rnd.station_id)
    fuel = ""
    if rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = f" {ft.name}" if ft else ""
    issued = await repo.count_issued_in_round(session, rnd.id)
    status_emoji = {"open": "🟢", "draft": "📝", "closed": "🔴"}[rnd.status.value]
    return (
        f"{status_emoji} {fmt_date(rnd.date)} "
        f"{station.name if station else '?'}{fuel} "
        f"({issued}/{rnd.places_total})"
    )


# ---------- Меню ----------

@router.callback_query(F.data == "adm:rounds")
async def rounds_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text("📅 <b>Раздачи</b>", reply_markup=kb.rounds_menu())
    await cb.answer()


async def _render_rounds_list(message: Message, session: AsyncSession) -> None:
    rnds = await repo.list_rounds(session, from_date=today() - timedelta(days=1))
    if not rnds:
        await message.edit_text("Раздач пока нет.", reply_markup=kb.rounds_menu())
        return
    items = [(r, await _round_label(session, r)) for r in rnds[:50]]
    await message.edit_text("📋 <b>Список раздач</b>", reply_markup=kb.rounds_list(items))


@router.callback_query(F.data == "admr:list")
async def rounds_list(cb: CallbackQuery, session: AsyncSession) -> None:
    await _render_rounds_list(cb.message, session)
    await cb.answer()


async def _render_round_view(message: Message, session: AsyncSession, rid: int) -> bool:
    rnd = await repo.get_round(session, rid)
    if rnd is None:
        return False
    station = await repo.get_station(session, rnd.station_id)
    fuel = "—"
    if rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = ft.name if ft else "—"
    issued = await repo.count_issued_in_round(session, rnd.id)
    free = await repo.count_free_windows(session, rnd.id)
    text = (
        f"📅 <b>Раздача #{rnd.id}</b>\n\n"
        f"АЗС: <b>{esc(station.name) if station else '?'}</b>\n"
        f"Дата: <b>{fmt_date(rnd.date)}</b>\n"
        f"Топливо: <b>{esc(fuel)}</b>\n"
        f"Часы: {rnd.work_start.strftime('%H:%M')}–{rnd.work_end.strftime('%H:%M')}, "
        f"интервал {rnd.interval_min} мин\n"
        f"Цена: {rnd.price or '—'}₽, канистры: {'да' if rnd.canisters_allowed else 'нет'}\n"
        f"Статус: <b>{rnd.status.value}</b>\n"
        f"Мест всего: <b>{rnd.places_total}</b> · выдано: <b>{issued}</b> · свободно: <b>{free}</b>"
    )
    await message.edit_text(text, reply_markup=kb.round_view(rnd))
    return True


@router.callback_query(F.data.startswith("admr:view:"))
async def round_view(cb: CallbackQuery, session: AsyncSession) -> None:
    rid = int(cb.data.split(":")[2])
    if not await _render_round_view(cb.message, session, rid):
        await cb.answer("Не найдено", show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("admr:open:"))
async def round_open(cb: CallbackQuery, session: AsyncSession, redis: Redis) -> None:
    rid = int(cb.data.split(":")[2])
    await rounds_svc.open_round(redis, session, rid)
    await cb.answer("🟢 Запись открыта", show_alert=True)
    await _render_round_view(cb.message, session, rid)


@router.callback_query(F.data.startswith("admr:close:"))
async def round_close(cb: CallbackQuery, session: AsyncSession, redis: Redis) -> None:
    rid = int(cb.data.split(":")[2])
    await rounds_svc.close_round(redis, session, rid)
    await cb.answer("🔴 Запись закрыта", show_alert=True)
    await _render_round_view(cb.message, session, rid)


@router.callback_query(F.data.startswith("admr:del:"))
async def round_del(cb: CallbackQuery, session: AsyncSession, redis: Redis) -> None:
    rid = int(cb.data.split(":")[2])
    rnd = await repo.get_round(session, rid)
    if rnd:
        await rounds_svc.clear_round_cache(redis, rid)
        from sqlalchemy import delete

        from app.db.models import Round

        await session.execute(delete(Round).where(Round.id == rid))
        await session.commit()
    await cb.answer("🗑 Удалено", show_alert=True)
    await _render_rounds_list(cb.message, session)


# ---------- Изменение мест ----------

@router.callback_query(F.data.startswith("admr:places:"))
async def places_start(cb: CallbackQuery, state: FSMContext) -> None:
    rid = int(cb.data.split(":")[2])
    await state.set_state(ChangePlaces.value)
    await state.update_data(round_id=rid)
    await cb.message.edit_text(
        "🔢 Введите новое кол-во мест (число):", reply_markup=kb.cancel_only()
    )
    await cb.answer()


@router.message(ChangePlaces.value, F.text)
async def places_set(
    message: Message, state: FSMContext, session: AsyncSession, redis: Redis
) -> None:
    if not message.text.strip().isdigit():
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    rid = data["round_id"]
    new_places = int(message.text.strip())
    final, note = await rounds_svc.change_places(redis, session, rid, new_places)
    await state.clear()
    suffix = f"\n⚠️ {note}" if note else ""
    await message.answer(
        f"✅ Кол-во мест: <b>{final}</b>{suffix}", reply_markup=kb.back()
    )


# ---------- Создание раздачи (FSM) ----------

@router.callback_query(F.data == "admr:new")
async def create_start(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    cities = await repo.list_cities(session, only_active=False)
    if not cities:
        await cb.answer("Сначала добавьте город", show_alert=True)
        return
    await state.set_state(CreateRound.city)
    await cb.message.edit_text(
        "<b>Шаг 1/6 — город</b>\n\nВ каком городе раздача? Выберите из списка:",
        reply_markup=kb.pick_city(cities, "crcity"),
    )
    await cb.answer()


@router.callback_query(CreateRound.city, F.data.startswith("crcity:"))
async def create_city(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    city_id = int(cb.data.split(":")[1])
    stations = await repo.list_stations(session, city_id, only_active=False)
    if not stations:
        await cb.answer("В городе нет АЗС", show_alert=True)
        return
    await state.update_data(city_id=city_id)
    await state.set_state(CreateRound.station)
    await cb.message.edit_text(
        "<b>Шаг 2/6 — АЗС</b>\n\nНа какой заправке раздача? Выберите из списка:",
        reply_markup=kb.pick_station(stations, "crst"),
    )
    await cb.answer()


@router.callback_query(CreateRound.station, F.data.startswith("crst:"))
async def create_station(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    station_id = int(cb.data.split(":")[1])
    station = await repo.get_station(session, station_id)
    if station is None:
        await cb.answer("АЗС не найдена", show_alert=True)
        return
    await state.update_data(
        station_id=station_id,
        def_work_start=station.work_start.strftime("%H:%M"),
        def_work_end=station.work_end.strftime("%H:%M"),
        def_interval=station.interval_min,
        def_canisters=station.canisters_allowed,
    )
    fuels = await repo.list_fuel_types(session)
    await state.set_state(CreateRound.fuel)
    await cb.message.edit_text(
        "<b>Шаг 3/6 — вид топлива</b>\n\n"
        "Выберите топливо для этой раздачи. Цена возьмётся из настроек этого вида "
        "топлива (раздел «🛢 Топливо»).\n"
        "Если выбрать «Без выбора топлива» — талон будет без указания топлива, "
        "а цену зададите вручную далее.",
        reply_markup=kb.pick_fuel(fuels),
    )
    await cb.answer()


@router.callback_query(CreateRound.fuel, F.data.startswith("crfuel:"))
async def create_fuel(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    fid = int(cb.data.split(":")[1])
    # Цена раздачи по умолчанию берётся из выбранного вида топлива.
    def_price = None
    if fid:
        fuel = await repo.get_fuel_type(session, fid)
        def_price = fuel.price if fuel else None
    await state.update_data(fuel_type_id=(fid or None), def_price=def_price)
    await state.set_state(CreateRound.date)
    await cb.message.edit_text(
        "<b>Шаг 4/6 — дата</b>\n\n"
        "На какой день раздача? Нажмите «Сегодня»/«Завтра» или пришлите дату "
        "в формате <b>ДД.ММ.ГГГГ</b> (например, 15.07.2026).",
        reply_markup=kb.pick_date(),
    )
    await cb.answer()


@router.callback_query(CreateRound.date, F.data.startswith("crdate:"))
async def create_date_btn(cb: CallbackQuery, state: FSMContext) -> None:
    which = cb.data.split(":")[1]
    d = today() if which == "today" else today() + timedelta(days=1)
    await state.update_data(date=d.isoformat())
    await state.set_state(CreateRound.places)
    await message_places_prompt(cb.message, edit=True)
    await cb.answer()


@router.message(CreateRound.date, F.text)
async def create_date_text(message: Message, state: FSMContext) -> None:
    try:
        d = datetime.strptime(message.text.strip(), "%d.%m.%Y").date()
    except ValueError:
        await message.answer(
            "❗ Неверный формат даты. Пришлите дату как <b>ДД.ММ.ГГГГ</b> "
            "(например, 15.07.2026) или нажмите кнопку «Сегодня»/«Завтра»."
        )
        return
    await state.update_data(date=d.isoformat())
    await state.set_state(CreateRound.places)
    await message_places_prompt(message, edit=False)


async def message_places_prompt(message: Message, edit: bool) -> None:
    text = (
        "<b>Шаг 5/6 — количество мест</b>\n\n"
        "Сколько талонов выдать на этот день? Введите целое число, например "
        "<b>100</b>.\n\n"
        "Бот сам разложит места по временны́м окнам (по 1 талону в окне). Если мест "
        "больше, чем окон помещается в часы работы — лишние не создадутся, бот "
        "сообщит фактическое число."
    )
    if edit:
        await message.edit_text(text, reply_markup=kb.cancel_only())
    else:
        await message.answer(text, reply_markup=kb.cancel_only())


@router.message(CreateRound.places, F.text)
async def create_places(message: Message, state: FSMContext) -> None:
    if not message.text.strip().isdigit() or int(message.text.strip()) <= 0:
        await message.answer("❗ Введите целое число больше нуля, например 100.")
        return
    await state.update_data(places=int(message.text.strip()))
    data = await state.get_data()
    await state.set_state(CreateRound.work_hours)
    await message.answer(
        "<b>Шаг 6/6 — часы работы окон</b>\n\n"
        "В каком интервале выдавать окна? Формат <b>ЧЧ:ММ-ЧЧ:ММ</b>, "
        "например <b>08:00-20:00</b>.\n"
        f"Значение у этой АЗС: {data['def_work_start']}-{data['def_work_end']} — "
        "нажмите кнопку ниже, чтобы взять его.",
        reply_markup=kb.use_default(
            "crdef:hours",
            label=f"↩️ Как у АЗС ({data['def_work_start']}-{data['def_work_end']})",
        ),
    )


@router.callback_query(CreateRound.work_hours, F.data == "crdef:hours")
async def hours_default(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.update_data(work_start=data["def_work_start"], work_end=data["def_work_end"])
    await _ask_interval(cb.message, state, edit=True)
    await cb.answer()


@router.message(CreateRound.work_hours, F.text)
async def hours_text(message: Message, state: FSMContext) -> None:
    try:
        ws, we = _parse_hours(message.text)
    except Exception:
        await message.answer(
            "❗ Неверный формат. Введите часы как <b>ЧЧ:ММ-ЧЧ:ММ</b>, "
            "например <b>08:00-20:00</b>."
        )
        return
    await state.update_data(work_start=ws.strftime("%H:%M"), work_end=we.strftime("%H:%M"))
    await _ask_interval(message, state, edit=False)


async def _ask_interval(message: Message, state: FSMContext, edit: bool) -> None:
    data = await state.get_data()
    await state.set_state(CreateRound.interval)
    text = (
        "<b>Интервал между окнами</b>\n\n"
        "Через сколько минут идут окна? Введите число минут, например <b>30</b> "
        "(тогда окна будут 08:00, 08:30, 09:00 …).\n"
        f"Значение у этой АЗС: {data['def_interval']} мин."
    )
    skip = kb.use_default("crdef:interval", label=f"↩️ Как у АЗС ({data['def_interval']} мин)")
    if edit:
        await message.edit_text(text, reply_markup=skip)
    else:
        await message.answer(text, reply_markup=skip)


@router.callback_query(CreateRound.interval, F.data == "crdef:interval")
async def interval_default(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.update_data(interval_min=data["def_interval"])
    await _ask_price(cb.message, state, edit=True)
    await cb.answer()


@router.message(CreateRound.interval, F.text)
async def interval_text(message: Message, state: FSMContext) -> None:
    if not message.text.strip().isdigit() or int(message.text.strip()) <= 0:
        await message.answer("❗ Введите число минут больше нуля, например 30.")
        return
    await state.update_data(interval_min=int(message.text.strip()))
    await _ask_price(message, state, edit=False)


async def _ask_price(message: Message, state: FSMContext, edit: bool) -> None:
    data = await state.get_data()
    await state.set_state(CreateRound.price)
    def_price = data.get("def_price")
    src = "из вида топлива" if data.get("fuel_type_id") else "не задана"
    text = (
        "<b>Сумма к оплате за талон (₽)</b>\n\n"
        "Введите целое число рублей, например <b>2500</b>. Отправьте <b>0</b>, "
        "чтобы не показывать сумму в талоне.\n"
        f"Цена {src}: {def_price if def_price is not None else '—'}₽."
    )
    if def_price is not None:
        skip = kb.use_default("crdef:price", label=f"↩️ Цена из топлива ({def_price}₽)")
    else:
        skip = kb.cancel_only()
    if edit:
        await message.edit_text(text, reply_markup=skip)
    else:
        await message.answer(text, reply_markup=skip)


@router.callback_query(CreateRound.price, F.data == "crdef:price")
async def price_default(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    await state.update_data(price=data.get("def_price"))
    await _show_confirm(cb.message, state, session, edit=True)
    await cb.answer()


@router.message(CreateRound.price, F.text)
async def price_text(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if not message.text.strip().isdigit():
        await message.answer("Введите число (0 — без цены).")
        return
    val = int(message.text.strip())
    await state.update_data(price=(val or None))
    await _show_confirm(message, state, session, edit=False)


async def _show_confirm(
    message: Message, state: FSMContext, session: AsyncSession, edit: bool
) -> None:
    data = await state.get_data()
    station = await repo.get_station(session, data["station_id"])
    fuel = "—"
    if data.get("fuel_type_id"):
        ft = await repo.get_fuel_type(session, data["fuel_type_id"])
        fuel = ft.name if ft else "—"
    d = date_cls.fromisoformat(data["date"])
    text = (
        "Проверьте раздачу:\n\n"
        f"АЗС: <b>{esc(station.name) if station else '?'}</b>\n"
        f"Дата: <b>{fmt_date(d)}</b>\n"
        f"Топливо: <b>{esc(fuel)}</b>\n"
        f"Часы: {data['work_start']}–{data['work_end']}, интервал {data['interval_min']} мин\n"
        f"Мест: <b>{data['places']}</b>\n"
        f"Цена: {data.get('price') or '—'}₽"
    )
    await state.set_state(CreateRound.confirm)
    if edit:
        await message.edit_text(text, reply_markup=kb.create_confirm())
    else:
        await message.answer(text, reply_markup=kb.create_confirm())


@router.callback_query(CreateRound.confirm, F.data.startswith("crcreate:"))
async def create_finish(
    cb: CallbackQuery, state: FSMContext, session: AsyncSession, redis: Redis, user
) -> None:
    mode = cb.data.split(":")[1]
    data = await state.get_data()
    ws = _parse_time(data["work_start"])
    we = _parse_time(data["work_end"])
    try:
        rnd, count = await rounds_svc.create_round(
            session,
            station_id=data["station_id"],
            fuel_type_id=data.get("fuel_type_id"),
            d=date_cls.fromisoformat(data["date"]),
            places=data["places"],
            work_start=ws,
            work_end=we,
            interval_min=data["interval_min"],
            price=data.get("price"),
            canisters_allowed=bool(data.get("def_canisters")),
            created_by=user.telegram_id,
        )
    except Exception as e:
        # Напр. конфликт уникальности (раздача на эту АЗС/топливо/дату уже есть).
        await state.clear()
        await cb.answer("Ошибка создания (возможно, раздача уже существует)", show_alert=True)
        log.warning("create_round failed: %s", e)
        return

    await repo.add_audit(session, user.telegram_id, "create_round", f"round={rnd.id}")
    await session.commit()

    if mode == "open":
        await rounds_svc.open_round(redis, session, rnd.id)

    await state.clear()
    note = ""
    if count < data["places"]:
        note = f"\n⚠️ Создано окон: {count} (ограничено часами работы)."
    status = "открыта 🟢" if mode == "open" else "черновик 📝"
    await cb.message.edit_text(
        f"✅ Раздача #{rnd.id} создана ({status}). Мест: {count}.{note}",
        reply_markup=kb.rounds_menu(),
    )
    await cb.answer("Готово")
