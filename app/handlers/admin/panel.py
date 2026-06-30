"""Админ-панель: вход, навигация, тумблер записи."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.keyboards import admin as kb
from app.services import flags
from app.states.fsm import SetFreeze

router = Router(name="admin-panel")

PANEL_TEXT = "🛠 <b>Админ-панель</b>\nВыберите раздел:"


async def _show_panel(message: Message, session: AsyncSession, edit: bool) -> None:
    on = await flags.booking_enabled(session)
    fd = await flags.get_freeze_days(session)
    if edit:
        await message.edit_text(PANEL_TEXT, reply_markup=kb.panel(on, fd))
    else:
        await message.answer(PANEL_TEXT, reply_markup=kb.panel(on, fd))


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await _show_panel(message, session, edit=False)


@router.callback_query(F.data == "adm:menu")
async def to_panel(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await _show_panel(cb.message, session, edit=True)
    await cb.answer()


@router.callback_query(F.data == "adm:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await _show_panel(cb.message, session, edit=True)
    await cb.answer("Отменено")


@router.callback_query(F.data == "adm:toggle")
async def toggle_booking(
    cb: CallbackQuery, session: AsyncSession, user
) -> None:
    on = await flags.booking_enabled(session)
    await flags.set_booking_enabled(session, not on)
    await session.commit()
    await _show_panel(cb.message, session, edit=True)
    await cb.answer("Запись включена" if not on else "Запись выключена")


@router.callback_query(F.data == "adm:freeze")
async def freeze_start(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    cur = await flags.get_freeze_days(session)
    await state.set_state(SetFreeze.days)
    await cb.message.edit_text(
        "❄️ <b>Заморозка после получения талона</b>\n\n"
        "На сколько <b>дней</b> блокировать повторную запись после того, как "
        "пользователь получил талон? Введите число.\n"
        "Примеры: <b>0</b> — выкл, <b>1</b> — на сутки, <b>3</b> — на три дня, "
        "<b>7</b> — на неделю.\n\n"
        f"Сейчас: {cur} дн.",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(SetFreeze.days, F.text)
async def freeze_set(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if not message.text.strip().isdigit():
        await message.answer("❗ Введите целое число дней (0 — выключить).")
        return
    await flags.set_freeze_days(session, int(message.text.strip()))
    await session.commit()
    await state.clear()
    await _show_panel(message, session, edit=False)
