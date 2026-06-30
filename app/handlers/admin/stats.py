"""Админ: статистика и экспорт."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import BufferedInputFile, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.keyboards import admin as kb
from app.services import stats as stats_svc

router = Router(name="admin-stats")


@router.callback_query(F.data == "adm:stats")
async def show_stats(cb: CallbackQuery, session: AsyncSession) -> None:
    s = await stats_svc.gather_stats(session)
    text = (
        "📊 <b>Статистика</b>\n\n"
        f"👥 Пользователей: <b>{s['total_users']}</b>\n"
        f"🚗 С авто (зарег.): <b>{s['registered']}</b>\n"
        f"🚫 Забанено: <b>{s['banned']}</b>\n\n"
        f"🎫 Активных талонов: <b>{s['issued']}</b>\n"
        f"❌ Отменено: <b>{s['cancelled']}</b>\n"
        f"🪟 Свободных окон сейчас: <b>{s['free_windows']}</b>"
    )
    await cb.message.edit_text(text, reply_markup=kb.stats())
    await cb.answer()


@router.callback_query(F.data == "adm:export")
async def export(cb: CallbackQuery, session: AsyncSession) -> None:
    await cb.answer("Готовлю файл…")
    buf, fname = await stats_svc.export_talons(session)
    await cb.message.answer_document(
        BufferedInputFile(buf.read(), filename=fname),
        caption="📥 Экспорт талонов",
    )


@router.callback_query(F.data == "adm:export_users")
async def export_users(cb: CallbackQuery, session: AsyncSession) -> None:
    await cb.answer("Готовлю файл…")
    buf, fname = await stats_svc.export_users(session)
    await cb.message.answer_document(
        BufferedInputFile(buf.read(), filename=fname),
        caption="👥 Список пользователей бота",
    )
