"""Инлайн-клавиатуры пользователя."""
from __future__ import annotations

from datetime import datetime

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.config import settings
from app.db.models import City, Round, Station, Window
from app.utils.format import fmt_time


def main_menu(has_talon: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    # Кнопка открытия Mini App (если включён и задан публичный URL).
    if settings.miniapp_enabled and settings.miniapp_url:
        kb.button(
            text="🌐 Открыть приложение",
            web_app=WebAppInfo(url=settings.miniapp_url),
        )
    kb.button(text="⛽ Записаться", callback_data="book_start")
    if has_talon:
        kb.button(text="🎫 Мой талон", callback_data="show_pass")
        kb.button(text="❌ Отменить запись", callback_data="cancel_booking_inline")
    kb.button(text="ℹ️ Правила", callback_data="show_rules")
    kb.adjust(1)
    return kb.as_markup()


def add_car() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🚗 Добавить авто", callback_data="goto_add_car")
    kb.button(text="◀️ В меню", callback_data="menu")
    kb.adjust(1)
    return kb.as_markup()


def privacy() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Принимаю", callback_data="car_privacy_accept")
    kb.button(text="❌ Не принимаю", callback_data="car_privacy_decline")
    kb.adjust(1)
    return kb.as_markup()


def cities(items: list[City]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for c in items:
        kb.button(text=f"🏙 {c.name}", callback_data=f"carcity:{c.id}")
    kb.button(text="◀️ Отмена", callback_data="cancel_fsm")
    kb.adjust(1)
    return kb.as_markup()


def confirm_car() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Всё верно, закрепить авто", callback_data="car_lock")
    kb.button(text="❌ Отмена", callback_data="car_cancel")
    kb.adjust(1)
    return kb.as_markup()


def stations(items: list[tuple[Station, str]]) -> InlineKeyboardMarkup:
    """items: (станция, статус-маркер для текста кнопки недоступности)."""
    kb = InlineKeyboardBuilder()
    for st, _status in items:
        kb.button(text=f"⛽ {st.name}", callback_data=f"st:{st.id}")
    kb.button(text="◀️ Отмена", callback_data="menu")
    kb.adjust(1)
    return kb.as_markup()


def rounds(items: list[tuple[Round, str]]) -> InlineKeyboardMarkup:
    """items: (раздача, подпись кнопки)."""
    kb = InlineKeyboardBuilder()
    for rnd, label in items:
        kb.button(text=label, callback_data=f"rnd:{rnd.id}")
    kb.button(text="◀️ Назад", callback_data="book_start")
    kb.adjust(1)
    return kb.as_markup()


def slots(windows: list[Window], round_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for w in windows:
        kb.button(text=f"🕐 {fmt_time(w.start_at)}", callback_data=f"sl:{w.id}")
    # Времена в 2 столбца, служебные кнопки — отдельными строками.
    kb.adjust(2)
    refresh = InlineKeyboardButton(text="🔄 Обновить", callback_data=f"refresh:{round_id}")
    back = InlineKeyboardButton(text="◀️ Назад", callback_data="book_start")
    kb.row(refresh)
    kb.row(back)
    return kb.as_markup()


def talon_actions() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔄 Обновить талон", callback_data="refresh_pass")
    kb.button(text="❌ Отменить запись", callback_data="cancel_booking_inline")
    kb.button(text="ℹ️ Правила", callback_data="show_rules")
    kb.adjust(1)
    return kb.as_markup()


def back_to_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="◀️ В меню", callback_data="menu")
    return kb.as_markup()
