"""Старт и главное меню пользователя."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo
from app.db.models import User
from app.keyboards import user as kb
from app.texts import ru

router = Router(name="user-start")


async def _has_talon(session: AsyncSession, user_id: int) -> bool:
    return await repo.get_active_talon(session, user_id) is not None


@router.message(CommandStart())
async def cmd_start(
    message: Message, state: FSMContext, session: AsyncSession, user: User
) -> None:
    await state.clear()
    has = await _has_talon(session, user.telegram_id)
    await message.answer(ru.MENU, reply_markup=kb.main_menu(has))


@router.callback_query(F.data == "menu")
async def back_to_menu(
    cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User
) -> None:
    await state.clear()
    has = await _has_talon(session, user.telegram_id)
    await cb.message.edit_text(ru.MENU, reply_markup=kb.main_menu(has))
    await cb.answer()


@router.callback_query(F.data == "show_rules")
async def show_rules(cb: CallbackQuery) -> None:
    await cb.answer()
    await cb.message.answer(ru.RULES, reply_markup=kb.back_to_menu())
