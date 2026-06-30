"""Инлайн-клавиатуры админ-панели."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.models import City, FuelType, Round, RoundStatus, Station


def _fmt_freeze(days: int) -> str:
    return f"{days} дн" if days > 0 else "выкл"


def panel(booking_on: bool, freeze_days: int = 0) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📅 Раздачи", callback_data="adm:rounds")
    kb.button(text="⛽ АЗС", callback_data="adm:stations")
    kb.button(text="🏙 Города", callback_data="adm:cities")
    kb.button(text="🛢 Топливо", callback_data="adm:fuels")
    kb.button(text="📊 Статистика", callback_data="adm:stats")
    kb.button(text="📣 Рассылка", callback_data="adm:broadcast")
    kb.button(text="🚫 Бан/разбан", callback_data="adm:mod")
    kb.button(text="👮 Админы", callback_data="adm:admins")
    toggle = "🟢 Запись ВКЛ" if booking_on else "🔴 Запись ВЫКЛ"
    kb.button(text=f"{toggle} (нажми чтобы переключить)", callback_data="adm:toggle")
    kb.button(
        text=f"❄️ Заморозка после талона: {_fmt_freeze(freeze_days)}",
        callback_data="adm:freeze",
    )
    kb.adjust(2, 2, 2, 2, 1, 1)
    return kb.as_markup()


def back() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    return kb.as_markup()


# ---------- Раздачи ----------

def rounds_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Создать раздачу", callback_data="admr:new")
    kb.button(text="📋 Список раздач", callback_data="admr:list")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()


def rounds_list(items: list[tuple[Round, str]]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for rnd, label in items:
        kb.button(text=label, callback_data=f"admr:view:{rnd.id}")
    kb.button(text="◀️ Назад", callback_data="adm:rounds")
    kb.adjust(1)
    return kb.as_markup()


def round_view(rnd: Round) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if rnd.status == RoundStatus.open:
        kb.button(text="🔴 Закрыть запись", callback_data=f"admr:close:{rnd.id}")
    else:
        kb.button(text="🟢 Открыть запись", callback_data=f"admr:open:{rnd.id}")
    kb.button(text="🔢 Изменить кол-во мест", callback_data=f"admr:places:{rnd.id}")
    kb.button(text="🗑 Удалить", callback_data=f"admr:del:{rnd.id}")
    kb.button(text="◀️ К списку", callback_data="admr:list")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Выбор справочников в FSM ----------

def pick_city(items: list[City], prefix: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for c in items:
        kb.button(text=f"🏙 {c.name}", callback_data=f"{prefix}:{c.id}")
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(1)
    return kb.as_markup()


def pick_station(items: list[Station], prefix: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s in items:
        kb.button(text=f"⛽ {s.name}", callback_data=f"{prefix}:{s.id}")
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(1)
    return kb.as_markup()


def pick_fuel(items: list[FuelType]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for f in items:
        kb.button(text=f"🛢 {f.name}", callback_data=f"crfuel:{f.id}")
    kb.button(text="➖ Без выбора топлива", callback_data="crfuel:0")
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(1)
    return kb.as_markup()


def pick_date() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Сегодня", callback_data="crdate:today")
    kb.button(text="Завтра", callback_data="crdate:tomorrow")
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(2, 1)
    return kb.as_markup()


def use_default(
    skip_data: str, label: str = "↩️ Использовать стандартное значение"
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=label, callback_data=skip_data)
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(1)
    return kb.as_markup()


def create_confirm() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Создать и открыть", callback_data="crcreate:open")
    kb.button(text="📝 Создать черновиком", callback_data="crcreate:draft")
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(1)
    return kb.as_markup()


def cancel_only() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    return kb.as_markup()


# ---------- Справочники: меню ----------

def cities_menu(items: list[City]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for c in items:
        flag = "🟢" if c.is_active else "🔴"
        kb.button(text=f"{flag} {c.name}", callback_data=f"admc:toggle:{c.id}")
    kb.button(text="➕ Добавить город", callback_data="admc:add")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()


def fuels_menu(items: list[FuelType]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for f in items:
        flag = "🟢" if f.is_active else "🔴"
        price = f"{f.price}₽" if f.price else "без цены"
        kb.button(text=f"{flag} {f.name} — {price}", callback_data=f"admf:view:{f.id}")
    kb.button(text="➕ Добавить топливо", callback_data="admf:add")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()


def fuel_view(f: FuelType) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Переименовать", callback_data=f"admf:editname:{f.id}")
    kb.button(text="💰 Изменить цену", callback_data=f"admf:editprice:{f.id}")
    active = "🔴 Выключить" if f.is_active else "🟢 Включить"
    kb.button(text=active, callback_data=f"admf:toggle:{f.id}")
    kb.button(text="🗑 Удалить", callback_data=f"admf:delask:{f.id}")
    kb.button(text="◀️ К списку", callback_data="adm:fuels")
    kb.adjust(2, 1, 1, 1)
    return kb.as_markup()


def confirm_delete_fuel(fuel_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Да, удалить", callback_data=f"admf:del:{fuel_id}")
    kb.button(text="◀️ Отмена", callback_data=f"admf:view:{fuel_id}")
    kb.adjust(1)
    return kb.as_markup()


def stations_city(items: list[City]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for c in items:
        kb.button(text=f"🏙 {c.name}", callback_data=f"adms:city:{c.id}")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()


def stations_list(items: list[Station], city_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s in items:
        flag = "⏸" if s.is_paused else ("🟢" if s.is_active else "🔴")
        kb.button(text=f"{flag} {s.name}", callback_data=f"adms:view:{s.id}")
    kb.button(text="➕ Добавить АЗС", callback_data=f"adms:add:{city_id}")
    kb.button(text="◀️ К городам", callback_data="adm:stations")
    kb.adjust(1)
    return kb.as_markup()


def station_view(s: Station) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    pause = "▶️ Снять паузу" if s.is_paused else "⏸ Пауза"
    active = "🔴 Деактивировать" if s.is_active else "🟢 Активировать"
    kb.button(text=pause, callback_data=f"adms:pause:{s.id}")
    kb.button(text=active, callback_data=f"adms:active:{s.id}")
    kb.button(text="✏️ Редактировать", callback_data=f"adms:edit:{s.id}")
    kb.button(text="🗑 Удалить АЗС", callback_data=f"adms:delask:{s.id}")
    kb.button(text="◀️ К списку", callback_data=f"adms:city:{s.city_id}")
    kb.adjust(2, 1, 1, 1)
    return kb.as_markup()


def station_edit(s: Station) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Название", callback_data=f"adms:set:name:{s.id}")
    kb.button(text="📍 Адрес", callback_data=f"adms:set:address:{s.id}")
    kb.button(text="🕐 Часы работы", callback_data=f"adms:set:hours:{s.id}")
    kb.button(text="⏱ Интервал", callback_data=f"adms:set:interval:{s.id}")
    kb.button(text="◀️ Назад", callback_data=f"adms:view:{s.id}")
    kb.adjust(2, 2, 1)
    return kb.as_markup()


def confirm_delete_station(s: Station) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Да, удалить АЗС", callback_data=f"adms:del:{s.id}")
    kb.button(text="◀️ Отмена", callback_data=f"adms:view:{s.id}")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Модерация / админы / рассылка ----------

def moderation() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🚫 Забанить", callback_data="admmod:ban")
    kb.button(text="✅ Разбанить", callback_data="admmod:unban")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()


def admins_menu(items, can_manage: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if can_manage:
        kb.button(text="➕ Добавить админа", callback_data="adma:add")
        for a in items:
            if a.role.value != "super":
                kb.button(text=f"🗑 Снять {a.user_id}", callback_data=f"adma:del:{a.user_id}")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()


def broadcast_confirm() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Отправить всем", callback_data="admb:send")
    kb.button(text="❌ Отмена", callback_data="adm:cancel")
    kb.adjust(1)
    return kb.as_markup()


def stats() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📥 Экспорт талонов (XLSX)", callback_data="adm:export")
    kb.button(text="👥 Список пользователей (XLSX)", callback_data="adm:export_users")
    kb.button(text="◀️ В админку", callback_data="adm:menu")
    kb.adjust(1)
    return kb.as_markup()
