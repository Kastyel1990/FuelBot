"""Статистика и экспорт талонов."""
from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repo
from app.db.models import (
    City,
    Round,
    Station,
    Talon,
    TalonStatus,
    User,
    Window,
    WindowStatus,
)
from app.utils.timezone import now


async def gather_stats(session: AsyncSession) -> dict:
    total_users = await session.scalar(select(func.count()).select_from(User)) or 0
    registered = (
        await session.scalar(
            select(func.count()).select_from(User).where(User.car_plate.is_not(None))
        )
        or 0
    )
    banned = (
        await session.scalar(
            select(func.count()).select_from(User).where(User.is_banned.is_(True))
        )
        or 0
    )
    issued = (
        await session.scalar(
            select(func.count())
            .select_from(Talon)
            .where(Talon.status == TalonStatus.issued)
        )
        or 0
    )
    cancelled = (
        await session.scalar(
            select(func.count())
            .select_from(Talon)
            .where(Talon.status == TalonStatus.cancelled)
        )
        or 0
    )
    free_windows = (
        await session.scalar(
            select(func.count())
            .select_from(Window)
            .where(Window.status == WindowStatus.free)
        )
        or 0
    )
    return {
        "total_users": total_users,
        "registered": registered,
        "banned": banned,
        "issued": issued,
        "cancelled": cancelled,
        "free_windows": free_windows,
    }


async def export_talons(session: AsyncSession) -> tuple[io.BytesIO, str]:
    """Выгрузка всех талонов в XLSX. Возвращает (буфер, имя файла)."""
    rows = await session.execute(
        select(Talon, Window, Round, Station, User)
        .join(Window, Talon.window_id == Window.id)
        .join(Round, Talon.round_id == Round.id)
        .join(Station, Round.station_id == Station.id)
        .join(User, Talon.user_id == User.telegram_id)
        .order_by(Talon.issued_at)
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Талоны"
    ws.append(
        [
            "ID",
            "Код",
            "Статус",
            "Окно (дата/время)",
            "АЗС",
            "Город(адрес)",
            "Авто",
            "Госномер",
            "User ID",
            "Username",
            "Выдан",
            "Отменён",
        ]
    )
    for talon, window, rnd, station, user in rows.all():
        ws.append(
            [
                talon.id,
                talon.code,
                talon.status.value,
                window.start_at.strftime("%d.%m.%Y %H:%M") if window else "",
                station.name if station else "",
                station.address if station else "",
                talon.car_brand,
                talon.car_plate,
                talon.user_id,
                user.username or "",
                talon.issued_at.strftime("%d.%m.%Y %H:%M") if talon.issued_at else "",
                talon.cancelled_at.strftime("%d.%m.%Y %H:%M") if talon.cancelled_at else "",
            ]
        )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"talons_{now().strftime('%Y%m%d_%H%M')}.xlsx"
    return buf, fname


async def export_users(session: AsyncSession) -> tuple[io.BytesIO, str]:
    """Выгрузка всех пользователей бота в XLSX. Возвращает (буфер, имя файла)."""
    admins = await repo.admin_ids(session)
    rows = await session.execute(
        select(User, City.name)
        .join(City, User.city_id == City.id, isouter=True)
        .order_by(User.created_at)
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Пользователи"
    ws.append(
        [
            "ID",
            "Username",
            "Имя",
            "Город",
            "Авто",
            "Госномер",
            "Статус",
            "Админ",
            "Регистрация",
        ]
    )
    for user, city_name in rows.all():
        if user.is_banned:
            status = "забанен"
        elif user.car_plate:
            status = "зарегистрирован"
        else:
            status = "без авто"
        ws.append(
            [
                user.telegram_id,
                f"@{user.username}" if user.username else "",
                user.first_name or "",
                city_name or "",
                user.car_brand or "",
                user.car_plate or "",
                status,
                "да" if user.telegram_id in admins else "",
                user.created_at.strftime("%d.%m.%Y %H:%M") if user.created_at else "",
            ]
        )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"users_{now().strftime('%Y%m%d_%H%M')}.xlsx"
    return buf, fname
