"""Админ: управление списком админов (только для super-админов)."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import keys
from app.db import repo
from app.db.models import AdminRole
from app.keyboards import admin as kb
from app.services.resolve import resolve_user
from app.states.fsm import AddAdmin
from app.utils.format import esc

router = Router(name="admin-admins")


async def _is_super(session: AsyncSession, user_id: int) -> bool:
    admin = await repo.get_admin(session, user_id)
    return admin is not None and admin.role == AdminRole.super


async def _invalidate_admin_cache(redis: Redis) -> None:
    try:
        await redis.delete(keys.admins_set())
    except Exception:
        pass


async def _render(message: Message, session: AsyncSession, can_manage: bool) -> None:
    admins = await repo.list_admins(session)
    lines = ["👮 <b>Администраторы</b>\n"]
    for a in admins:
        role = "⭐ super" if a.role == AdminRole.super else "admin"
        lines.append(f"• <code>{a.user_id}</code> — {role}")
    if not can_manage:
        lines.append("\n<i>Управление доступно только super-админам.</i>")
    await message.edit_text("\n".join(lines), reply_markup=kb.admins_menu(admins, can_manage))


@router.callback_query(F.data == "adm:admins")
async def admins_menu(
    cb: CallbackQuery, state: FSMContext, session: AsyncSession, user
) -> None:
    await state.clear()
    can = await _is_super(session, user.telegram_id)
    await _render(cb.message, session, can)
    await cb.answer()


@router.callback_query(F.data == "adma:add")
async def admin_add(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user) -> None:
    if not await _is_super(session, user.telegram_id):
        await cb.answer("Только super-админ", show_alert=True)
        return
    await state.set_state(AddAdmin.user_id)
    await cb.message.edit_text(
        "👮 <b>Новый админ</b>\n\n"
        "Пришлите <b>@ник</b> (например, <code>@ivan</code>) или числовой <b>ID</b> "
        "будущего администратора.\n"
        "По нику находятся те, кто уже запускал бота. Если человек ещё не заходил — "
        "попросите его нажать /start или укажите его ID.",
        reply_markup=kb.cancel_only(),
    )
    await cb.answer()


@router.message(AddAdmin.user_id, F.text)
async def admin_add_save(
    message: Message, state: FSMContext, session: AsyncSession, redis: Redis, bot: Bot, user
) -> None:
    if not await _is_super(session, user.telegram_id):
        await state.clear()
        return
    resolved = await resolve_user(session, bot, message.text)
    if resolved.user_id is None:
        await message.answer("❗ " + resolved.note)
        return
    await repo.add_admin(
        session, resolved.user_id, AdminRole.admin, added_by=user.telegram_id
    )
    await repo.add_audit(
        session, user.telegram_id, "add_admin", f"user={resolved.user_id}"
    )
    await session.commit()
    await _invalidate_admin_cache(redis)
    await state.clear()
    who = f"@{resolved.username}" if resolved.username else f"ID {resolved.user_id}"
    await message.answer(
        f"✅ Админ добавлен: <b>{who}</b> (<code>{resolved.user_id}</code>)",
        reply_markup=kb.back(),
    )


@router.callback_query(F.data.startswith("adma:del:"))
async def admin_del(
    cb: CallbackQuery, session: AsyncSession, redis: Redis, user
) -> None:
    if not await _is_super(session, user.telegram_id):
        await cb.answer("Только super-админ", show_alert=True)
        return
    target = int(cb.data.split(":")[2])
    victim = await repo.get_admin(session, target)
    if victim and victim.role == AdminRole.super:
        await cb.answer("Нельзя снять super-админа", show_alert=True)
        return
    await repo.remove_admin(session, target)
    await repo.add_audit(session, user.telegram_id, "remove_admin", f"user={target}")
    await session.commit()
    await _invalidate_admin_cache(redis)
    await _render(cb.message, session, can_manage=True)
    await cb.answer("Снят")
