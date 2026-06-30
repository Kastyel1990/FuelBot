"""Админ: рассылка всем пользователям."""
from __future__ import annotations

import asyncio

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.keyboards import admin as kb
from app.services.broadcast import run_broadcast
from app.states.fsm import Broadcast

router = Router(name="admin-broadcast")


@router.callback_query(F.data == "adm:broadcast")
async def broadcast_start(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.text)
    await cb.message.edit_text(
        "📣 Пришлите текст рассылки одним сообщением:", reply_markup=kb.cancel_only()
    )
    await cb.answer()


@router.message(Broadcast.text, F.text)
async def broadcast_preview(message: Message, state: FSMContext) -> None:
    await state.update_data(text=message.html_text)
    await state.set_state(Broadcast.confirm)
    await message.answer(
        "📣 <b>Предпросмотр рассылки</b>\n"
        "Отправится всем пользователям, <b>кроме админов</b> и забаненных.\n"
        "━━━━━━━━━━━━━━\n" + message.html_text,
        reply_markup=kb.broadcast_confirm(),
    )


@router.callback_query(Broadcast.confirm, F.data == "admb:send")
async def broadcast_send(
    cb: CallbackQuery, state: FSMContext, bot: Bot, user
) -> None:
    data = await state.get_data()
    text = data.get("text", "")
    await state.clear()
    await cb.message.edit_text("📤 Рассылка запущена. Это может занять время…")
    await cb.answer()

    # Запускаем в фоне, чтобы не блокировать обработку апдейтов.
    async def _job():
        sent, failed = await run_broadcast(
            bot, text, settings.broadcast_rate, user.telegram_id
        )
        try:
            await bot.send_message(
                user.telegram_id,
                f"✅ Рассылка завершена.\nДоставлено: {sent}\nНе доставлено: {failed}",
            )
        except Exception:
            pass

    asyncio.create_task(_job())
