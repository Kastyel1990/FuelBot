"""Слой доступа к данным — тонкие функции-запросы поверх AsyncSession."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.utils.timezone import now as _now

from app.db.models import (
    Admin,
    AdminRole,
    AuditLog,
    City,
    FuelType,
    Round,
    RoundStatus,
    Setting,
    Station,
    Talon,
    TalonStatus,
    User,
    Window,
    WindowStatus,
)


# ---------- Пользователи ----------

async def get_user(session: AsyncSession, tg_id: int) -> User | None:
    return await session.get(User, tg_id)


async def get_or_create_user(
    session: AsyncSession, tg_id: int, username: str | None, first_name: str | None
) -> User:
    user = await session.get(User, tg_id)
    if user is None:
        user = User(telegram_id=tg_id, username=username, first_name=first_name)
        session.add(user)
        await session.flush()
    else:
        # Обновляем актуальные username/first_name «лениво».
        if user.username != username or user.first_name != first_name:
            user.username = username
            user.first_name = first_name
    return user


async def get_user_by_username(session: AsyncSession, username: str) -> User | None:
    """Поиск пользователя по @нику (регистронезависимо, без ведущего @)."""
    uname = username.lstrip("@").strip().lower()
    if not uname:
        return None
    rows = await session.execute(
        select(User).where(func.lower(User.username) == uname).limit(1)
    )
    return rows.scalar_one_or_none()


async def set_user_banned(
    session: AsyncSession, tg_id: int, banned: bool, reason: str | None = None
) -> None:
    # Upsert: если строки пользователя ещё нет (например, бан по ID до первого
    # /start), создаём её сразу с флагом — чтобы бан сработал при первом заходе.
    stmt = (
        pg_insert(User)
        .values(telegram_id=tg_id, is_banned=banned, ban_reason=reason if banned else None)
        .on_conflict_do_update(
            index_elements=[User.telegram_id],
            set_={"is_banned": banned, "ban_reason": reason if banned else None},
        )
    )
    await session.execute(stmt)


async def count_users(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(User)) or 0


async def all_user_ids(session: AsyncSession, only_registered: bool = False) -> list[int]:
    stmt = select(User.telegram_id).where(User.is_banned.is_(False))
    if only_registered:
        stmt = stmt.where(User.car_plate.is_not(None))
    rows = await session.execute(stmt)
    return [r[0] for r in rows.all()]


# ---------- Админы ----------

async def is_admin(session: AsyncSession, tg_id: int) -> bool:
    return await session.get(Admin, tg_id) is not None


async def get_admin(session: AsyncSession, tg_id: int) -> Admin | None:
    return await session.get(Admin, tg_id)


async def list_admins(session: AsyncSession) -> list[Admin]:
    rows = await session.execute(select(Admin).order_by(Admin.created_at))
    return list(rows.scalars().all())


async def add_admin(
    session: AsyncSession,
    tg_id: int,
    role: AdminRole = AdminRole.admin,
    added_by: int | None = None,
) -> None:
    stmt = (
        pg_insert(Admin)
        .values(user_id=tg_id, role=role, added_by=added_by)
        .on_conflict_do_update(index_elements=[Admin.user_id], set_={"role": role})
    )
    await session.execute(stmt)


async def remove_admin(session: AsyncSession, tg_id: int) -> None:
    await session.execute(delete(Admin).where(Admin.user_id == tg_id))


async def admin_ids(session: AsyncSession) -> set[int]:
    rows = await session.execute(select(Admin.user_id))
    return {r[0] for r in rows.all()}


# ---------- Города ----------

async def list_cities(session: AsyncSession, only_active: bool = True) -> list[City]:
    stmt = select(City)
    if only_active:
        stmt = stmt.where(City.is_active.is_(True))
    stmt = stmt.order_by(City.sort_order, City.name)
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


async def get_city(session: AsyncSession, city_id: int) -> City | None:
    return await session.get(City, city_id)


async def create_city(session: AsyncSession, name: str) -> City:
    city = City(name=name)
    session.add(city)
    await session.flush()
    return city


async def update_city(session: AsyncSession, city_id: int, **fields) -> None:
    await session.execute(update(City).where(City.id == city_id).values(**fields))


# ---------- Топливо ----------

async def list_fuel_types(session: AsyncSession, only_active: bool = True) -> list[FuelType]:
    stmt = select(FuelType)
    if only_active:
        stmt = stmt.where(FuelType.is_active.is_(True))
    stmt = stmt.order_by(FuelType.sort_order, FuelType.name)
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


async def get_fuel_type(session: AsyncSession, fuel_id: int) -> FuelType | None:
    return await session.get(FuelType, fuel_id)


async def create_fuel_type(
    session: AsyncSession, name: str, price: int | None = None
) -> FuelType:
    fuel = FuelType(name=name, price=price)
    session.add(fuel)
    await session.flush()
    return fuel


async def update_fuel_type(session: AsyncSession, fuel_id: int, **fields) -> None:
    await session.execute(
        update(FuelType).where(FuelType.id == fuel_id).values(**fields)
    )


async def fuel_in_use(session: AsyncSession, fuel_id: int) -> int:
    """Сколько раздач ссылается на этот вид топлива (для защиты от удаления)."""
    return (
        await session.scalar(
            select(func.count()).select_from(Round).where(Round.fuel_type_id == fuel_id)
        )
        or 0
    )


async def delete_fuel_type(session: AsyncSession, fuel_id: int) -> None:
    await session.execute(delete(FuelType).where(FuelType.id == fuel_id))


# ---------- АЗС ----------

async def list_stations(
    session: AsyncSession, city_id: int, only_active: bool = True
) -> list[Station]:
    stmt = select(Station).where(Station.city_id == city_id)
    if only_active:
        stmt = stmt.where(Station.is_active.is_(True))
    stmt = stmt.order_by(Station.sort_order, Station.name)
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


async def get_station(session: AsyncSession, station_id: int) -> Station | None:
    return await session.get(Station, station_id)


async def create_station(session: AsyncSession, city_id: int, name: str) -> Station:
    station = Station(city_id=city_id, name=name)
    session.add(station)
    await session.flush()
    return station


async def update_station(session: AsyncSession, station_id: int, **fields) -> None:
    await session.execute(
        update(Station).where(Station.id == station_id).values(**fields)
    )


async def station_round_ids(session: AsyncSession, station_id: int) -> list[int]:
    """ID раздач АЗС — чтобы перед удалением почистить их кеш в Redis."""
    rows = await session.execute(select(Round.id).where(Round.station_id == station_id))
    return [r[0] for r in rows.all()]


async def delete_station(session: AsyncSession, station_id: int) -> None:
    # Каскад в БД удалит раздачи/окна/талоны этой АЗС.
    await session.execute(delete(Station).where(Station.id == station_id))


# ---------- Раздачи / окна ----------

async def get_round(session: AsyncSession, round_id: int) -> Round | None:
    return await session.get(Round, round_id)


async def get_open_rounds_for_station(
    session: AsyncSession, station_id: int, from_date: date
) -> list[Round]:
    """Открытые раздачи для АЗС на сегодня и будущее."""
    stmt = (
        select(Round)
        .where(
            Round.station_id == station_id,
            Round.status == RoundStatus.open,
            Round.date >= from_date,
        )
        .order_by(Round.date, Round.fuel_type_id)
    )
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


async def list_rounds(
    session: AsyncSession, from_date: date | None = None
) -> list[Round]:
    stmt = select(Round)
    if from_date:
        stmt = stmt.where(Round.date >= from_date)
    stmt = stmt.order_by(Round.date.desc(), Round.id.desc())
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


async def set_round_status(
    session: AsyncSession, round_id: int, status: RoundStatus
) -> None:
    await session.execute(
        update(Round).where(Round.id == round_id).values(status=status)
    )


async def free_window_ids(session: AsyncSession, round_id: int) -> list[int]:
    rows = await session.execute(
        select(Window.id)
        .where(Window.round_id == round_id, Window.status == WindowStatus.free)
        .order_by(Window.start_at)
    )
    return [r[0] for r in rows.all()]


async def free_windows(session: AsyncSession, round_id: int) -> list[Window]:
    rows = await session.execute(
        select(Window)
        .where(Window.round_id == round_id, Window.status == WindowStatus.free)
        .order_by(Window.start_at)
    )
    return list(rows.scalars().all())


async def get_window(session: AsyncSession, window_id: int) -> Window | None:
    return await session.get(Window, window_id)


async def count_free_windows(session: AsyncSession, round_id: int) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Window)
            .where(Window.round_id == round_id, Window.status == WindowStatus.free)
        )
        or 0
    )


# ---------- Талоны ----------

async def get_active_talon(session: AsyncSession, user_id: int) -> Talon | None:
    """Текущий активный талон пользователя.

    «Активный» = выдан (issued) И его окно ещё не прошло (с запасом
    TALON_GRACE_HOURS после времени окна). Талоны прошедших окон считаются
    завершёнными и не блокируют новую запись (например, на следующий день).
    """
    cutoff = _now() - timedelta(hours=settings.talon_grace_hours)
    rows = await session.execute(
        select(Talon)
        .where(
            Talon.user_id == user_id,
            Talon.status == TalonStatus.issued,
            Talon.active_from >= cutoff,
        )
        .order_by(Talon.active_from.desc())
        .limit(1)
    )
    return rows.scalar_one_or_none()


async def latest_effective_talon(session: AsyncSession, user_id: int) -> Talon | None:
    """Последний «действующий» талон (выдан или использован, не отменён).

    Используется для расчёта периода заморозки. Безопасно отменённые талоны
    (cancelled) не учитываются — после отмены в срок запись доступна сразу.
    """
    rows = await session.execute(
        select(Talon)
        .where(
            Talon.user_id == user_id,
            Talon.status.in_([TalonStatus.issued, TalonStatus.used]),
        )
        .order_by(Talon.active_from.desc())
        .limit(1)
    )
    return rows.scalar_one_or_none()


async def get_talon(session: AsyncSession, talon_id: int) -> Talon | None:
    return await session.get(Talon, talon_id)


async def count_issued_in_round(session: AsyncSession, round_id: int) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Talon)
            .where(Talon.round_id == round_id, Talon.status == TalonStatus.issued)
        )
        or 0
    )


# ---------- Настройки ----------

async def get_setting(session: AsyncSession, key: str, default: str | None = None) -> str | None:
    s = await session.get(Setting, key)
    return s.value if s else default


async def set_setting(session: AsyncSession, key: str, value: str) -> None:
    stmt = (
        pg_insert(Setting)
        .values(key=key, value=value)
        .on_conflict_do_update(index_elements=[Setting.key], set_={"value": value})
    )
    await session.execute(stmt)


# ---------- Аудит ----------

async def add_audit(
    session: AsyncSession, admin_id: int, action: str, details: str | None = None
) -> None:
    session.add(AuditLog(admin_id=admin_id, action=action, details=details))
