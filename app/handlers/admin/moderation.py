"""Админ: бан / разбан пользователей по @нику или ID."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo
from app.keyboards import admin as kb
from app.services.resolve import resolve_user
from app.states.fsm import BanUser

router = Router(name="admin-moderation")

_ENTER_HINT = (
    "Укажите пользователя: пришлите его <b>@ник</b> (например, <code>@ivan</code>) "
    "или числовой <b>ID</b>.\n"
    "По нику находятся только те, кто хоть раз запускал бота."
)


@router.callback_query(F.data == "adm:mod")
async def mod_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text(
        "🚫 <b>Модерация</b>\n\nЗабаньте нарушителя или снимите бан.",
        reply_markup=kb.moderation(),
    )
    await cb.answer()


@router.callback_query(F.data == "admmod:ban")
async def ban_start(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BanUser.user_id)
    await state.update_data(mode="ban")
    await cb.message.edit_text(
        "🚫 <b>Бан</b>\n\n" + _ENTER_HINT, reply_markup=kb.cancel_only()
    )
    await cb.answer()


@router.callback_query(F.data == "admmod:unban")
async def unban_start(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BanUser.user_id)
    await state.update_data(mode="unban")
    await cb.message.edit_text(
        "✅ <b>Разбан</b>\n\n" + _ENTER_HINT, reply_markup=kb.cancel_only()
    )
    await cb.answer()


@router.message(BanUser.user_id, F.text)
async def mod_apply(
    message: Message, state: FSMContext, session: AsyncSession, bot: Bot, user
) -> None:
    resolved = await resolve_user(session, bot, message.text)
    if resolved.user_id is None:
        await message.answer("❗ " + resolved.note)
        return

    data = await state.get_data()
    ban = data.get("mode") == "ban"

    if ban and resolved.user_id in await repo.admin_ids(session):
        await message.answer("⚠️ Нельзя забанить администратора.")
        return

    await repo.set_user_banned(
        session, resolved.user_id, ban, "забанен админом" if ban else None
    )
    await repo.add_audit(
        session, user.telegram_id, "ban" if ban else "unban", f"user={resolved.user_id}"
    )
    await session.commit()
    await state.clear()

    who = f"@{resolved.username}" if resolved.username else f"ID {resolved.user_id}"
    await message.answer(
        f"{'🚫 Забанен' if ban else '✅ Разбанен'}: <b>{who}</b> "
        f"(<code>{resolved.user_id}</code>)",
        reply_markup=kb.back(),
    )
